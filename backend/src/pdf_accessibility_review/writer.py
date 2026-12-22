"""Run the Java tag writer (writer/, Accessure tagAsIs) on a reviewed document.

The writer is a separate JVM per document: Accessure's engine is static and synchronized (one
document per JVM), so parallelise with processes. It writes OUT.pdf, and OUT.pdf.map.json when
tables or lists were built (the input of the merge in `finalize`).

The Accessure jar is found via PDF_REVIEW_ACCESSURE, then the repo's tools/ folder; the compiled
writer classes via PDF_REVIEW_WRITER_CLASSES, then the repo's writer/build/.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
ACCESSURE_VERSION = (
    "0.1.14"  # pinned: its engine is not a public API; upgrade deliberately
)
_CP_SEP = ";" if sys.platform == "win32" else ":"


class WriterNotFound(RuntimeError):
    pass


class WriterFailed(RuntimeError):
    def __init__(self, message: str, report: WriterReport):
        super().__init__(message)
        self.report = report


def _locate(env: str, default: Path, what: str) -> Path:
    path = Path(os.environ[env]) if os.environ.get(env) else default
    if not path.exists():
        raise WriterNotFound(f"{what} not found at {path}: set {env}")
    return path


def classpath() -> str:
    jar = _locate(
        "PDF_REVIEW_ACCESSURE",
        _REPO / "tools" / "accessure" / f"accessure-{ACCESSURE_VERSION}-shaded.jar",
        "Accessure jar",
    )
    classes = _locate(
        "PDF_REVIEW_WRITER_CLASSES",
        _REPO / "writer" / "build",
        "compiled tag writer (javac writer/src/main/java)",
    )
    return f"{jar}{_CP_SEP}{classes}"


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
    p = subprocess.run(
        [
            "java",
            "-cp",
            classpath(),
            "pdfua.writer.ReviewedTagWriter",
            str(reviewed),
            str(out_pdf),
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
