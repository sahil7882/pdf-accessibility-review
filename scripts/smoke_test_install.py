"""Try an installed copy of the app the way a new user would, without the repository around it.

Runs setup, doctor, detection, export with the machine checks, and the review server, with an empty
data folder. Only the standard library, so any Python can run it.

Usage:  python scripts/smoke_test_install.py SAMPLE.pdf [--app pdf-accessibility-review]
"""

from __future__ import annotations

import argparse
import http.cookiejar
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sample", type=Path)
    ap.add_argument("--app", default="pdf-accessibility-review")
    args = ap.parse_args()
    app = shutil.which(args.app)
    if app is None:
        raise SystemExit(f"{args.app} not found on PATH")
    # On Windows a virus scanner can still hold a file of the server that was just stopped.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        env = {
            k: v for k, v in os.environ.items() if not k.startswith("PDF_REVIEW_")
        } | {"PDF_REVIEW_DATA_DIR": str(work / "data"), "PYTHONUTF8": "1"}

        def run(*command: str) -> str:
            print(f"\n$ pdf-accessibility-review {' '.join(command)}", flush=True)
            p = subprocess.run(
                [app, *command],
                cwd=work,
                env=env,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                check=False,
            )
            print(p.stdout, flush=True)
            if p.returncode:
                raise SystemExit(f"FAILED: {command[0]} (exit {p.returncode})")
            return p.stdout

        shutil.copy(args.sample, work / "in.pdf")
        run("setup")
        run("doctor")
        run("detect", "in.pdf", "-o", "blocks.json")
        run("propose", "blocks.json", "in.pdf", "-o", "reviewed.json")
        said = run("export", "reviewed.json", "-o", "out.pdf", "--check")
        if "machine checks passed" not in said or not (work / "out.pdf").is_file():
            raise SystemExit("FAILED: the export did not pass the machine checks")
        check_server(app, work, env)
        # Computers with Java 21 or later keep using it, and then the download was not tried.
        java = (work / "data" / "tools" / "java").is_dir()
        print(f"\nPASSED (Java {'downloaded' if java else 'was already there'})")
    return 0


def check_server(app: str, work: Path, env: dict[str, str]) -> None:
    print("\n$ pdf-accessibility-review serve --no-browser", flush=True)
    server = subprocess.Popen(
        [app, "serve", "--no-browser"],
        cwd=work,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    # Ends the wait below when the server never prints its link.
    timer = threading.Timer(120, server.kill)
    timer.start()
    try:
        assert server.stdout
        link = next((x for x in server.stdout if "/?token=" in x), None)
        if link is None:
            raise SystemExit("FAILED: the server did not start")
        browser = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )
        page = open_when_ready(browser, link.split(": ", 1)[1].strip())
        if '<div id="root">' not in page:
            raise SystemExit("FAILED: the server does not show the review UI")
        print("the review UI opens", flush=True)
    finally:
        timer.cancel()
        server.terminate()
        server.wait(30)


def open_when_ready(browser: urllib.request.OpenerDirector, url: str) -> str:
    """The link is printed just before the server accepts connections."""
    wait = threading.Event()
    for _ in range(60):
        try:
            with browser.open(url, timeout=30) as r:
                return r.read().decode("utf-8")
        except ConnectionError:
            wait.wait(0.5)
        except OSError as e:
            if not isinstance(getattr(e, "reason", None), ConnectionError):
                raise
            wait.wait(0.5)
    raise SystemExit("FAILED: the server does not answer")


if __name__ == "__main__":
    raise SystemExit(main())
