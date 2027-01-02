"""Processing an uploaded PDF into a reviewable document, and the worker that runs it.

Stages (each recorded in the store, which the API streams to the UI):
  recognising  only when pages have no text: a model reads them (`recognise`), and the text goes on
             a copy of the PDF, which the next stage works on
  detecting  Docling proposes blocks (the slow, memory-heavy step)
  proposing  blocks -> the reviewed-document contract
  fonts      veraPDF on the original: the font report, and how the existing tags fare if the PDF
             is already tagged; skipped, with a note, when veraPDF is missing or fails
  ready      the reviewer can start

The model worker is one long-lived process (spawned, not forked): Docling's models load once, the
API stays responsive while a document is detected, and an out-of-memory crash takes down the
worker, not the server. Then the document it was working on is marked as failed (trying again would
most likely end the same way), and a new worker takes the documents that wait. Documents are processed
one at a time. Tests use the in-process thread worker with a stand-in detector.

The worker exits when the server process ends, however it ends: a server killed outright (Task
Manager, a closed terminal, a script stopping `uv run`) never sends the stop message, and a
worker left behind would hold its memory and models until reboot. A document it was processing
is queued again at the next start.
"""

from __future__ import annotations

import multiprocessing as mp
import multiprocessing.connection
import os
import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pikepdf

from pdf_accessibility_review import logs
from pdf_accessibility_review.form_fields import XfaOnlyForm, refuse_xfa_only
from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.recognise import (
    pages_without_text,
    recognise,
    retext,
    used,
)
from pdf_accessibility_review.server.store import PROCESSING_DONE, Store, without_folder
from pdf_accessibility_review.text_layer import add_text_layer

log = logs.get("worker")

_NEEDS_PASSWORD = (
    "This PDF can't be opened without its password. Save a copy without the password in a PDF "
    "program, and add that copy."
)

# (pdf path) -> {"blocks": [...], ...}: the `detect` command's JSON
DetectFn = Callable[[Path], dict]


def docling_detect(pdf: Path) -> dict:
    from pdf_accessibility_review.detect import detect

    return detect(pdf).to_dict()


@one_at_a_time
def _page_count(pdf: Path) -> int:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    try:
        return len(doc)
    finally:
        doc.close()


def process(
    store: Store, doc_id: str, detect: DetectFn, default_lang: str | None = None
) -> None:
    """Run every stage for one queued document. Failures are recorded, never raised. A document
    that was deleted while it waited, or that another process is working on, is left alone.

    The document language is the one the PDF declares, else `default_lang`, else en-US.
    """
    if store.get(doc_id) is None:
        return
    with store.processing(doc_id) as ours:
        if ours and store.claim(doc_id):
            _process(store, doc_id, detect, default_lang)


def _process(
    store: Store, doc_id: str, detect: DetectFn, default_lang: str | None
) -> None:
    original = store.original(doc_id)
    stage = "detecting"
    began = t = time.perf_counter()

    def done(what: str) -> None:
        nonlocal t
        now = time.perf_counter()
        log.info("%s: %s in %.1f s", doc_id, what, now - t)
        t = now

    try:
        refuse_xfa_only(original)
        pages = _page_count(original)
        log.info("%s: processing %d pages", doc_id, pages)
        store.update(doc_id, status=stage, pages=pages, error=None)
        if scanned := pages_without_text(original):
            stage = "recognising"
            store.update(doc_id, status=stage)
            lines = recognise(original, scanned)
            if used(lines):
                add_text_layer(original, store.folder(doc_id) / "with-text.pdf", lines)
            done(f"recognised {len(lines)} lines on {len(scanned)} pages without text")
            stage = "detecting"
            store.update(doc_id, status=stage)
        else:
            lines = []
        blocks = detect(store.pages(doc_id))
        if lines:
            blocks["recognised"] = lines
        store.write_json(doc_id, "blocks.json", blocks)
        done(f"detected {len(blocks.get('blocks', []))} blocks")

        stage = "proposing"
        store.update(doc_id, status=stage)
        reviewed, tags = make_proposals(store, doc_id, blocks, default_lang)
        done(
            f"proposed {len(reviewed['elements'])} elements, "
            f"{len(reviewed['artifacts'])} artifacts, language {reviewed['lang']} "
            f"({reviewed.get('lang_from')}), "
            + (
                f"already tagged ({tags.coverage.percent(tags.coverage.tagged)}% of text)"
                if tags.tagged
                else "not tagged"
            )
        )

        stage = "fonts"
        store.update(doc_id, status=stage)
        fonts, tags.ua1_failed = _original_checks(original)
        store.write_json(doc_id, "fonts.json", fonts)
        store.write_json(doc_id, "existing_tags.json", tags.to_dict())
        done("font report" if fonts.get("available") else "font report skipped")

        store.update(doc_id, status="ready")
        log.info("%s: ready in %.1f s", doc_id, time.perf_counter() - began)
    except XfaOnlyForm as exc:  # nothing went wrong: say why as it is
        log.info("%s: refused: a form that exists only as XFA", doc_id)
        store.update(doc_id, status="failed", error=str(exc))
    except pikepdf.PasswordError:
        log.info("%s: refused: it needs a password", doc_id)
        store.update(doc_id, status="failed", error=_NEEDS_PASSWORD)
    except Exception as exc:  # logged and recorded for the UI; the worker keeps going
        log.exception("%s: failed while %s", doc_id, stage)
        why = f"{stage}: {type(exc).__name__}: {exc}"
        store.update(
            doc_id,
            status="failed",
            error=without_folder(why, store.folder(doc_id))[:500],
        )


def make_proposals(
    store: Store,
    doc_id: str,
    blocks: dict,
    default_lang: str | None = None,
    keep: dict | None = None,
):
    """blocks.json -> proposal_detected.json, proposal_tags.json (already-tagged originals) and
    a fresh reviewed.json. `keep`: a review whose title and language stay (a refresh).
    Returns (reviewed, existing-tags report)."""
    from pdf_accessibility_review.existing_tags import existing_tags
    from pdf_accessibility_review.proposals import choose_language, propose

    original = store.original(doc_id)
    doc = store.get(doc_id)
    if keep and keep.get("lang"):
        lang, lang_from = keep["lang"], keep.get("lang_from") or "default"
    else:
        lang, lang_from = choose_language(original, default_lang)
    tags = existing_tags(original)
    reviewed = propose(
        blocks["blocks"],
        str(original.resolve()),
        lang=lang,
        lang_from=lang_from,
        # Text a person has corrected survives a refresh.
        recognised=(keep or {}).get("recognised") or blocks.get("recognised"),
    )
    # The layout was detected with the text as it was first read.
    retext(reviewed["elements"], reviewed.get("recognised") or [])
    store.write_json(
        doc_id,
        "proposal_detected.json",
        {
            "elements": reviewed["elements"],
            "artifacts": reviewed["artifacts"],
            "notes": [],
        },
    )
    if tags.tagged:
        reviewed["tags_choice"] = None  # the reviewer decides: re-tag, repair or keep
        reviewed["elements_from"] = "detected"
        _propose_from_tags(store, doc_id, original, reviewed)
    if keep and keep.get("title"):
        reviewed["title"] = keep["title"]
    elif reviewed["title"] == "Untitled":
        reviewed["title"] = Path(doc.name).stem
    store.write_json(doc_id, "reviewed.json", reviewed)
    return reviewed, tags


def _propose_from_tags(
    store: Store, doc_id: str, original: Path, reviewed: dict
) -> None:
    """The repair proposal: elements from the original's own tags, with text they leave out
    added from the layout model's proposal. A failure here only means no repair option."""
    from pdf_accessibility_review.from_tags import (
        RULES,
        artifacts_outside,
        elements_from_tags,
        fill_untagged,
    )
    from pdf_accessibility_review.languages import propose_languages, settle_declared

    try:
        found = elements_from_tags(original)
    except Exception:  # an odd structure tree must not fail the document
        log.exception("%s: could not read the existing tags as elements", doc_id)
        return
    elements, added = fill_untagged(
        found.elements, reviewed["elements"], found.untagged
    )
    settle_declared(elements, reviewed["lang"])
    propose_languages(elements, reviewed["lang"])
    notes = list(found.notes)
    if added:
        notes.append(
            f"{added} passage{'s' if added != 1 else ''} the tags leave out "
            f"{'were' if added != 1 else 'was'} added from the layout model, marked to decide."
        )
    store.write_json(
        doc_id,
        "proposal_tags.json",
        {
            "elements": elements,
            "artifacts": artifacts_outside(reviewed["artifacts"], elements),
            "notes": notes,
            "rules": RULES,
        },
    )
    log.info(
        "%s: %d elements from the existing tags (%d added from the layout model)",
        doc_id,
        len(elements),
        added,
    )


def _original_checks(original: Path) -> tuple[dict, dict[str, str] | None]:
    """One veraPDF PDF/UA-1 run on the original: (font report, {failed rule: description}).

    The failed rules say how good existing tags are; None when veraPDF is missing or can't check
    this PDF. The review doesn't depend on it, so the document is not failed."""
    from pdf_accessibility_review.fonts import (
        build_report,
        describe_characters,
        inventory,
    )
    from pdf_accessibility_review.verapdf import VeraPdfNotFound, validate

    try:
        results = validate(original)
        report = build_report(original, results, inventory(original))
        describe_characters(original, report.characters)
    except VeraPdfNotFound as exc:
        return {"available": False, "reason": str(exc)}, None
    except Exception:
        log.exception("the checks of the original failed")
        reason = "veraPDF could not check this PDF. The log says why."
        return {"available": False, "reason": reason}, None
    return {"available": True, **report.to_dict()}, {
        r.rule: r.description for r in results
    }


def interrupted(store: Store) -> list[str]:
    """Documents a previous run left half-processed, oldest first: they are queued again. Not one
    that another process, such as a running `batch`, is working on now."""
    ids = []
    for d in reversed(store.list()):
        if d.status in PROCESSING_DONE:
            continue
        with store.processing(d.id) as free:
            if free:
                ids.append(d.id)
    for doc_id in ids:
        store.update(doc_id, status="queued")
    return ids


def _process_loop(
    data_dir: str, jobs, detect: DetectFn, default_lang: str | None = None
) -> None:
    store = Store(Path(data_dir))
    while True:
        doc_id = jobs.get()
        if doc_id is None:
            return
        process(store, doc_id, detect, default_lang)


def _process_main(
    data_dir: str, jobs, verbose: bool = False, default_lang: str | None = None
) -> None:
    """Entry point of the spawned model process: its own log file, then the job loop."""
    logs.setup(Path(data_dir), "worker", verbose=verbose)
    log.info("model worker started")
    _exit_with_parent()
    _process_loop(data_dir, jobs, docling_detect, default_lang)


def _exit_with_parent() -> None:
    """End this process as soon as the process that spawned it ends."""
    parent = mp.parent_process()
    if parent is None:
        return

    def watch() -> None:
        parent.join()  # waits on the parent's handle (Windows) or pipe (POSIX): no polling
        log.info("model worker stopped: the server process ended")
        logs.flush()
        os._exit(
            0
        )  # even mid-detection: the document is queued again at the next start

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


# How often a worker that ends before it takes a document is replaced: it will never work then.
_STARTS = 3

_DIED = (
    "The program that reads the layout stopped while it worked on this document, most likely because "
    "the computer ran out of memory. Close other programs, delete the document here and add it again."
)
_NEVER_STARTED = (
    "The program that reads the layout could not be started. The log says why. Delete the document "
    "here and add it again to try once more."
)


class Worker:
    """Runs `process` for queued documents, one at a time, in a separate process (default) or,
    with `detect` given, in a thread of this process (tests)."""

    def __init__(
        self,
        store: Store,
        detect: DetectFn | None = None,
        verbose: bool = False,
        default_lang: str | None = None,
    ):
        self.store = store
        self._detect = detect
        self._verbose = verbose
        self._default_lang = default_lang
        self._jobs = None
        self._runner = None
        self._main = _process_main  # the tests have their own
        self._lock = threading.RLock()  # around _jobs, _runner and _given
        self._given: set[str] = (
            set()
        )  # documents submitted and, as far as we know, not done
        self._false_starts = 0
        self._stopping = False

    @property
    def default_lang(self) -> str | None:
        return self._default_lang

    def start(self) -> None:
        self._stopping = False
        if self._detect is None:
            self._spawn()
        else:
            self._jobs = queue.Queue()
            self._runner = threading.Thread(
                target=_process_loop,
                args=(
                    str(self.store.data_dir),
                    self._jobs,
                    self._detect,
                    self._default_lang,
                ),
                name="pdf-review-worker",
                daemon=True,
            )
            self._runner.start()
        for doc_id in interrupted(self.store):
            log.info("%s: interrupted last time, queued again", doc_id)
            self.submit(doc_id)

    def _spawn(self) -> None:
        """Start a model process with a queue of its own: a process that dies while it reads from a
        queue can leave it locked for good."""
        ctx = mp.get_context("spawn")
        self._jobs = ctx.Queue()
        self._runner = ctx.Process(
            target=self._main,
            args=(
                str(self.store.data_dir),
                self._jobs,
                self._verbose,
                self._default_lang,
            ),
            name="pdf-review-model-worker",
            daemon=True,
        )
        self._runner.start()
        threading.Thread(
            target=self._watch,
            args=(self._runner,),
            name="pdf-review-worker-watch",
            daemon=True,
        ).start()

    def _watch(self, runner) -> None:
        mp.connection.wait([runner.sentinel])  # no polling
        with self._lock:
            if self._stopping or runner is not self._runner:
                return
            runner.join()
            log.error("the model worker ended (exit code %s)", runner.exitcode)
            self._runner = None
            try:
                self._recover()
            except Exception:  # submit() starts a worker when there is none
                log.exception("could not replace the model worker")

    def _recover(self) -> None:
        """After the worker died: its document failed, the waiting ones go to a new worker."""
        mine = [d for d in reversed(self.store.list()) if d.id in self._given]
        waiting = [d.id for d in mine if d.status == "queued"]
        died = [d.id for d in mine if d.status not in PROCESSING_DONE | {"queued"}]
        self._given = set(waiting)
        for doc_id in died:
            log.error(
                "%s: failed: the model worker ended while it worked on it", doc_id
            )
            self.store.update(doc_id, status="failed", error=_DIED)
        self._false_starts = 0 if died else self._false_starts + 1
        if waiting and self._false_starts >= _STARTS:
            log.error("the model worker ended %d times at its start", _STARTS)
            for doc_id in waiting:
                self.store.update(doc_id, status="failed", error=_NEVER_STARTED)
            self._given.clear()
            self._false_starts = 0
        elif waiting:
            self._spawn()
            for doc_id in waiting:
                self._jobs.put(doc_id)

    def submit(self, doc_id: str) -> None:
        with self._lock:
            if self._detect is None:
                self._given.add(doc_id)
                if self._runner is None:  # it ended with nothing to do
                    self._spawn()
            self._jobs.put(doc_id)

    def stop(self, timeout: float = 10) -> None:
        with self._lock:
            self._stopping = True
            runner, self._runner = self._runner, None
        if runner is None:
            return
        self._jobs.put(None)
        runner.join(timeout)
        if isinstance(runner, mp.process.BaseProcess) and runner.is_alive():
            runner.terminate()  # mid-detection: the document is re-queued at next start
