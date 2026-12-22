"""Where the app finds its own parts: in the installed package, or in a development checkout.

An installed package carries the built review UI and the compiled tag writer in `bundled/`
(scripts/build_package.py puts them there). A checkout uses what was built in place. Third-party
tools are never bundled: `setup` downloads them to `tools_dir()`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent / "bundled"
_REPO = Path(__file__).resolve().parents[3]


def checkout() -> Path | None:
    """The repository root when running from a development checkout."""
    return _REPO if (_REPO / "writer" / "src").is_dir() else None


def data_dir() -> Path:
    """Per-user application data; documents stay on this machine."""
    if os.environ.get("PDF_REVIEW_DATA_DIR"):
        return Path(os.environ["PDF_REVIEW_DATA_DIR"])
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "pdf-accessibility-review"


def tools_dir() -> Path:
    """Downloaded third-party tools: the checkout's tools/, else a folder in the user's data."""
    repo = checkout()
    return repo / "tools" if repo else data_dir() / "tools"


def ui_dir() -> Path:
    """The built review UI: PDF_REVIEW_UI_DIR, else the checkout's build, else the package's."""
    if os.environ.get("PDF_REVIEW_UI_DIR"):
        return Path(os.environ["PDF_REVIEW_UI_DIR"])
    repo = checkout()
    return repo / "frontend" / "dist" if repo else BUNDLED / "ui"


def writer_classes() -> Path:
    """The compiled tag writer (writer/src/main/java)."""
    if os.environ.get("PDF_REVIEW_WRITER_CLASSES"):
        return Path(os.environ["PDF_REVIEW_WRITER_CLASSES"])
    repo = checkout()
    return repo / "writer" / "build" if repo else BUNDLED / "writer"
