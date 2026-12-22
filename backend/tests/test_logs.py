"""The log files: where they go, rotation, and that secrets never reach them."""

from __future__ import annotations

import logging

import pytest

from pdf_accessibility_review import logs

SECRET = "tok-3f9a8c1e-very-secret"


@pytest.fixture
def ours():
    yield
    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, "_pdf_review", False)]:
        root.removeHandler(h)
        h.close()


def test_setup_writes_to_the_data_folder_and_replaces_its_own_handlers(tmp_path, ours):
    path = logs.setup(tmp_path, "server")
    assert path == tmp_path / "logs" / "server.log"
    logs.setup(tmp_path, "server")  # again: no duplicate lines
    logs.get("test").info("hello %s", "there")
    text = path.read_text(encoding="utf-8")
    assert text.count("hello there") == 1
    assert "INFO" in text and "pdf_accessibility_review.test" in text
    handler = next(
        h for h in logging.getLogger().handlers if getattr(h, "_pdf_review", False)
    )
    assert handler.maxBytes == logs.MAX_BYTES and handler.backupCount == logs.BACKUPS


def test_the_token_is_redacted_from_messages_arguments_and_tracebacks(tmp_path, ours):
    path = logs.setup(tmp_path, "server", secrets=[SECRET])
    log = logs.get("test")
    log.info(f"link http://127.0.0.1:1/?token={SECRET}")
    log.warning("header Bearer %s", SECRET)
    try:
        raise RuntimeError(f"failed with {SECRET} inside")
    except RuntimeError:
        log.exception("boom")
    text = path.read_text(encoding="utf-8")
    assert SECRET not in text
    assert text.count("***") == 3
    assert "Traceback" in text and "RuntimeError: failed with *** inside" in text


def test_chatty_libraries_log_warnings_only(tmp_path, ours):
    path = logs.setup(tmp_path, "worker")
    logging.getLogger("docling.models").info("Processing page 3 of secret.pdf")
    logging.getLogger("urllib3").warning("a real warning")
    text = path.read_text(encoding="utf-8")
    assert "secret.pdf" not in text and "a real warning" in text
