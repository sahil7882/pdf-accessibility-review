"""Add many PDFs to the review app and process them, without the server.

For a folder of files: detection takes seconds to minutes per document, so it can run ahead, and
the documents wait in the app, ready to review. Nothing is exported: what the layout model proposes
is not reviewed yet.

Each document is added right before it is processed, in this process, one at a time. The app may
be open meanwhile: it lists them, and leaves the one being processed alone (`Store.processing`).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from pdf_accessibility_review.overview import build_overview
from pdf_accessibility_review.server.store import MAX_UPLOAD, Store
from pdf_accessibility_review.server.worker import DetectFn, docling_detect, process
from pdf_accessibility_review.wording import count


def find_pdfs(
    paths: list[Path], recursive: bool = False
) -> tuple[list[Path], list[Path]]:
    """(the PDFs named or in the folders named, each once and in name order; paths that don't
    exist)."""
    found: dict[Path, None] = {}
    missing = []
    for p in paths:
        if p.is_dir():
            inside = p.rglob("*") if recursive else p.iterdir()
            pdfs = [f for f in inside if f.suffix.lower() == ".pdf" and f.is_file()]
            for f in sorted(pdfs, key=lambda f: str(f).lower()):
                found[f.resolve()] = None
        elif p.is_file():
            found[p.resolve()] = None
        else:
            missing.append(p)
    return list(found), missing


def run_batch(
    pdfs: list[Path],
    store: Store,
    *,
    lang: str | None = None,
    report: Path | None = None,
    detect: DetectFn = docling_detect,
    say=print,
) -> int:
    """Add and process `pdfs`, saying how each one went; returns how many failed."""
    ids: list[str] = []
    ready = known = failed = 0
    for n, pdf in enumerate(pdfs, 1):
        label = f"[{n}/{len(pdfs)}] {pdf.name}"
        try:
            size = pdf.stat().st_size
            data = pdf.read_bytes() if size <= MAX_UPLOAD else b""
        except OSError as e:
            failed += 1
            say(f"{label}: FAILED: could not be read ({e.strerror or e})")
            continue
        if size > MAX_UPLOAD or not data.startswith(b"%PDF-"):
            failed += 1
            why = (
                f"larger than {MAX_UPLOAD // (1024 * 1024)} MB"
                if size > MAX_UPLOAD
                else "not a PDF"
            )
            say(f"{label}: FAILED: {why}")
            continue
        if same := store.find_same(data):
            known += 1
            ids.append(same.id)
            state = {"ready": "", "failed": ", where it failed"}
            say(
                f"{label}: already in the app"
                + state.get(same.status, ", not processed yet")
            )
            continue
        began = time.perf_counter()
        say(f"{label}: processing")
        doc = store.create(pdf.name, data)
        ids.append(doc.id)
        process(store, doc.id, detect, lang)
        doc = store.get(doc.id)
        if doc is None or doc.status != "ready":
            failed += 1
            say(f"{label}: FAILED: {doc.error if doc else 'deleted meanwhile'}")
            continue
        ready += 1
        elements = len((store.read_json(doc.id, "reviewed.json") or {})["elements"])
        say(
            f"{label}: ready to review, {count(doc.pages or 0, 'page')}, "
            f"{count(elements, 'element')} ({time.perf_counter() - began:.0f} s)"
        )
    parts = [f"{ready} ready to review"] if ready or not (known or failed) else []
    if known:
        parts.append(f"{known} already in the app")
    if failed:
        parts.append(f"{failed} failed")
    say(", ".join(parts) + ".")
    if report is not None:
        write_overview(store, ids, report)
        say(f"report: {report}")
    return failed


def write_overview(store: Store, ids: list[str], path: Path) -> None:
    from pdf_accessibility_review.finalize import tool_name

    docs = [d for d in (store.get(i) for i in dict.fromkeys(ids)) if d]
    page = build_overview(
        [store.overview_row(d) for d in docs], time.time(), tool_name()
    )
    path.write_text(page, encoding="utf-8")


def main(
    paths: list[Path],
    *,
    recursive: bool,
    data_dir: Path | None,
    lang: str | None,
    report: Path | None,
) -> int:
    from pdf_accessibility_review import locations, logs

    for stream in (sys.stdout, sys.stderr):  # a file name must not end the batch
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    pdfs, missing = find_pdfs(paths, recursive)
    if missing:
        names = ", ".join(str(p) for p in missing)
        print(f"error: no such file or folder: {names}", file=sys.stderr)
        return 2
    if not pdfs:
        hint = "" if recursive else " (--recursive looks in the folders inside too)"
        print(f"error: no PDFs found{hint}", file=sys.stderr)
        return 2
    if report is not None and not report.resolve().parent.is_dir():
        print(f"error: no such folder: {report.resolve().parent}", file=sys.stderr)
        return 2
    store = Store(data_dir or locations.data_dir())
    logs.setup(store.data_dir, "batch")
    try:
        failed = run_batch(
            pdfs, store, lang=lang, report=report, say=lambda s: print(s, flush=True)
        )
    except KeyboardInterrupt:
        print(
            "stopped. The document being processed is finished the next time the app starts.",
            file=sys.stderr,
        )
        return 1
    finally:
        logs.flush()
    print("Review them with: pdf-accessibility-review serve")
    return 1 if failed else 0
