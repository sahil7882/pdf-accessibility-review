"""Folders and files whose names Java can't read on a Windows command line."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from test_export import _writer_available, make_pdf

from pdf_accessibility_review import tools, verapdf
from pdf_accessibility_review.export import export
from pdf_accessibility_review.locations import writer_classes

NAME = "Łukasz 文档 100%"
WORDS = "Übersicht für Łódź"


def reviewed(pdf: Path) -> dict:
    boxes = {"Annual Report": [70, 695, 260, 718], WORDS: [300, 100, 320, 120]}
    return {
        "source": str(pdf),
        "title": "t",
        "lang": "en",
        "elements": [
            {"type": "H", "level": 1, "page": 1, "bbox": box, "text": text}
            for text, box in boxes.items()
        ],
        "artifacts": [],
        "edits": [],
    }


def checked_export(folder: Path) -> None:
    pdf = folder / "Prüfung 文.pdf"
    make_pdf(pdf, [[(700, "Annual Report", 20)]])
    result = export(reviewed(pdf), folder / "łout.pdf", workdir=folder, check=True)
    assert (folder / "łout.pdf").exists()
    # The base-14 font of the test file isn't embedded; every other rule passes.
    assert set(result.ua1_failed) <= {"7.21.4.1-1"}
    assert result.fidelity_problems == []
    # There is nothing in the second box. The warning quotes the words as they are.
    assert [w for w in result.writer.warnings if WORDS in w]


def _available() -> bool:
    try:
        verapdf.find_verapdf()
    except verapdf.VeraPdfNotFound:
        return False
    return _writer_available()


needs_java = pytest.mark.skipif(
    not _available(), reason="Java writer or veraPDF missing"
)


@needs_java
def test_everything_works_in_a_folder_with_special_letters(tmp_path, monkeypatch):
    folder = tmp_path / NAME
    folder.mkdir()
    if sys.platform == "win32" and tools._short_path(folder) == str(folder):
        pytest.skip("this drive has no short names")
    jar = folder / "accessure.jar"
    shutil.copy(tools.accessure_jar(), jar)
    shutil.copytree(writer_classes(), folder / "classes")
    monkeypatch.setenv("PDF_REVIEW_ACCESSURE", str(jar))
    monkeypatch.setenv("PDF_REVIEW_WRITER_CLASSES", str(folder / "classes"))
    if tools.verapdf_jar().exists():
        shutil.copy(tools.verapdf_jar(), folder / "verapdf.jar")
        monkeypatch.setenv("PDF_REVIEW_VERAPDF", str(folder / "verapdf.jar"))
    monkeypatch.setenv("TEMP", str(folder))
    monkeypatch.setenv("TMP", str(folder))
    checked_export(folder)


@needs_java
def test_documents_need_no_short_names(tmp_path, monkeypatch):
    # Many drives have none; only the program parts depend on them.
    monkeypatch.setattr(tools, "_short_path", lambda path: None)
    folder = tmp_path / NAME
    folder.mkdir()
    checked_export(folder)


def test_without_a_short_name_the_person_is_told_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "java_can_read", lambda path: path.name.isascii())
    monkeypatch.setattr(tools, "_short_path", lambda path: str(path))
    assert tools.for_java(tmp_path / "java") == str(tmp_path / "java")
    with pytest.raises(tools.JavaNotFound, match="plain letters"):
        tools.for_java(tmp_path / NAME)


def test_java_itself_must_be_in_a_folder_it_can_read(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "java_can_read", lambda path: str(path).isascii())
    monkeypatch.setattr(tools, "java_version", lambda java: None)
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.delenv("PDF_REVIEW_JAVA", raising=False)
    # `setup` says so before it downloads anything.
    monkeypatch.setattr(tools, "fetch", lambda *a: pytest.fail("downloaded"))
    with pytest.raises(tools.DownloadFailed, match="Program Files"):
        tools._setup_java(tmp_path / NAME)
    # One that is there already isn't used; the one on PATH is.
    monkeypatch.setattr(tools, "downloaded_java", lambda: tmp_path / NAME / "java")
    with pytest.raises(tools.JavaNotFound, match="not found"):
        tools.find_java()
    monkeypatch.setattr(tools.shutil, "which", lambda name: "java")
    assert tools.find_java() == Path("java")
    monkeypatch.setenv("PDF_REVIEW_JAVA", str(tmp_path / NAME / "java"))
    with pytest.raises(tools.JavaNotFound, match="can't run from"):
        tools.find_java()
