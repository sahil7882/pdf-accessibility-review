"""Files that another program has open: saving waits for it, and deleting leaves nothing behind.

Only Windows refuses to replace or remove an open file; elsewhere these tests pass at once."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from pdf_accessibility_review.server import store as store_mod
from pdf_accessibility_review.server.store import Store

READER = """
import sys, time
end = time.time() + 20
while time.time() < end:
    try:
        with open(sys.argv[1], "rb"):
            print("open", flush=True)
            time.sleep(0.03)
    except OSError:
        pass
    time.sleep(0.01)
"""


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "data")


@pytest.fixture
def doc(store) -> str:
    doc_id = store.create("a.pdf", b"%PDF-1.7").id
    store.write_json(doc_id, "reviewed.json", {"n": -1})
    return doc_id


def left(store: Store) -> list[str]:
    with closing(sqlite3.connect(store.db_path)) as db:
        return [r[0] for r in db.execute("SELECT id FROM deleted")]


def test_saves_and_reads_at_the_same_time_all_work(store, doc):
    errors, stop = [], threading.Event()

    def run(what, *args):
        try:
            what(*args)
        except (OSError, ValueError, AssertionError) as e:
            errors.append(e)
            stop.set()

    def read():
        while not stop.is_set():
            assert "n" in store.read_json(doc, "reviewed.json")
            assert store.version(doc, "reviewed.json")

    def save():
        for n in range(40):
            store.write_json(doc, "reviewed.json", {"n": n, "text": "word " * 20000})

    readers = [threading.Thread(target=run, args=(read,)) for _ in range(2)]
    writers = [threading.Thread(target=run, args=(save,)) for _ in range(2)]
    for t in readers + writers:
        t.start()
    for t in writers:
        t.join()
    stop.set()
    for t in readers:
        t.join()
    assert errors == []
    names = sorted(p.name for p in store.folder(doc).iterdir())
    assert names == ["original.pdf", "reviewed.json"]  # no temporary file left


def test_a_save_waits_for_another_program(store, doc):
    path = store.folder(doc) / "reviewed.json"
    reader = subprocess.Popen(
        [sys.executable, "-c", READER, str(path)], stdout=subprocess.PIPE
    )
    try:
        reader.stdout.readline()
        for n in range(15):
            store.write_json(doc, "reviewed.json", {"n": n})
    finally:
        reader.kill()
        reader.wait()
        reader.stdout.close()
    assert store.read_json(doc, "reviewed.json") == {"n": 14}


def test_the_tries_keep_no_steady_rhythm(monkeypatch):
    """A program that reads at the same rhythm would have the file open at every try."""
    waits = []
    monkeypatch.setattr(store_mod.time, "sleep", waits.append)

    def busy():
        if len(waits) < 20:
            raise PermissionError(13, "in use")
        return "saved"

    assert store_mod._patiently(busy) == "saved"
    assert len(set(waits)) > 10 and max(waits) <= store_mod._STEP


def test_a_deleted_document_goes_when_its_file_is_let_go(store, doc, monkeypatch):
    monkeypatch.setattr(store_mod, "_PATIENCE", 0.1)
    monkeypatch.setattr(store_mod, "_LATER", 0.05)
    folder = store.folder(doc)
    with store.original(doc).open("rb"):
        store.delete(doc)
        assert store.get(doc) is None  # off the list at once
    end = time.time() + 10
    while (folder.exists() or left(store)) and time.time() < end:
        time.sleep(0.02)
    assert not folder.exists() and left(store) == []


def test_what_was_still_open_when_the_app_closed_goes_at_the_next_start(
    store, doc, monkeypatch
):
    kept = store.create("b.pdf", b"%PDF-1.7").id
    unknown = store.data_dir / "documents" / ("0" * 32)
    unknown.mkdir()
    (unknown / "original.pdf").write_bytes(b"%PDF-1.7")
    monkeypatch.setattr(Store, "_remove_files", lambda self, doc_id: None)
    store.delete(doc)
    assert store.original(doc).exists() and left(store) == [doc]

    Store(store.data_dir).remove_deleted()
    assert not store.folder(doc).exists() and left(store) == []
    assert store.original(kept).exists()
    # Nobody deleted this one. After a lost database, that is every document.
    assert (unknown / "original.pdf").exists()


def test_a_waiting_document_leaves_nothing_behind(store):
    doc_id = store.create("a.pdf", b"%PDF-1.7").id
    assert store.drop_queued(doc_id)
    assert not store.folder(doc_id).exists() and left(store) == []


def test_a_save_that_fails_leaves_no_temporary_file(store, doc, monkeypatch):
    def refuse(self, target):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(store_mod, "_PATIENCE", 0.05)
    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(PermissionError):
        store.write_json(doc, "reviewed.json", {"n": 1})
    assert store.read_json(doc, "reviewed.json") == {"n": -1}
    assert not list(store.folder(doc).glob("*.tmp"))
