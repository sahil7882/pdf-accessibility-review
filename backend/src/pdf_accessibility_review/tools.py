"""The third-party tools the app runs: download them (`setup`), find them, check them (`doctor`).

Everything is pinned, checksum verified, downloaded from its own publisher and run as a separate
process; none of it is part of this package:

- Accessure (Apache-2.0, with third-party parts listed in the jar), the tag-writing engine the Java
  writer is built on. Pinned: its engine is not a public API.
- veraPDF's command line (MPL-2.0 or GPL-3.0+), the PDF/UA-1 validator.
- Eclipse Temurin (GPL-2.0 with the Classpath Exception), a Java runtime for the two above, only
  when the computer has no Java that is new enough.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from pdf_accessibility_review.locations import tools_dir

ACCESSURE_VERSION = "0.1.14"  # upgrade deliberately
ACCESSURE_URL = (
    "https://github.com/opendataloader-project/opendataloader-pdf-accessure/releases/download/"
    f"v{ACCESSURE_VERSION}/opendataloader-pdf-accessure-{ACCESSURE_VERSION}-shaded.jar"
)
ACCESSURE_SHA256 = "d0cee0d36f653209a4c02a297a9645eaeef589f9dc2a3cb7174893750dd8a6d8"

VERAPDF_VERSION = "1.30.4"
VERAPDF_URL = (
    "https://repo1.maven.org/maven2/org/verapdf/apps/cli/"
    f"{VERAPDF_VERSION}/cli-{VERAPDF_VERSION}.jar"
)
VERAPDF_SHA256 = "f00c4d2a18dd3af7e9450bc9ac6688726fc4acf1a9d97d52e3e992021e84f93e"

JAVA_MINIMUM = 21  # what scripts/build_package.py compiles the tag writer for
JAVA_BASE = "https://github.com/adoptium/temurin21-binaries/releases/download/"
# (sys.platform, processor) -> (file under JAVA_BASE, sha256)
JAVA_DOWNLOADS = {
    ("linux", "x64"): (
        "jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_linux_hotspot_21.0.13.1_2.tar.gz",
        "18f44fab9065217f3ba61d0eef8a7b5f3c3713aa7293001b0d4ac10ede3850f0",
    ),
    ("linux", "aarch64"): (
        "jdk-21.0.13.1%2B2/OpenJDK21U-jre_aarch64_linux_hotspot_21.0.13.1_2.tar.gz",
        "52bc58323d9266538a6361a3cf8365fc1186dd9510d7f33f623681c4aabb7e72",
    ),
    ("darwin", "x64"): (
        "jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_mac_hotspot_21.0.13.1_2.tar.gz",
        "10cee6ba4cd83fd4613a3f0bb3ef9dddd68c68d5f3ccfcc7e456707c9e1eafe0",
    ),
    ("win32", "x64"): (
        "jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip",
        "e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1",
    ),
    ("darwin", "aarch64"): (
        "jdk-21.0.13.1%2B2/OpenJDK21U-jre_aarch64_mac_hotspot_21.0.13.1_2.tar.gz",
        "848feb1906c7de79de4f8391636042193fbd46eff86e26299506c4656f62c260",
    ),
    ("win32", "aarch64"): (
        "jdk-21.0.12.1%2B1/OpenJDK21U-jre_aarch64_windows_hotspot_21.0.12.1_1.zip",
        "e82cc17e0bf89a25b0b0ed106d072f2ea420587d0a6870534b71b1dce3ae28c3",
    ),
}
_JAVA_EXE = "java.exe" if sys.platform == "win32" else "java"


# Seconds before each new try of a download the server refused for now, or that broke off.
RETRY_WAITS = (5, 15, 45)
LONGEST_WAIT = 120  # a server that asks for more (Retry-After) is not waited for
_BUSY = {408, 429, 500, 502, 503, 504}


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


def _download(url: str, part: Path) -> None:
    with urllib.request.urlopen(url, timeout=120) as r, part.open("wb") as f:
        size = r.headers.get("Content-Length")
        while chunk := r.read(1 << 20):
            f.write(chunk)
        if size and f.tell() < int(
            size
        ):  # `read` ends quietly when the connection does
            raise ConnectionError(f"broke off after {f.tell()} of {size} bytes")


def _may_pass(e: OSError) -> bool:
    """Whether the same download can work a little later: a busy server or a lost connection. Not
    a missing file, a refused certificate, no network or a full disk; and not a timeout, which has
    already taken two minutes."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in _BUSY
    reason = e.reason if isinstance(e, urllib.error.URLError) else e
    return isinstance(reason, ConnectionError)


def _retry_wait(e: OSError, default: int) -> int | None:
    """Seconds to wait before trying again, or None to give up."""
    if not _may_pass(e):
        return None
    asked = e.headers.get("Retry-After") if hasattr(e, "headers") else None
    if asked and asked.isdecimal():
        return max(default, int(asked)) if int(asked) <= LONGEST_WAIT else None
    return default


def fetch(url: str, dest: Path, expected: str) -> None:
    if dest.exists() and sha256(dest) == expected:
        print(f"ok (already there): {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url}")
    for default in (*RETRY_WAITS, None):
        try:
            _download(url, part)
            break
        except OSError as e:  # no network, a proxy, a full disk
            part.unlink(missing_ok=True)
            wait = None if default is None else _retry_wait(e, default)
            if wait is None:
                later = _may_pass(e)
                hint = ". This may pass: run `setup` again later" if later else ""
                raise DownloadFailed(f"could not download {url}: {e}{hint}") from e
            print(f"{e}: trying again in {wait} seconds", flush=True)
            time.sleep(wait)
    got = sha256(part)
    if got != expected:
        part.unlink()
        raise DownloadFailed(
            f"checksum mismatch for {url}: got {got}, expected {expected}"
        )
    part.replace(dest)
    print(f"ok: {dest}")


def verapdf_jar(tools: Path | None = None) -> Path:
    return (tools or tools_dir()) / "verapdf" / f"cli-{VERAPDF_VERSION}.jar"


# --- Java ------------------------------------------------------------------------------------


class JavaNotFound(RuntimeError):
    pass


def downloaded_java(tools: Path | None = None) -> Path | None:
    """The runtime `setup` unpacked (its folder layout differs between systems)."""
    folder = (tools or tools_dir()) / "java"
    return next(iter(sorted(folder.glob(f"**/bin/{_JAVA_EXE}"))), None)


def find_java() -> Path:
    """PDF_REVIEW_JAVA, else the one `setup` downloaded, else the one on PATH."""
    chosen = os.environ.get("PDF_REVIEW_JAVA")
    downloaded = downloaded_java()
    if downloaded and not java_can_read(downloaded):
        downloaded = None  # the data folder was moved: it can't run from there
    found = chosen or downloaded or shutil.which("java")
    if not found:
        raise JavaNotFound(
            "Java not found: run `pdf-accessibility-review setup`, or set PDF_REVIEW_JAVA"
        )
    if not java_can_read(Path(found)):
        raise JavaNotFound(
            f"{_cannot_run_from(Path(found))}, and set PDF_REVIEW_JAVA to it"
        )
    return Path(found)


def _cannot_run_from(folder: Path) -> str:
    # Its short name starts Java, but Java then looks for its own parts under the long one.
    return (
        f"Java can't run from {folder}, because of the letters in that name. Install Java "
        f"{JAVA_MINIMUM} or later with its own installer, which puts it in Program Files"
    )


def java_can_read(path: Path) -> bool:
    """Whether Java gets this path right on its command line. On Windows it reads that in the
    system's code page: in most countries a name like "Łukasz" reaches it as "?ukasz"."""
    if sys.platform != "win32":
        return True
    try:
        str(path).encode("mbcs", "strict")
    except UnicodeEncodeError:
        return False
    return True


def for_java(path: Path) -> str:
    """The path of a jar or class folder as Java can read it: where the name is a problem, Windows'
    short one ("UKASZ~1")."""
    if java_can_read(path):
        return str(path)
    short = _short_path(path)
    if short and java_can_read(Path(short)):
        return short
    raise JavaNotFound(
        f"Java can't read the folder name in {path}. It has to be in a folder with plain letters "
        "only: for what `setup` downloads, set PDF_REVIEW_DATA_DIR to one and run `setup` again"
    )


def _short_path(path: Path) -> str | None:
    """None when the path doesn't exist. A drive without short names gives the path as it is."""
    import ctypes

    get = ctypes.windll.kernel32.GetShortPathNameW
    size = get(str(path), None, 0)
    buffer = ctypes.create_unicode_buffer(size + 1)
    return buffer.value if size and get(str(path), buffer, size + 1) else None


def java_version(java: Path) -> int | None:
    """The major version, or None when it doesn't run (macOS has a `java` that only says to
    install one)."""
    try:
        p = subprocess.run(
            [str(java), "-version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'version "(?:1\.)?(\d+)', p.stderr + p.stdout)
    return int(m[1]) if m and p.returncode == 0 else None


def _processor() -> str:
    name = platform.machine().lower()
    return {"amd64": "x64", "x86_64": "x64", "arm64": "aarch64"}.get(name, name)


def _setup_java(tools: Path) -> None:
    java = downloaded_java(tools) or os.environ.get("PDF_REVIEW_JAVA")
    java = java or shutil.which("java")
    version = java_version(Path(java)) if java else None
    if version and version >= JAVA_MINIMUM:
        print(f"ok (already there): Java {version}, {java}")
        return
    if not java_can_read(tools):
        raise DownloadFailed(f"{_cannot_run_from(tools)}, then run `setup` again")
    file, checksum = JAVA_DOWNLOADS.get((sys.platform, _processor()), (None, None))
    if not file:
        raise DownloadFailed(
            f"no Java download for {sys.platform} on {_processor()}: install Java "
            f"{JAVA_MINIMUM} or later yourself, then run `setup` again"
        )
    archive = tools / file.rsplit("/", 1)[1]
    fetch(JAVA_BASE + file, archive, checksum)
    unpack(archive, tools / "java")
    archive.unlink()
    java = downloaded_java(tools)
    if not java or not java_version(java):
        raise DownloadFailed(
            f"the downloaded Java does not run on this computer: install Java {JAVA_MINIMUM} "
            "or later yourself and set PDF_REVIEW_JAVA to it"
        )
    print(f"ok: Java {java_version(java)}, {java}")


def unpack(archive: Path, dest: Path) -> None:
    """Replace `dest` with the archive's content; an interrupted run leaves no half of it."""
    with tempfile.TemporaryDirectory(dir=archive.parent, prefix="unpack-") as tmp:
        content = Path(tmp) / "content"
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as z:
                z.extractall(content)
        else:
            with tarfile.open(archive) as t:
                t.extractall(content, filter="data")
        shutil.rmtree(dest, ignore_errors=True)
        content.replace(dest)


# --- setup and doctor ------------------------------------------------------------------------


def setup(tools: Path | None = None) -> None:
    """Fetch what is missing; what is already there and intact is kept."""
    tools = tools or tools_dir()
    tools.mkdir(parents=True, exist_ok=True)
    fetch(ACCESSURE_URL, accessure_jar(tools), ACCESSURE_SHA256)
    fetch(VERAPDF_URL, verapdf_jar(tools), VERAPDF_SHA256)
    _setup_java(tools)


def doctor() -> list[tuple[str, bool, str]]:
    """(part, whether it works, what was found or what to do) for everything the app needs."""
    from pdf_accessibility_review import locations
    from pdf_accessibility_review.verapdf import VeraPdfNotFound, version
    from pdf_accessibility_review.writer import WriterNotFound, check

    checks = []
    try:
        java = find_java()
        found = java_version(java)
        good = bool(found and found >= JAVA_MINIMUM)
        said = f"version {found}, {java}" if found else f"{java} does not run"
        need = f": version {JAVA_MINIMUM} or later is needed. Run `setup`"
        checks.append(("Java", good, said if good else said + need))
    except JavaNotFound as e:
        checks.append(("Java", False, str(e)))
    try:
        check()
        checks.append(("Tag writer", True, str(locations.writer_classes())))
    except WriterNotFound as e:
        checks.append(("Tag writer", False, str(e)))
    try:
        checks.append(("veraPDF", True, version()))
    except (VeraPdfNotFound, RuntimeError) as e:
        checks.append(("veraPDF", False, str(e)))
    ui = locations.ui_dir()
    built = (ui / "index.html").is_file()
    todo = f"not built at {ui}: run `corepack pnpm build` in frontend/"
    checks.append(("Review UI", built, str(ui) if built else todo))
    return checks
