"""Run the Java tag writer (writer/, Accessure tagAsIs) on a reviewed document.

The writer is a separate JVM per document: Accessure's engine is static and synchronized (one
document per JVM), so parallelise with processes. It writes OUT.pdf, and OUT.pdf.map.json when
tables or lists were built (the input of the merge in `finalize`).

The Accessure jar is found via PDF_REVIEW_ACCESSURE, else where `setup` put it; the compiled writer
classes via PDF_REVIEW_WRITER_CLASSES, else in the checkout or the installed package (`locations`).
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pdf_accessibility_review.locations import writer_classes
from pdf_accessibility_review.tools import (
    JavaNotFound,
    accessure_jar,
    find_java,
    for_java,
)

_CP_SEP = ";" if sys.platform == "win32" else ":"


class WriterNotFound(RuntimeError):
    pass


class WriterFailed(RuntimeError):
    def __init__(self, message: str, report: WriterReport):
        super().__init__(message)
        self.report = report


def classpath() -> str:
    env = os.environ.get("PDF_REVIEW_ACCESSURE")
    jar = Path(env) if env else accessure_jar()
    if not jar.exists():
        raise WriterNotFound(
            f"Accessure not found at {jar}: run `pdf-accessibility-review setup`, "
            "or set PDF_REVIEW_ACCESSURE"
        )
    classes = writer_classes()
    if not classes.exists():
        raise WriterNotFound(
            f"compiled tag writer not found at {classes}: compile writer/src/main/java with "
            "javac, or set PDF_REVIEW_WRITER_CLASSES"
        )
    try:
        return f"{for_java(jar)}{_CP_SEP}{for_java(classes)}"
    except JavaNotFound as e:
        raise WriterNotFound(str(e)) from e


def check() -> None:
    """Start the writer without a document, for `doctor`: it must answer with its usage line."""
    try:
        p = subprocess.run(
            [
                str(find_java()),
                "-cp",
                classpath(),
                "pdfua.writer.ReviewedTagWriter",
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            check=False,
        )
    except (JavaNotFound, OSError, subprocess.TimeoutExpired) as e:
        raise WriterNotFound(f"cannot be started: {e}") from e
    if "UnsupportedClassVersionError" in p.stderr:
        raise WriterNotFound(
            "compiled for a newer Java than the one in use: compile it again with --release 21"
        )
    if not p.stderr.startswith("usage:"):
        raise WriterNotFound(f"does not start: {p.stderr.strip()[-300:]}")


@dataclass
class WriterReport:
    """What the writer said it did. What it could not do is reported, never silent."""

    lines: list[str] = field(
        default_factory=list
    )  # every "[writer] " line, prefix removed
    returncode: int = 0
    stderr: str = ""

    @property
    def warnings(self) -> list[str]:
        """Structure dropped or guessed."""
        return [x for x in self.lines if x.startswith("WARNING")]

    @property
    def text_left_as_artifact(self) -> int | None:
        """Real text chunks no element claimed: content a screen reader will never announce.
        (Running headers and footers are counted separately and are not included.)"""
        for x in self.lines:
            if x.startswith("text chunks left as Artifact:"):
                return int(x.rsplit(":", 1)[1])
        return None


def run_writer(reviewed: Path, out_pdf: Path, timeout: float = 900) -> WriterReport:
    """Tag the reviewed document's source PDF into `out_pdf`. Raises WriterFailed if the writer
    exits non-zero or writes nothing."""
    # Output (and continuation map) left by an earlier run must not pass for this one.
    out_pdf.unlink(missing_ok=True)
    Path(f"{out_pdf}.map.json").unlink(missing_ok=True)
    try:
        java = str(find_java())
    except JavaNotFound as e:
        raise WriterNotFound(str(e)) from e
    p = subprocess.run(
        [
            java,
            "-cp",
            classpath(),
            "pdfua.writer.ReviewedTagWriter",
            # As file: addresses, which are plain ASCII whatever the folder is called.
            reviewed.absolute().as_uri(),
            out_pdf.absolute().as_uri(),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    report = WriterReport(
        lines=[
            line[len("[writer] ") :]
            for line in p.stdout.splitlines()
            if line.startswith("[writer] ")
        ],
        returncode=p.returncode,
        stderr=p.stderr,
    )
    if p.returncode != 0 or not out_pdf.exists():
        tail = (p.stderr or p.stdout).strip()[-500:]
        raise WriterFailed(f"tag writer exit {p.returncode}: {tail}", report)
    return report
