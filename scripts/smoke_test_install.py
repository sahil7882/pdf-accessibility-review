"""Try an installed copy of the app the way a new user would, without the repository around it.

Runs setup, doctor, detection, export with the machine checks, and the review server, with an empty
data folder and as if the computer had no Java. The structure detected in the sample must be the
expected one: the machine checks also pass on a wrong structure. Only the standard library, so any
Python can run it.

Usage:  python scripts/smoke_test_install.py [--app pdf-accessibility-review]
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path

SAMPLE = (
    Path(__file__).resolve().parent.parent
    / "spikes/samples/budget_embedded_untagged.pdf"
)
STRUCTURE = [
    "section_header",
    "section_header",
    "list_item",
    "list_item",
    "list_item",
    "section_header",
    "table",
    "text",
]
TABLE_CELLS = 12
SCAN = SAMPLE.with_name("syllabus_scanned.pdf")
FORM = SAMPLE.with_name("registration_form.pdf")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", default="pdf-accessibility-review")
    args = ap.parse_args()
    app = shutil.which(args.app)
    if app is None:
        raise SystemExit(f"{args.app} not found on PATH")
    # On Windows a virus scanner can still hold a file of the server that was just stopped.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        no_java(work / "no-java")
        env = {
            k: v for k, v in os.environ.items() if not k.startswith("PDF_REVIEW_")
        } | {"PDF_REVIEW_DATA_DIR": str(work / "data"), "PYTHONUTF8": "1"}
        env["PATH"] = os.pathsep.join([str(work / "no-java"), env["PATH"]])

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

        shutil.copy(SAMPLE, work / "in.pdf")
        run("setup")
        if not (work / "data" / "tools" / "java").is_dir():
            raise SystemExit("FAILED: setup did not download Java")
        run("doctor")
        run("detect", "in.pdf", "-o", "blocks.json")
        blocks = json.loads((work / "blocks.json").read_text("utf-8"))["blocks"]
        found = [b["type"] for b in blocks]
        cells = sum(len(b.get("cells") or []) for b in blocks)
        if found != STRUCTURE or cells != TABLE_CELLS:
            raise SystemExit(f"FAILED: detected {found} with {cells} table cells")
        print("the detected structure is the expected one", flush=True)
        run("propose", "blocks.json", "in.pdf", "-o", "reviewed.json")
        said = run("export", "reviewed.json", "-o", "out.pdf", "--check")
        if "machine checks passed" not in said or not (work / "out.pdf").is_file():
            raise SystemExit("FAILED: the export did not pass the machine checks")
        shutil.copy(SCAN, work / "scan.pdf")
        run("detect", "scan.pdf", "-o", "scan.json")
        lines = json.loads((work / "scan.json").read_text("utf-8")).get("recognised")
        if "History 210: The Modern World" not in [x["text"] for x in lines or []]:
            raise SystemExit("FAILED: the scanned page was not read")
        print(f"the scan was read: {len(lines)} lines", flush=True)
        shutil.copy(FORM, work / "form.pdf")
        run("detect", "form.pdf", "-o", "form.json")
        run("propose", "form.json", "form.pdf", "-o", "form-reviewed.json")
        said = run("export", "form-reviewed.json", "-o", "form-out.pdf")
        if "15 fields read where the page has them" not in said or "without a" in said:
            raise SystemExit("FAILED: the fields of the form were not named and placed")
        check_server(app, work, env)
        print("\nPASSED")
    return 0


def no_java(folder: Path) -> None:
    """A `java` that does not run, like the one macOS has before Java is installed."""
    folder.mkdir()
    if os.name == "nt":
        (folder / "java.bat").write_text("@exit /b 1\n", encoding="utf-8")
    else:
        (folder / "java").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (folder / "java").chmod(0o755)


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
