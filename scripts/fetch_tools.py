"""Download the pinned third-party tools into tools/ (gitignored) and verify their checksums.

- Accessure (Apache-2.0), the tag-writing engine the Java writer is built on. Pinned: its engine is not a public API.

veraPDF is installed separately (it has its own installer); see README.md "Setup".

Usage (from backend/):  uv run python ../scripts/fetch_tools.py [--dest DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ACCESSURE_VERSION = "0.1.14"
ACCESSURE_URL = (
    "https://github.com/opendataloader-project/opendataloader-pdf-accessure/releases/download/"
    f"v{ACCESSURE_VERSION}/opendataloader-pdf-accessure-{ACCESSURE_VERSION}-shaded.jar"
)
ACCESSURE_SHA256 = "d0cee0d36f653209a4c02a297a9645eaeef589f9dc2a3cb7174893750dd8a6d8"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, dest: Path, expected: str) -> None:
    if dest.exists() and sha256(dest) == expected:
        print(f"ok (already there): {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url}")
    with urllib.request.urlopen(url, timeout=120) as r, part.open("wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    got = sha256(part)
    if got != expected:
        part.unlink()
        raise SystemExit(f"checksum mismatch for {url}: got {got}, expected {expected}")
    part.replace(dest)
    print(f"ok: {dest}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, default=ROOT / "tools")
    args = ap.parse_args()
    fetch(
        ACCESSURE_URL,
        args.dest / "accessure" / f"accessure-{ACCESSURE_VERSION}-shaded.jar",
        ACCESSURE_SHA256,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
