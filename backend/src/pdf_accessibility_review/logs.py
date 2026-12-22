"""Log files for the local server, kept on this computer next to the documents.

`<data dir>/logs/server.log` (the API process) and `worker.log` (the model worker process; one
file per process, so two processes never rotate the same file). Each rotates at 2 MB and keeps
3 old files.

What is logged: start-up, each document's stages with timings and counts, export results (rule
ids, counts), formula suggestion timings, and full tracebacks for failures. What is never logged:
file names, page text, alt text, LaTeX, the access token or AI keys. Documents are named by their id.
Request logging stays off because the launch link carries the token; as a second guard, every
handler replaces the token wherever it appears.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

LOGGER = "pdf_accessibility_review"
FORMAT = "%(asctime)s %(levelname)-7s %(processName)s %(name)s: %(message)s"
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 3
# Chatty libraries: only their warnings and errors. Some log file paths or page content at INFO.
QUIET = ("docling", "docling_core", "docling_ibm_models", "transformers", "huggingface_hub",
         "httpx", "httpx2", "urllib3", "pikepdf", "PIL", "torch", "rapidocr", "uvicorn", "multipart",
         "python_multipart", "filelock", "anthropic", "openai", "google_genai",
         "keyring")  # fmt: skip


class Redact(logging.Filter):
    """Replaces secrets in the formatted message, arguments and traceback included."""

    def __init__(self, secrets: list[str]):
        super().__init__()
        self.secrets = [s for s in secrets if s]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secrets:
            return True
        text = record.getMessage()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        exc = record.exc_text or ""
        for s in self.secrets:
            text = text.replace(s, "***")
            exc = exc.replace(s, "***")
        record.msg, record.args = text, None
        if record.exc_text:
            record.exc_text = exc
        return True


def add_secret(secret: str) -> None:
    """Also replace this text (an AI key just saved) in everything logged from now on."""
    for h in logging.getLogger().handlers:
        for f in h.filters:
            if isinstance(f, Redact) and secret and secret not in f.secrets:
                f.secrets.append(secret)


def log_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "logs"


def setup(
    data_dir: Path, name: str, verbose: bool = False, secrets: list[str] | None = None
) -> Path:
    """Send this process's logs to <data dir>/logs/<name>.log (and stderr when verbose).

    Replaces handlers a previous call installed, so it is safe to call again."""
    folder = log_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.log"
    redact = Redact(secrets or [])
    formatter = logging.Formatter(FORMAT)

    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8"
        )
    ]
    if verbose:
        handlers.append(logging.StreamHandler(sys.stderr))
    for h in handlers:
        h.setFormatter(formatter)
        h.addFilter(redact)
        h._pdf_review = True  # type: ignore[attr-defined]  # ours: replaced on the next setup

    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, "_pdf_review", False)]:
        root.removeHandler(h)
        h.close()
    for h in handlers:
        root.addHandler(h)
    root.setLevel(logging.INFO)
    for lib in QUIET:
        logging.getLogger(lib).setLevel(logging.WARNING)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)  # start-up and crashes
    logging.captureWarnings(True)
    logging.getLogger("py.warnings").setLevel(logging.ERROR)
    return path


def get(name: str) -> logging.Logger:
    """A logger under the package's namespace: get("server") -> pdf_accessibility_review.server."""
    return logging.getLogger(f"{LOGGER}.{name}")


def flush() -> None:
    """Write out what is buffered, before a process ends without running its exit handlers."""
    for h in logging.getLogger().handlers:
        h.flush()
