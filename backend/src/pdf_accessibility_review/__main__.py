"""Command-line entry point.

python -m pdf_accessibility_review detect INPUT.pdf [-o blocks.json]
python -m pdf_accessibility_review fonts INPUT.pdf [--json]
python -m pdf_accessibility_review tags INPUT.pdf [--json]
python -m pdf_accessibility_review propose BLOCKS.json INPUT.pdf -o reviewed.json [--lang de-DE]
python -m pdf_accessibility_review export REVIEWED.json -o OUT.pdf [--check] [--workdir DIR]
python -m pdf_accessibility_review validate FILE.pdf [--flavour ua1 ...]
python -m pdf_accessibility_review inspect TAGGED.pdf [--original ORIGINAL.pdf]
python -m pdf_accessibility_review batch FOLDER_OR_PDF ... [--recursive] [--report OVERVIEW.html]
python -m pdf_accessibility_review serve [--port N] [--data-dir DIR] [--no-browser] [--verbose] [--lang de-DE]

Exit codes: 0 done; 1 done but a check failed (export --check, validate, inspect --original),
or the export was refused (a merge it could not do safely, a writer failure), or a file of a
batch could not be processed; 2 bad usage.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdf-accessibility-review")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "setup",
        help="download what the app needs: tagging engine, veraPDF, and Java if missing",
    )
    p.add_argument(
        "--tools-dir", type=Path, help="where to put it (default: where the app looks)"
    )

    sub.add_parser("doctor", help="check that everything the app needs is there")

    p = sub.add_parser("detect", help="propose layout blocks for a PDF (Docling)")
    p.add_argument("pdf", type=Path)
    p.add_argument(
        "-o", "--output", type=Path, help="write JSON here (default: stdout)"
    )
    p.add_argument(
        "--no-heading-levels", action="store_true", help="skip heading-level inference"
    )

    p = sub.add_parser(
        "fonts", help="report font problems that tagging cannot fix (runs veraPDF)"
    )
    p.add_argument("pdf", type=Path)
    p.add_argument("--json", action="store_true", help="print JSON")

    p = sub.add_parser(
        "tags",
        help="how much of an already-tagged PDF is tagged, what, and by which program",
    )
    p.add_argument("pdf", type=Path)
    p.add_argument("--json", action="store_true", help="print JSON")

    p = sub.add_parser(
        "propose", help="turn detected blocks into a reviewed document to review"
    )
    p.add_argument("blocks", type=Path, help="output of `detect`")
    p.add_argument("pdf", type=Path, help="the original PDF the blocks came from")
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument(
        "--lang",
        type=_lang_tag,
        help="document language, e.g. de-DE (default: the PDF's own, else en-US)",
    )

    p = sub.add_parser(
        "export", help="reviewed document -> tagged, finalized PDF (writer + finalize)"
    )
    p.add_argument("reviewed", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument(
        "--check",
        action="store_true",
        help="validate with veraPDF PDF/UA-1 and compare pixels and text with the original",
    )
    p.add_argument(
        "--workdir", type=Path, help="keep the writer's intermediate files here"
    )

    p = sub.add_parser("validate", help="veraPDF failed rules, compact")
    p.add_argument("pdf", type=Path)
    p.add_argument("--flavour", nargs="+", default=["ua1"], help="e.g. ua1 wt1a")

    p = sub.add_parser(
        "inspect", help="structure tree with the text under each element"
    )
    p.add_argument("pdf", type=Path)
    p.add_argument(
        "--original", type=Path, help="also check pixels and text against the original"
    )
    p = sub.add_parser(
        "batch",
        help="add many PDFs to the review app and detect their structure, ready to review",
    )
    p.add_argument("paths", type=Path, nargs="+", help="folders and PDF files")
    p.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="also the folders inside a folder",
    )
    p.add_argument(
        "--report", type=Path, help="write where each document stands to this HTML file"
    )
    p.add_argument("--data-dir", type=Path, help="where documents are kept")
    p.add_argument(
        "--lang",
        type=_lang_tag,
        help="language for documents that don't declare one (default: PDF_REVIEW_LANG, else en-US)",
    )
    p = sub.add_parser(
        "serve",
        help="start the local review server (127.0.0.1 only) and open the browser",
    )
    p.add_argument("--port", type=int, default=0, help="default: a random free port")
    p.add_argument("--data-dir", type=Path, help="where documents are kept")
    p.add_argument("--no-browser", action="store_true", help="only print the link")
    p.add_argument(
        "--verbose",
        action="store_true",
        help="also print the log here (it is always written to <data dir>/logs)",
    )
    p.add_argument(
        "--lang",
        type=_lang_tag,
        help="language for documents that don't declare one, e.g. de-DE "
        "(default: PDF_REVIEW_LANG, else en-US); the reviewer is asked to check it",
    )
    return parser


def _lang_tag(value: str) -> str:
    from pdf_accessibility_review.languages import valid_lang

    if not valid_lang(value):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a language tag such as en-US, de-DE or fr"
        )
    return value


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return {
        "detect": _detect,
        "fonts": _fonts,
        "tags": _tags,
        "propose": _propose,
        "export": _export,
        "validate": _validate,
        "inspect": _inspect,
        "batch": _batch,
        "serve": _serve,
        "setup": _setup,
        "doctor": _doctor,
    }[args.command](args)


def _setup(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.tools import DownloadFailed, setup

    try:
        setup(args.tools_dir)
    except DownloadFailed as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _doctor(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.tools import doctor

    checks = doctor()
    for part, works, detail in checks:
        print(f"{'ok     ' if works else 'PROBLEM'}  {part}: {detail}")
    if all(works for _, works, _ in checks):
        print("Everything the app needs is there.")
        return 0
    return 1


def _detect(args: argparse.Namespace) -> int:
    import tempfile

    from pdf_accessibility_review.detect import detect
    from pdf_accessibility_review.recognise import pages_without_text, recognise
    from pdf_accessibility_review.text_layer import add_text_layer

    lines = recognise(args.pdf, pages_without_text(args.pdf))
    with tempfile.TemporaryDirectory(prefix="pdf-review-detect-") as tmp:
        source = args.pdf
        if lines:
            source = Path(tmp) / "with-text.pdf"
            add_text_layer(args.pdf, source, lines)
        result = detect(source, heading_levels=not args.no_heading_levels)
    found = result.to_dict() | {"source": str(args.pdf)}
    if lines:
        found["recognised"] = lines
        print(
            f"{len(lines)} lines of text recognised on scanned pages: check them",
            file=sys.stderr,
        )
    payload = json.dumps(found, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
        n_pages = len(result.pages)
        print(
            f"{len(result.blocks)} blocks on {n_pages} pages in {result.seconds:.1f}s "
            f"({result.seconds / max(n_pages, 1):.1f}s/page) -> {args.output}",
            file=sys.stderr,
        )
    else:
        print(payload)
    return 0


def _tags(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.existing_tags import existing_tags

    report = existing_tags(args.pdf)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(report.to_text())
    return 0


def _fonts(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.fonts import font_report

    report = font_report(args.pdf)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(report.to_text())
    return 0


def _propose(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.proposals import choose_language, propose

    found = json.loads(args.blocks.read_text(encoding="utf-8"))
    if args.lang:
        lang, lang_from = args.lang, "set"
    else:
        lang, lang_from = choose_language(args.pdf)
    reviewed = propose(
        found["blocks"],
        str(args.pdf.resolve()),
        lang=lang,
        lang_from=lang_from,
        recognised=found.get("recognised"),
    )
    args.output.write_text(
        json.dumps(reviewed, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    flagged = sum(
        bool(x.get("review")) for x in reviewed["elements"] + reviewed["artifacts"]
    )
    print(
        f"{len(reviewed['elements'])} elements, {len(reviewed['artifacts'])} artifacts, "
        f"{flagged} flagged for review -> {args.output}",
        file=sys.stderr,
    )
    # Nothing is dropped silently: a block the proposals could not map is content nobody would review.
    for b in reviewed["dropped"]:
        print(
            f"  DROPPED block type {b['type']!r} on page {b['page']}: {b['text'][:60]}",
            file=sys.stderr,
        )
    return 0


def _export(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.export import export
    from pdf_accessibility_review.finalize import MergeError
    from pdf_accessibility_review.writer import WriterFailed

    try:
        result = export(
            args.reviewed, args.output, check=args.check, workdir=args.workdir
        )
    except WriterFailed as e:
        for line in e.report.lines:
            print("[writer]", line)
        print(f"export refused: {e}", file=sys.stderr)
        return 1
    except MergeError as e:
        for p in e.problems:
            print(f"[merge] PROBLEM {p}", file=sys.stderr)
        print(
            "export refused: a multi-page table or list could not be merged safely",
            file=sys.stderr,
        )
        return 1
    for line in result.summary():
        print(line)
    print(f"wrote {result.output}")
    if args.check and (result.ua1_failed or result.fidelity_problems):
        return 1
    return 0


def _validate(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.verapdf import validate
    from pdf_accessibility_review.wording import count

    failed_any = False
    for flavour in args.flavour:
        rules = validate(args.pdf, flavour, max_displayed=1)
        failed_any |= bool(rules)
        print(
            f"[{flavour}] "
            + (
                "machine checks passed"
                if not rules
                else f"{count(len(rules), 'rule')} failed"
            )
        )
        for r in rules:
            print(f"  - {r.rule} x{r.failed_checks}: {r.description[:150]}")
    return 1 if failed_any else 0


def _inspect(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.checks import (
        fidelity,
        structure_tree,
        tagged_text_ratio,
    )

    tree = structure_tree(args.pdf)
    print("\n".join(tree) if tree else "(no structure tree)")
    print(f"\ntagged text ratio: {tagged_text_ratio(args.pdf):.1%}")
    from pdf_accessibility_review.finalize import read_attestation

    review = read_attestation(args.pdf)
    print(
        f"review attestation: {review['Statement']}"
        if review
        else "review attestation: none"
    )
    if not args.original:
        return 0
    fid = fidelity(args.original, args.pdf)
    for p in fid.problems:
        print("fidelity PROBLEM:", p)
    for n in fid.notes:
        print("fidelity note:", n)
    if not fid.problems:
        print("fidelity: pixels and characters identical")
    return 1 if fid.problems else 0


def _default_lang(args: argparse.Namespace) -> tuple[str | None, bool]:
    """--lang, else PDF_REVIEW_LANG; and whether it can be used (said here if not)."""
    from pdf_accessibility_review.languages import valid_lang

    lang = args.lang or os.environ.get("PDF_REVIEW_LANG")
    if lang and not valid_lang(lang):
        print(
            f"error: PDF_REVIEW_LANG={lang!r} is not a language tag such as en-US, de-DE or fr",
            file=sys.stderr,
        )
        return None, False
    return lang, True


def _batch(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.server.batch import main as batch

    lang, usable = _default_lang(args)
    if not usable:
        return 2
    return batch(
        args.paths,
        recursive=args.recursive,
        data_dir=args.data_dir,
        lang=lang,
        report=args.report,
    )


def _serve(args: argparse.Namespace) -> int:
    from pdf_accessibility_review.server.run import serve

    lang, usable = _default_lang(args)
    if not usable:
        return 2
    serve(
        port=args.port,
        data_dir=args.data_dir,
        open_browser=not args.no_browser,
        verbose=args.verbose,
        lang=lang,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
