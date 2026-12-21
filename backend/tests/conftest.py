"""Shared test helpers."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class Standin:
    """A local stand-in for a provider's API. Answers every request with (status, body): fixed,
    or from `reply(method, path, request_json)`. Records (path, headers, request_json)."""

    def __init__(self, status: int, body: dict | None = None, reply=None):
        seen = self.seen = []
        answer = reply or (lambda method, path, req: (status, body))

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, method):
                length = int(self.headers.get("Content-Length") or 0)
                req = json.loads(self.rfile.read(length)) if length else None
                seen.append((self.path, dict(self.headers), req))
                code, out = answer(method, self.path, req)
                data = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._answer("GET")

            def do_POST(self):
                self._answer("POST")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def standin():
    made = []

    def make(status, body=None, reply=None):
        s = Standin(status, body, reply)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()
