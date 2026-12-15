"""Processing an uploaded PDF into a reviewable document, and the worker that runs it.

Stages (each recorded in the store, which the API streams to the UI):
  detecting  Docling proposes blocks (the slow, memory-heavy step)
  proposing  blocks -> the reviewed-document contract
  fonts      the font report on the original (veraPDF); skipped, with a note, when veraPDF is missing
  ready      the reviewer can start

The model worker is one long-lived process (spawned, not forked): Docling's models load once, the
API stays responsive while a document is detected, and an out-of-memory crash takes down the
worker, not the server. Documents are processed one at a time. Tests use the in-process thread
worker with a stand-in detector.
"""

from __future__ import annotations

import multiprocessing as mp
import queue
import threading
from collections.abc import Callable
from pathlib import Path

from pdfua_remediator.server.store import PROCESSING_DONE, Store

# (pdf path) -> {"blocks": [...], ...}: the `detect` command's JSON
DetectFn = Callable[[Path], dict]


def docling_detect(pdf: Path) -> dict:
    from pdfua_remediator.detect import detect

    return detect(pdf).to_dict()


def _page_count(pdf: Path) -> int:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    try:
        return len(doc)
    finally:
        doc.close()


def process(store: Store, doc_id: str, detect: DetectFn) -> None:
    """Run every stage for one document. Failures are recorded, never raised."""
    from pdfua_remediator.proposals import propose

    original = store.original(doc_id)
    stage = "detecting"
    try:
        store.update(doc_id, status=stage, pages=_page_count(original), error=None)
        blocks = detect(original)
        store.write_json(doc_id, "blocks.json", blocks)

        stage = "proposing"
        store.update(doc_id, status=stage)
        doc = store.get(doc_id)
        reviewed = propose(blocks["blocks"], str(original.resolve()))
        if reviewed["title"] == "Untitled":
            reviewed["title"] = Path(doc.name).stem
        store.write_json(doc_id, "reviewed.json", reviewed)

        stage = "fonts"
        store.update(doc_id, status=stage)
        store.write_json(doc_id, "fonts.json", _fonts(original))

        store.update(doc_id, status="ready")
    except Exception as exc:  # noqa: BLE001 - recorded for the UI, the worker keeps going
        store.update(
            doc_id, status="failed", error=f"{stage}: {type(exc).__name__}: {exc}"[:500]
        )


def _fonts(original: Path) -> dict:
    from pdfua_remediator.fonts import font_report
    from pdfua_remediator.verapdf import VeraPdfNotFound

    try:
        return {"available": True, **font_report(original).to_dict()}
    except VeraPdfNotFound as exc:
        return {"available": False, "reason": str(exc)}


def interrupted(store: Store) -> list[str]:
    """Documents a previous run left half-processed: they are queued again."""
    ids = [d.id for d in store.list() if d.status not in PROCESSING_DONE]
    for doc_id in ids:
        store.update(doc_id, status="queued")
    return ids


def _process_loop(data_dir: str, jobs, detect: DetectFn) -> None:
    store = Store(Path(data_dir))
    while True:
        doc_id = jobs.get()
        if doc_id is None:
            return
        process(store, doc_id, detect)


def _process_main(data_dir: str, jobs) -> None:  # entry point of the spawned process
    _process_loop(data_dir, jobs, docling_detect)


class Worker:
    """Runs `process` for queued documents, one at a time, in a separate process (default) or,
    with `detect` given, in a thread of this process (tests)."""

    def __init__(self, store: Store, detect: DetectFn | None = None):
        self.store = store
        self._detect = detect
        self._jobs = None
        self._runner = None

    def start(self) -> None:
        if self._detect is None:
            ctx = mp.get_context("spawn")
            self._jobs = ctx.Queue()
            self._runner = ctx.Process(
                target=_process_main,
                args=(str(self.store.data_dir), self._jobs),
                name="pdfua-model-worker",
                daemon=True,
            )
        else:
            self._jobs = queue.Queue()
            self._runner = threading.Thread(
                target=_process_loop,
                args=(str(self.store.data_dir), self._jobs, self._detect),
                name="pdfua-worker",
                daemon=True,
            )
        self._runner.start()
        for doc_id in interrupted(self.store):
            self.submit(doc_id)

    def submit(self, doc_id: str) -> None:
        self._jobs.put(doc_id)

    def stop(self, timeout: float = 10) -> None:
        if self._runner is None:
            return
        self._jobs.put(None)
        self._runner.join(timeout)
        if isinstance(self._runner, mp.process.BaseProcess) and self._runner.is_alive():
            self._runner.terminate()  # mid-detection: the document is re-queued at next start
        self._runner = None
