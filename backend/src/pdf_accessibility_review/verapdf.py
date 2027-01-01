"""Run veraPDF (a separate process, never linked) and return its rule results.

veraPDF is found via the PDF_REVIEW_VERAPDF environment variable, then the jar
`setup` downloaded, then PATH.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from pdf_accessibility_review.tools import (
    JavaNotFound,
    find_java,
    for_java,
    java_can_read,
    verapdf_jar,
)

TIMEOUT = 900  # seconds for one PDF, as for the writer: a run that hangs must end


class VeraPdfNotFound(RuntimeError):
    pass


class VeraPdfFailed(RuntimeError):
    """veraPDF ran, and gave no result for this PDF."""


def find_verapdf() -> list[str]:
    """The start of a veraPDF command line."""
    env = os.environ.get("PDF_REVIEW_VERAPDF")
    if env:
        return _command(Path(env))
    if verapdf_jar().exists():
        return _command(verapdf_jar())
    found = shutil.which("verapdf")
    if found:
        return [found]
    raise VeraPdfNotFound(
        "veraPDF not found: run `pdf-accessibility-review setup`, or set PDF_REVIEW_VERAPDF to "
        "its launcher"
    )


def _command(program: Path) -> list[str]:
    if program.suffix != ".jar":
        return [str(program)]
    try:
        return [
            str(find_java()),
            "-Dstdout.encoding=UTF-8",
            "-jar",
            for_java(program),
        ]
    except JavaNotFound as e:
        raise VeraPdfNotFound(f"veraPDF needs Java. {e}") from e


def version() -> str:
    """What `verapdf --version` answers, for `doctor`."""
    try:
        p = subprocess.run(
            [*find_verapdf(), "--version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"veraPDF does not run: {e}") from e
    lines = p.stdout.strip().splitlines()
    if p.returncode or not lines:
        raise RuntimeError(f"veraPDF does not run: {p.stderr.strip()[-300:]}")
    return lines[0]


@dataclass
class RuleResult:
    rule: str  # "<clause>-<testNumber>", e.g. "7.21.4.1-1"
    clause: str
    description: str
    failed_checks: int
    contexts: list[str] = field(default_factory=list)  # may be fewer than failed_checks


def validate(
    pdf: Path, flavour: str = "ua1", max_displayed: int = 1000
) -> list[RuleResult]:
    """Failed rules of the given profile in clause order, with up to `max_displayed` contexts each.
    Raises VeraPdfFailed when veraPDF can't check the file."""
    command = [
        *find_verapdf(),
        "--flavour",
        flavour,
        "--format",
        "json",
        "--maxfailuresdisplayed",
        str(max_displayed),
    ]
    # Without a file, veraPDF checks what it is sent: the way in for a name Java can't read.
    named = java_can_read(pdf)
    with contextlib.nullcontext() if named else pdf.open("rb") as sent:
        try:
            p = subprocess.run(
                [*command, str(pdf)] if named else command,
                stdin=sent,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise VeraPdfFailed(
                f"veraPDF did not finish with {pdf.name} in {TIMEOUT // 60} minutes"
            ) from e
        except OSError as e:
            raise VeraPdfFailed(f"veraPDF could not be started: {e.strerror}") from e
    try:
        job = json.loads(p.stdout)["report"]["jobs"][0]
        result = job["validationResult"][0]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
        raise VeraPdfFailed(
            f"veraPDF gave no validation result for {pdf.name}: {p.stderr[-500:]}"
        ) from e
    # veraPDF's own order changes with the Java it runs on.
    rules = sorted(
        result["details"]["ruleSummaries"],
        key=lambda r: ([int(n) for n in r["clause"].split(".")], r["testNumber"]),
    )
    return [
        RuleResult(
            rule=f"{r['clause']}-{r['testNumber']}",
            clause=r["clause"],
            description=r["description"],
            failed_checks=r.get("failedChecks", 0),
            contexts=[c.get("context", "") for c in r.get("checks", [])],
        )
        for r in rules
        if r["status"] == "failed"
    ]


def failed_rules(pdf: Path, flavour: str = "ua1") -> dict[str, str]:
    """{rule: description} for every rule of the profile that failed; {} means the machine checks
    passed (necessary, not sufficient)."""
    return {r.rule: r.description for r in validate(pdf, flavour, max_displayed=1)}
