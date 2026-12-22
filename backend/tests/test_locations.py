"""Where the app finds its parts: a development checkout, an installed package, or settings."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from pdf_accessibility_review import locations, tools, verapdf, writer
from pdf_accessibility_review.verapdf import VeraPdfNotFound, find_verapdf
from pdf_accessibility_review.writer import WriterNotFound, classpath


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """No checkout around the package, as after an install."""
    monkeypatch.setattr(locations, "_REPO", tmp_path / "site-packages")
    monkeypatch.setattr(locations, "BUNDLED", tmp_path / "bundled")
    monkeypatch.setenv("PDF_REVIEW_DATA_DIR", str(tmp_path / "data"))
    for name in ("UI_DIR", "WRITER_CLASSES", "ACCESSURE", "VERAPDF", "JAVA"):
        monkeypatch.delenv(f"PDF_REVIEW_{name}", raising=False)
    return tmp_path


def test_a_checkout_uses_what_was_built_in_place(monkeypatch):
    for name in ("UI_DIR", "WRITER_CLASSES"):
        monkeypatch.delenv(f"PDF_REVIEW_{name}", raising=False)
    repo = locations.checkout()
    assert repo and (repo / "writer" / "src").is_dir()
    assert locations.ui_dir() == repo / "frontend" / "dist"
    assert locations.writer_classes() == repo / "writer" / "build"
    assert locations.tools_dir() == repo / "tools"


def test_an_installed_package_uses_its_own_parts(installed):
    assert locations.checkout() is None
    assert locations.ui_dir() == installed / "bundled" / "ui"
    assert locations.writer_classes() == installed / "bundled" / "writer"
    assert locations.tools_dir() == installed / "data" / "tools"


def test_settings_come_first(installed, monkeypatch):
    monkeypatch.setenv("PDF_REVIEW_UI_DIR", str(installed / "ui"))
    monkeypatch.setenv("PDF_REVIEW_WRITER_CLASSES", str(installed / "classes"))
    assert locations.ui_dir() == installed / "ui"
    assert locations.writer_classes() == installed / "classes"


def test_missing_tools_say_what_to_do(installed, monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(WriterNotFound, match="pdf-accessibility-review setup"):
        classpath()
    with pytest.raises(VeraPdfNotFound, match="pdf-accessibility-review setup"):
        find_verapdf()
    with pytest.raises(tools.JavaNotFound, match="pdf-accessibility-review setup"):
        tools.find_java()
    tools.verapdf_jar().parent.mkdir(parents=True)
    tools.verapdf_jar().touch()  # there, but nothing to run it with
    with pytest.raises(VeraPdfNotFound, match="needs Java"):
        find_verapdf()
    report = tools.doctor()
    assert [part for part, works, _ in report if not works] == [
        "Java",
        "Tag writer",
        "veraPDF",
        "Review UI",
    ]


def test_a_download_is_kept_only_when_its_checksum_matches(tmp_path):
    source, dest = tmp_path / "a.jar", tmp_path / "tools" / "a.jar"
    source.write_bytes(b"jar")
    with pytest.raises(tools.DownloadFailed, match="checksum"):
        tools.fetch(source.as_uri(), dest, "0" * 64)
    assert list(dest.parent.iterdir()) == []
    good = hashlib.sha256(b"jar").hexdigest()
    tools.fetch(source.as_uri(), dest, good)
    source.unlink()  # not downloaded again
    tools.fetch(source.as_uri(), dest, good)
    assert dest.read_bytes() == b"jar"
    with pytest.raises(tools.DownloadFailed, match="could not download"):
        tools.fetch(source.as_uri(), tmp_path / "b.jar", good)
    assert not list(tmp_path.glob("b.jar*"))


def test_the_downloaded_java_is_used_before_the_one_on_path(installed, monkeypatch):
    monkeypatch.setattr(tools.shutil, "which", lambda name: "/usr/bin/java")
    assert tools.find_java() == Path("/usr/bin/java")
    # macOS archives keep the program deeper than the others do.
    java = tools.tools_dir() / "java" / "jdk/Contents/Home/bin" / tools._JAVA_EXE
    java.parent.mkdir(parents=True)
    java.touch()
    assert tools.find_java() == java
    monkeypatch.setenv("PDF_REVIEW_JAVA", "/opt/java")
    assert tools.find_java() == Path("/opt/java")


@pytest.mark.parametrize(
    ("on_path", "downloads"), [(24, False), (21, False), (17, True), (None, True)]
)
def test_java_is_downloaded_only_when_there_is_none_new_enough(
    tmp_path, monkeypatch, on_path, downloads
):
    monkeypatch.delenv("PDF_REVIEW_JAVA", raising=False)
    monkeypatch.setattr(tools.shutil, "which", lambda name: "path-java")
    monkeypatch.setattr(
        tools, "java_version", lambda j: on_path if str(j) == "path-java" else 21
    )
    monkeypatch.setattr(tools.sys, "platform", "linux")
    monkeypatch.setattr(tools.platform, "machine", lambda: "x86_64")
    fetched = []

    def fetch(url, dest, checksum):
        fetched.append(url)
        with zipfile.ZipFile(tmp_path / "x.zip", "w") as z:
            z.writestr(f"jdk/bin/{tools._JAVA_EXE}", "")
        with tarfile.open(dest, "w:gz") as t, zipfile.ZipFile(tmp_path / "x.zip") as z:
            z.extractall(tmp_path / "x")
            t.add(tmp_path / "x" / "jdk", "jdk")

    monkeypatch.setattr(tools, "fetch", fetch)
    folder = tmp_path / "tools"
    folder.mkdir()
    tools._setup_java(folder)
    assert bool(fetched) is downloads
    assert (tools.downloaded_java(folder) is not None) is downloads
    if downloads:
        assert "jre_x64_linux" in fetched[0]
        assert [p.name for p in folder.iterdir()] == ["java"]  # no archive left


def test_a_computer_without_a_java_download_is_told_what_to_do(tmp_path, monkeypatch):
    monkeypatch.delenv("PDF_REVIEW_JAVA", raising=False)
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(tools.platform, "machine", lambda: "riscv64")
    with pytest.raises(tools.DownloadFailed, match="install Java 21"):
        tools._setup_java(tmp_path)


def test_failed_rules_come_in_clause_order(monkeypatch):
    def rule(clause, test, status="failed"):
        return {
            "clause": clause,
            "testNumber": test,
            "status": status,
            "description": "",
        }

    rules = [rule("7.21.7", 1), rule("7.2", 10), rule("5", 1), rule("7.2", 2)]
    rules.append(rule("7.1", 1, "passed"))
    job = {"validationResult": [{"details": {"ruleSummaries": rules}}]}
    monkeypatch.setattr(verapdf, "find_verapdf", lambda: ["verapdf"])
    monkeypatch.setattr(
        verapdf.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(
            a, 1, json.dumps({"report": {"jobs": [job]}}), ""
        ),
    )
    found = [r.rule for r in verapdf.validate(Path("x.pdf"))]
    assert found == ["5-1", "7.2-2", "7.2-10", "7.21.7-1"]


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("usage: ReviewedTagWriter reviewed.json out.pdf", None),
        ("java.lang.UnsupportedClassVersionError: x", "newer Java"),
        ("Error: Could not find or load main class", "does not start"),
    ],
)
def test_doctor_starts_the_writer(monkeypatch, answer, problem):
    monkeypatch.setattr(writer, "find_java", lambda: Path("java"))
    monkeypatch.setattr(writer, "classpath", lambda: "")
    monkeypatch.setattr(
        writer.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 2, "", answer),
    )
    if problem is None:
        writer.check()
        return
    with pytest.raises(writer.WriterNotFound, match=problem):
        writer.check()
