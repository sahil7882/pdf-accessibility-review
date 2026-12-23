"""Downloads of `setup`: what is tried again, and what is not. A local server stands in."""

from __future__ import annotations

import hashlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pdf_accessibility_review import tools

BODY = b"the tool" * 1000
SHA = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def waits(monkeypatch):
    slept: list[int] = []
    monkeypatch.setattr(tools.time, "sleep", slept.append)
    return slept


@pytest.fixture
def serve():
    """Answers each request with the next of `answers`: (status, headers, body)."""
    answers: list[tuple[int, dict, bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = answers.pop(0)
            self.send_response(status)
            for k, v in ({"Content-Length": str(len(body))} | headers).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def start(*given):
        answers[:] = given
        return f"http://127.0.0.1:{server.server_port}/tool.jar", answers

    yield start
    server.shutdown()
    server.server_close()


OK = (200, {}, BODY)
BUSY = (429, {}, b"")


def test_a_busy_server_is_tried_again(serve, waits, tmp_path, capsys):
    url, left = serve(BUSY, (503, {}, b""), OK)
    tools.fetch(url, tmp_path / "tool.jar", SHA)
    assert (tmp_path / "tool.jar").read_bytes() == BODY
    assert waits == [5, 15] and not left
    assert "Too Many Requests: trying again in 5 seconds" in capsys.readouterr().out


def test_the_server_says_how_long_to_wait(serve, waits, tmp_path):
    url, _ = serve((429, {"Retry-After": "30"}, b""), OK)
    tools.fetch(url, tmp_path / "tool.jar", SHA)
    assert waits == [30]


def test_a_download_that_breaks_off_is_tried_again(serve, waits, tmp_path):
    url, _ = serve((200, {"Content-Length": str(len(BODY))}, BODY[:100]), OK)
    tools.fetch(url, tmp_path / "tool.jar", SHA)
    assert (tmp_path / "tool.jar").read_bytes() == BODY
    assert waits == [5]


@pytest.mark.parametrize(
    ("answers", "waited", "hint"),
    [
        ([BUSY] * 4, [5, 15, 45], True),
        ([(429, {"Retry-After": "3600"}, b"")], [], True),
        ([(404, {}, b"")], [], False),
    ],
)
def test_giving_up(serve, waits, tmp_path, answers, waited, hint):
    url, left = serve(*answers)
    with pytest.raises(tools.DownloadFailed) as failed:
        tools.fetch(url, tmp_path / "tool.jar", SHA)
    assert waits == waited and not left
    assert ("run `setup` again later" in str(failed.value)) is hint
    assert list(tmp_path.iterdir()) == []


def test_a_wrong_checksum_is_not_tried_again(serve, waits, tmp_path):
    url, _ = serve((200, {}, b"something else"))
    with pytest.raises(tools.DownloadFailed, match="checksum mismatch"):
        tools.fetch(url, tmp_path / "tool.jar", SHA)
    assert waits == [] and list(tmp_path.iterdir()) == []


def test_no_network_is_not_tried_again(waits, tmp_path):
    with pytest.raises(tools.DownloadFailed):
        tools.fetch("http://nowhere.invalid/tool.jar", tmp_path / "tool.jar", SHA)
    assert waits == []
