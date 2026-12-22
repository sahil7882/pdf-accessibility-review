"""Where the app finds its parts: a development checkout, an installed package, or settings."""

from __future__ import annotations

import hashlib

import pytest

from pdf_accessibility_review import locations, tools
from pdf_accessibility_review.verapdf import VeraPdfNotFound, find_verapdf
from pdf_accessibility_review.writer import WriterNotFound, classpath


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """No checkout around the package, as after an install."""
    monkeypatch.setattr(locations, "_REPO", tmp_path / "site-packages")
    monkeypatch.setattr(locations, "BUNDLED", tmp_path / "bundled")
    monkeypatch.setenv("PDF_REVIEW_DATA_DIR", str(tmp_path / "data"))
    for name in ("UI_DIR", "WRITER_CLASSES", "ACCESSURE", "VERAPDF"):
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
    with pytest.raises(VeraPdfNotFound, match="PATH"):
        find_verapdf()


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
