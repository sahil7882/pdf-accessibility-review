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


def default_ui_dir() -> Path:
    """The built review UI: PDF_REVIEW_UI_DIR, else the development checkout's frontend/dist."""
    return Path(os.environ.get("PDF_REVIEW_UI_DIR", _REPO / "frontend" / "dist"))


def serve(
    port: int = 0,
    data_dir: Path | None = None,
    open_browser: bool = True,
    ui_dir: Path | None = None,
    verbose: bool = False,
    lang: str | None = None,
) -> None:
    """`lang`: the language for documents that don't declare one (else PDF_REVIEW_LANG, else en-US)."""
    import platform

    import uvicorn

    from pdf_accessibility_review import logs
    from pdf_accessibility_review.proposals import DEFAULT_LANG, valid_lang
    from pdf_accessibility_review.server.app import _version, create_app
    from pdf_accessibility_review.server.store import Store
    from pdf_accessibility_review.server.worker import Worker

    lang = lang or os.environ.get("PDF_REVIEW_LANG") or DEFAULT_LANG
    if not valid_lang(lang):
        raise ValueError(
            f"{lang!r} is not a language tag such as en-US, de-DE or fr (--lang or PDF_REVIEW_LANG)"
        )
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", port))  # never 0.0.0.0: other machines must not reach it
    port = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    store = Store(data_dir or default_data_dir())
    log_file = logs.setup(store.data_dir, "server", verbose=verbose, secrets=[token])
    static_dir = ui_dir or default_ui_dir()
    log = logs.get("server")
    log.info(
        "start: version %s, Python %s on %s, port %d, data %s, UI %s, default language %s",
        _version(),
        platform.python_version(),
        platform.platform(),
        port,
        store.data_dir,
        static_dir if (static_dir / "index.html").exists() else "not built",
        lang,
    )
    app = create_app(
        store,
        token,
        allowed_hosts={f"127.0.0.1:{port}", f"localhost:{port}"},
        worker=Worker(store, verbose=verbose, default_lang=lang),
        static_dir=static_dir,
    )
    url = f"http://127.0.0.1:{port}/?token={token}"
    print(f"PDF Accessibility Review: {url}", flush=True)
    print(f"documents are kept in {store.data_dir}", flush=True)
    print(f"logs: {log_file.parent}", flush=True)
    print(
        "keep this link private: it grants access until the server stops (Ctrl+C)",
        flush=True,
    )
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    # log_config=None: uvicorn's messages go to our handlers. No access log: the launch link
    # carries the token.
    config = uvicorn.Config(app, log_level="info", log_config=None, access_log=False)
    try:
        uvicorn.Server(config).run(sockets=[sock])
    finally:
        log.info("stop")
