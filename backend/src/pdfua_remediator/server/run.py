"""Start the local server: 127.0.0.1 only, a random free port by default, a fresh token each launch."""

from __future__ import annotations

import os
import secrets
import socket
import sys
import threading
import webbrowser
from pathlib import Path

_REPO = Path(__file__).resolve().parents[4]


def default_data_dir() -> Path:
    """Per-user application data; documents stay on this machine (D8)."""
    if os.environ.get("PDFUA_DATA_DIR"):
        return Path(os.environ["PDFUA_DATA_DIR"])
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "pdfua-remediator"


def default_ui_dir() -> Path:
    """The built review UI: PDFUA_UI_DIR, else the development checkout's frontend/dist."""
    return Path(os.environ.get("PDFUA_UI_DIR", _REPO / "frontend" / "dist"))


def serve(
    port: int = 0,
    data_dir: Path | None = None,
    open_browser: bool = True,
    ui_dir: Path | None = None,
) -> None:
    import uvicorn

    from pdfua_remediator.server.app import create_app
    from pdfua_remediator.server.store import Store
    from pdfua_remediator.server.worker import Worker

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", port))  # never 0.0.0.0: other machines must not reach it
    port = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    store = Store(data_dir or default_data_dir())
    app = create_app(
        store,
        token,
        allowed_hosts={f"127.0.0.1:{port}", f"localhost:{port}"},
        worker=Worker(store),
        static_dir=ui_dir or default_ui_dir(),
    )
    url = f"http://127.0.0.1:{port}/?token={token}"
    print(f"PDF/UA Remediator: {url}", flush=True)
    print(f"documents are kept in {store.data_dir}", flush=True)
    print(
        "keep this link private: it grants access until the server stops (Ctrl+C)",
        flush=True,
    )
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    server.run(sockets=[sock])
