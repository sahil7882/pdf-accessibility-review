"""Read many formulas with the model in the background: the reviewer's "read them all" choice.

One pass per document at a time, in its own thread. The local model is shared (with its lock)
with the one-box suggestions, which wait at most one formula. An AI provider's reader is given
per pass; it reads several crops at once (`parallel`). Crops are always rendered one at a time,
in the pass's thread (pdfium is not thread-safe). Results are kept in memory for the
running pass and written to `formula_reads.json` as they come, so a restart keeps what was read
(the pass itself stops; its state then reads "stopped"). The LaTeX is a model's reading: the UI
marks every formula it is applied to as not checked by a person.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from pdf_accessibility_review.ai.providers import ProviderError
from pdf_accessibility_review.formulas import Recognizer, clean, crop
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.wording import nr

log = logging.getLogger(__name__)

MAX_BOXES = 20_000
SAVE_EVERY = 10  # results between writes of formula_reads.json
FILE = "formula_reads.json"


class Busy(RuntimeError):
    """A pass is already running for this document."""


@dataclass
class _Pass:
    boxes: list[dict]
    model: str
    recognizer: Recognizer
    reader: str = "local"  # local | ai
    started: float = field(default_factory=time.time)
    state: str = "running"  # running | done | cancelled | failed
    error: str | None = None
    results: list[dict] = field(default_factory=list)
    seconds: float = 0.0  # model time so far, for the estimate
    cancel: threading.Event = field(default_factory=threading.Event)

    def status(self, since: int = 0) -> dict:
        done = len(self.results)
        return {
            "state": self.state,
            "total": len(self.boxes),
            "done": done,
            "failed": sum(1 for r in self.results if "error" in r),
            "model": self.model,
            "reader": self.reader,
            "error": self.error,
            "seconds_per_formula": round(self.seconds / done, 2) if done else None,
            "since": since,
            "results": self.results[since:],
        }


class FormulaReads:
    def __init__(self, store: Store, recognizer: Recognizer):
        self._store = store
        self._recognizer = recognizer
        self._passes: dict[str, _Pass] = {}
        self._lock = threading.Lock()

    def start(
        self, doc_id: str, boxes: list[dict], recognizer: Recognizer | None = None
    ) -> dict:
        """Read the boxes with `recognizer` (an AI provider's reader), else the local model."""
        chosen = recognizer or self._recognizer
        with self._lock:
            current = self._passes.get(doc_id)
            if current and current.state == "running":
                raise Busy("formulas are already being read for this document")
            job = _Pass(
                boxes,
                getattr(chosen, "name", "model"),
                chosen,
                "ai" if recognizer is not None else "local",
            )
            self._passes[doc_id] = job
        threading.Thread(
            target=self._run,
            args=(doc_id, job),
            name=f"pdf-review-formulas-{doc_id[:8]}",
            daemon=True,
        ).start()
        log.info("%s: reading %d formulas with %s", doc_id, len(boxes), job.model)
        return job.status()

    def status(self, doc_id: str, since: int = 0) -> dict | None:
        with self._lock:
            job = self._passes.get(doc_id)
        if job:
            return job.status(since)
        saved = self._store.read_json(doc_id, FILE)
        if saved is None:
            return None
        if saved.get("state") == "running":  # the server stopped while it ran
            saved["state"] = "stopped"
        saved["since"] = since
        saved["results"] = saved.get("results", [])[since:]
        return saved

    def cancel(self, doc_id: str) -> dict | None:
        with self._lock:
            job = self._passes.get(doc_id)
        if job and job.state == "running":
            job.cancel.set()
        return self.status(doc_id)

    def forget(self, doc_id: str) -> None:
        """The document is being deleted: stop its pass and drop it."""
        with self._lock:
            job = self._passes.pop(doc_id, None)
        if job:
            job.cancel.set()

    def _save(self, doc_id: str, job: _Pass) -> None:
        try:
            self._store.write_json(doc_id, FILE, job.status())
        except (OSError, KeyError):  # the document was deleted meanwhile
            job.cancel.set()

    def _run(self, doc_id: str, job: _Pass) -> None:
        width = max(1, int(getattr(job.recognizer, "parallel", 1)))
        pool = (
            ThreadPoolExecutor(width, thread_name_prefix="pdf-review-read")
            if width > 1
            else None
        )
        try:
            pdf: Path = self._store.original(doc_id)
            for start in range(0, len(job.boxes), width):
                if job.cancel.is_set():
                    job.state = "cancelled"
                    break
                window = job.boxes[start : start + width]
                began = time.perf_counter()
                images = []
                for box in window:
                    try:
                        images.append(crop(pdf, box["page"], box["bbox"]))
                    except ValueError as e:  # an empty or off-page box: nothing to show
                        images.append(e)
                read = (pool.map if pool else map)(self._read_one(job), images)
                for box, outcome in zip(window, list(read), strict=True):
                    if isinstance(outcome, Exception):
                        job.results.append({**box, "error": str(outcome)})
                    else:
                        job.results.append({**box, "latex": outcome})
                # Wall time per window: with several in flight, the estimate is per formula.
                job.seconds += time.perf_counter() - began
                if len(job.results) % SAVE_EVERY < len(window):
                    self._save(doc_id, job)
            else:
                job.state = "done"
        except (
            ProviderError
        ) as e:  # key refused, no network: every box would fail the same
            log.info("%s: reading formulas stopped: %s", doc_id, e)
            job.state = "failed"
            job.error = str(e)[:500]
        except Exception as e:  # the model could not run at all (download, memory)
            log.exception("%s: reading formulas failed", doc_id)
            job.state = "failed"
            job.error = f"{type(e).__name__}: {e}"[:500]
        finally:
            if pool:
                pool.shutdown(wait=False, cancel_futures=True)
        log.info(  # counts only: LaTeX is document content
            "%s: formula pass %s, %d of %d read",
            doc_id,
            job.state,
            len(job.results),
            len(job.boxes),
        )
        self._save(doc_id, job)

    @staticmethod
    def _read_one(job: _Pass):
        def read(image):
            if isinstance(image, Exception):
                return image
            try:
                return clean(job.recognizer(image))
            except ValueError as e:  # this image only (declined, no formula, cut off)
                return e

        return read


def valid_boxes(body: object, pages: int) -> tuple[list[dict], str | None]:
    """[{page, bbox}] from a request body {"boxes": [...]}, or a problem to report."""
    boxes = body.get("boxes") if isinstance(body, dict) else None
    if not isinstance(boxes, list) or not boxes:
        return [], "'boxes' must be a non-empty list of {page, bbox}"
    if len(boxes) > MAX_BOXES:
        return [], f"at most {MAX_BOXES} formulas in one pass"
    out = []
    for i, b in enumerate(boxes):
        page = b.get("page") if isinstance(b, dict) else None
        bbox = b.get("bbox") if isinstance(b, dict) else None
        if not isinstance(page, int) or not 1 <= page <= pages:
            return [], f"box {nr(i)}: page is not in the document"
        if not (
            isinstance(bbox, list)
            and len(bbox) == 4
            and all(isinstance(v, int | float) for v in bbox)
        ):
            return [], f"box {nr(i)}: bbox must be [x0, y0, x1, y1]"
        out.append({"page": page, "bbox": bbox})
    return out, None
