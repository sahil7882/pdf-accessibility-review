"""Run veraPDF (a separate process, never linked) and return its rule results.

veraPDF is found via the PDF_REVIEW_VERAPDF environment variable, then the repo's tools/ folder
(development checkout), then PATH.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

_EXE = "verapdf.bat" if sys.platform == "win32" else "verapdf"


class VeraPdfNotFound(RuntimeError):
    pass


def find_verapdf() -> Path:
    env = os.environ.get("PDF_REVIEW_VERAPDF")
    if env:
        return Path(env)
    repo_tools = Path(__file__).resolve().parents[3] / "tools" / "verapdf" / _EXE
    if repo_tools.exists():
        return repo_tools
    found = shutil.which("verapdf")
    if found:
        return Path(found)
    raise VeraPdfNotFound(
        "veraPDF not found: set PDF_REVIEW_VERAPDF or install it into tools/verapdf"
    )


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
    """Failed rules of the given profile, with up to `max_displayed` contexts each."""
    p = subprocess.run(
        [
            str(find_verapdf()),
            "--flavour",
            flavour,
            "--format",
            "json",
            "--maxfailuresdisplayed",
            str(max_displayed),
            str(pdf),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    try:
        job = json.loads(p.stdout)["report"]["jobs"][0]
        result = job["validationResult"][0]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
        raise RuntimeError(
            f"veraPDF gave no validation result for {pdf}: {p.stderr[-500:]}"
        ) from e
    return [
        RuleResult(
            rule=f"{r['clause']}-{r['testNumber']}",
            clause=r["clause"],
            description=r["description"],
            failed_checks=r.get("failedChecks", 0),
            contexts=[c.get("context", "") for c in r.get("checks", [])],
        )
        for r in result["details"]["ruleSummaries"]
        if r["status"] == "failed"
    ]


def failed_rules(pdf: Path, flavour: str = "ua1") -> dict[str, str]:
    """{rule: description} for every rule of the profile that failed; {} means the machine checks
    passed (necessary, not sufficient)."""
    return {r.rule: r.description for r in validate(pdf, flavour, max_displayed=1)}
