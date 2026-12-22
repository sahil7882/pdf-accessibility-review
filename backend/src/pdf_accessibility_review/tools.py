"""Download the pinned third-party tools the app needs, and verify their checksums (`setup`).

- Accessure (Apache-2.0, with third-party parts listed in the jar), the tag-writing engine the Java
  writer is built on. Pinned: its engine is not a public API. Downloaded from its own releases, so
  this project does not redistribute it.

A Java runtime and veraPDF are installed separately; see the README.
"""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from pdf_accessibility_review.locations import tools_dir

ACCESSURE_VERSION = "0.1.14"  # upgrade deliberately
ACCESSURE_URL = (
    "https://github.com/opendataloader-project/opendataloader-pdf-accessure/releases/download/"
    f"v{ACCESSURE_VERSION}/opendataloader-pdf-accessure-{ACCESSURE_VERSION}-shaded.jar"
)
ACCESSURE_SHA256 = "d0cee0d36f653209a4c02a297a9645eaeef589f9dc2a3cb7174893750dd8a6d8"


class DownloadFailed(RuntimeError):
    pass


def accessure_jar(tools: Path | None = None) -> Path:
    name = f"accessure-{ACCESSURE_VERSION}-shaded.jar"
    return (tools or tools_dir()) / "accessure" / name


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
    try:
        with urllib.request.urlopen(url, timeout=120) as r, part.open("wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except OSError as e:  # no network, a proxy, a full disk
        part.unlink(missing_ok=True)
        raise DownloadFailed(f"could not download {url}: {e}") from e
    got = sha256(part)
    if got != expected:
        part.unlink()
        raise DownloadFailed(
            f"checksum mismatch for {url}: got {got}, expected {expected}"
        )
    part.replace(dest)
    print(f"ok: {dest}")


def setup(tools: Path | None = None) -> None:
    """Fetch what is missing; what is already there and intact is kept."""
    fetch(ACCESSURE_URL, accessure_jar(tools), ACCESSURE_SHA256)
