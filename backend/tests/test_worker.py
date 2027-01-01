"""The model worker's process: what happens when it dies, and when veraPDF fails."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest
from stand_in_workers import broken_worker, fragile_worker, one_block
from test_export import make_pdf

from pdf_accessibility_review import verapdf
from pdf_accessibility_review.server import worker as worker_mod
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.server.worker import Worker


@pytest.fixture
def worker(tmp_path):
    w = Worker(Store(tmp_path / "data"))
    w._main = fragile_worker
    yield w
    w.stop()


def add(worker: Worker, tmp_path: Path, name: str, *, fatal: bool = False) -> str:
    path = tmp_path / name
    make_pdf(path, [[(700, "Annual Report", 20)]])
    data = path.read_bytes() + (b"\n% fatal\n" if fatal else b"")
    return worker.store.create(name, data).id


def wait(worker: Worker, *ids: str) -> list[str]:
    end = time.time() + 60
    while time.time() < end:
        found = [worker.store.get(i).status for i in ids]
        if set(found) <= {"ready", "failed"}:
            return found
        time.sleep(0.05)
    raise AssertionError(f"still {found}")


def test_a_worker_that_dies_fails_its_document_and_is_replaced(worker, tmp_path):
    first, fatal, last = (
        add(worker, tmp_path, "a.pdf"),
        add(worker, tmp_path, "b.pdf", fatal=True),
        add(worker, tmp_path, "c.pdf"),
    )
    worker.start()  # all three are queued
    assert wait(worker, first, fatal, last) == ["ready", "failed", "ready"]
    assert "ran out of memory" in worker.store.get(fatal).error
    with worker.store.processing(fatal) as free:
        assert free  # it can be deleted


def test_a_worker_that_ended_while_idle_is_replaced_at_the_next_document(
    worker, tmp_path
):
    worker.start()
    old = worker._runner
    old.terminate()
    old.join()
    doc = add(worker, tmp_path, "a.pdf")
    worker.submit(doc)
    assert wait(worker, doc) == ["ready"]
    assert worker._runner is not old


def test_a_worker_that_never_starts_is_given_up_until_the_next_document(
    worker, tmp_path
):
    worker._main = broken_worker
    a, b = add(worker, tmp_path, "a.pdf"), add(worker, tmp_path, "b.pdf")
    worker.start()
    assert wait(worker, a, b) == ["failed", "failed"]
    assert "could not be started" in worker.store.get(a).error
    worker._main = fragile_worker
    c = add(worker, tmp_path, "c.pdf")
    worker.submit(c)
    assert wait(worker, c) == ["ready"]


def test_stopping_starts_no_new_worker(worker, tmp_path):
    worker.start()
    doc = add(worker, tmp_path, "a.pdf")
    worker.stop(timeout=30)
    time.sleep(0.3)
    assert worker._runner is None
    assert worker.store.get(doc).status == "queued"


@pytest.mark.parametrize(
    "answer",
    [
        subprocess.CompletedProcess([], 1, "", "java.lang.OutOfMemoryError"),
        subprocess.TimeoutExpired("verapdf", 900),
        OSError(13, "Access is denied"),
    ],
    ids=["no result", "hangs", "does not start"],
)
def test_a_failed_verapdf_run_leaves_the_document_usable(tmp_path, monkeypatch, answer):
    limits = []

    def run(*args, timeout, **more):
        limits.append(timeout)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(verapdf, "find_verapdf", lambda: ["verapdf"])
    monkeypatch.setattr(verapdf.subprocess, "run", run)
    store = Store(tmp_path / "data")
    path = tmp_path / "a.pdf"
    make_pdf(path, [[(700, "Annual Report", 20)]])
    doc = store.create("a.pdf", path.read_bytes())
    worker_mod.process(store, doc.id, one_block)
    assert store.get(doc.id).status == "ready"
    fonts = store.read_json(doc.id, "fonts.json")
    assert fonts["available"] is False
    assert "could not check this PDF" in fonts["reason"]
    assert limits == [verapdf.TIMEOUT]
    with pytest.raises(verapdf.VeraPdfFailed) as e:
        verapdf.validate(path)
    assert str(tmp_path) not in str(e.value)  # no folder names in what people share
