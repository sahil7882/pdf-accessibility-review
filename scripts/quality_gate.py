"""Project quality gate: run before every commit that touches the pipeline.

Checks, in order (stops at the first failing stage unless --keep-going):
  1. lint      ruff check + ruff format --check on the Python sources and tests
  2. java      the tag writer compiles against the pinned Accessure jar; its self-test passes
  3. tests     pytest in backend/, with the writer just compiled (skipped with a warning while
               there are none)
  4. pipeline  for every sample in GATE_SAMPLES:
                 detect (CLI) -> reviewed JSON (proposals + the sample's simulated reviewer
                 edits, spikes/make_reviewed.py) -> export (pdf_accessibility_review.export: writer +
                 finalize); then: no dropped blocks, no writer warnings (but the heading levels in GATE_HEADING_LEVELS), no text left as Artifact, veraPDF PDF/UA-1 failures must be within the sample's allow-list,
                 every page must render pixel-identical, the characters must be identical,
                 and the font report on the original must predict the font rules that fail

Usage (from backend/):  uv run python ../scripts/quality_gate.py [--keep-going] [--skip-pipeline]
Exit code 0 = all gates passed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
SPIKES = ROOT / "spikes"
OUT = SPIKES / "out" / "gate"
ACCESSURE = ROOT / "tools" / "accessure" / "accessure-0.1.14-shaded.jar"
CP_SEP = ";" if sys.platform == "win32" else ":"

# sample file -> (edit set in spikes/make_reviewed.py, PDF/UA-1 rules allowed to fail + reason).
# Edit sets simulate reviewer corrections, so the gate also proves edits reach the tagged PDF.
GATE_SAMPLES: dict[str, tuple[str, dict[str, str]]] = {
    "syllabus_embedded_untagged.pdf": ("syllabus", {}),
    "syllabus_untagged.pdf": (
        "none",
        {"7.21.4.1-1": "base-14 Helvetica not embedded; tagging cannot fix fonts"},
    ),
    "budget_embedded_untagged.pdf": ("budget", {}),
    # Unreviewed proposals must join the list (pages 1-2) and the table (pages 2-3, header row
    # repeated on page 3) into one element each. The edit set only promotes the footer notice
    # that the proposals flag as content (GATE_TAGGED_TEXT checks it is read once).
    "schedule_embedded_untagged.pdf": ("schedule", {}),
    # Pictures of the first sample's pages: the text has to be recognised first. No edits, as for
    # any scan nobody has looked at yet.
    "syllabus_scanned.pdf": ("none", {}),
    # A fillable form whose fields have no names. No edits: the suggested names are checked below.
    "registration_form.pdf": (
        "none",
        {
            "7.21.4.1-1": "the fields draw their values in Helvetica, which is not embedded"
        },
    ),
}

# sample file -> the name of every field where it is read, in order (checked exactly).
GATE_FIELDS: dict[str, list[str]] = {
    "registration_form.pdf": [
        "First name *",
        "Last name *",
        "Email",
        "Comments",
        "Vegetarian: Meal",
        "Vegan: Meal",
        "No preference: Meal",
        "I agree that my photo may be taken",
        "Country",
        "Monday, Morning",
        "Monday, Afternoon",
        "Tuesday, Morning",
        "Tuesday, Afternoon",
        "Signature",
        "Clear form",
    ],
}

# sample file -> structure-element counts the tagged result must have (checked exactly).
GATE_STRUCTURE: dict[str, dict[str, int]] = {
    "schedule_embedded_untagged.pdf": {"L": 1, "LI": 10, "Table": 1, "TR": 17, "TH": 3},
    "syllabus_scanned.pdf": {
        "L": 1,
        "LI": 3,
        "Table": 1,
        "TR": 5,
        "TH": 3,
        "Figure": 1,
    },
}

# sample file -> heading levels the writer must change, and how often (checked exactly). The
# proposals for this sample go from H1 to H3, and its edit set is "none": no reviewer fixes them.
GATE_HEADING_LEVELS: dict[str, dict[str, int]] = {
    "syllabus_untagged.pdf": {"set to level 3, written as level 2": 8},
    "syllabus_scanned.pdf": {
        "set to level 4, written as level 3": 6,
        "set to level 5, written as level 4": 1,
    },
}

# sample file -> (text, page) that must be tagged content on exactly that page and nowhere else:
# promoted furniture is read once, its repeats on other pages stay Artifacts.
GATE_TAGGED_TEXT: dict[str, list[tuple[str, int]]] = {
    "schedule_embedded_untagged.pdf": [
        (
            "Students who need disability accommodations should contact Accessibility Services",
            1,
        ),
    ],
}

# sample file -> text chunks left as Artifact (checked exactly). In a scan the writer can't tell
# running headers and page numbers from other text that no element claims.
GATE_LEFT_TEXT: dict[str, int] = {"syllabus_scanned.pdf": 11}

failures: list[str] = []


def run(cmd: list[str], cwd: Path, label: str) -> subprocess.CompletedProcess:
    p = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if p.returncode != 0:
        tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-15:])
        failures.append(f"{label}: exit {p.returncode}\n{tail}")
    return p


def stage(name: str) -> None:
    print(f"\n== {name}")


def gate_lint() -> None:
    stage("lint")
    # corpus/ is local-only (not in the public repository): lint it when it is there.
    paths = [
        p
        for p in ("src", "tests", "../spikes", "../scripts", "../corpus")
        if (BACKEND / p).exists()
    ]
    run(["uv", "run", "ruff", "check", *paths], BACKEND, "ruff check")
    run(["uv", "run", "ruff", "format", "--check", *paths], BACKEND, "ruff format")


def gate_tests() -> None:
    stage("tests")
    if not (BACKEND / "tests").exists():
        print("  WARNING: backend/tests/ does not exist yet - no unit tests ran")
        return
    run(["uv", "run", "pytest", "-q"], BACKEND, "pytest")


def gate_java() -> None:
    stage("java")
    if not ACCESSURE.exists():
        failures.append(
            f"java: {ACCESSURE} missing (run: uv run python -m pdf_accessibility_review setup)"
        )
        return
    src = sorted(
        str(p) for p in (ROOT / "writer" / "src" / "main" / "java").rglob("*.java")
    )
    n = len(failures)
    run(
        [
            "javac",
            "--release",
            "21",  # as in build_package.py: what `setup` downloads must run it
            "-encoding",
            "UTF-8",
            "-cp",
            str(ACCESSURE),
            "-d",
            str(ROOT / "writer" / "build"),
            *src,
        ],
        ROOT,
        "javac",
    )
    # Writer unit checks (plain Java, no build tool yet), compiled apart from the writer classes.
    tests = sorted(
        str(p) for p in (ROOT / "writer" / "src" / "test" / "java").rglob("*.java")
    )
    build, test_build = ROOT / "writer" / "build", ROOT / "writer" / "build-test"
    if tests and n == len(failures):
        cp = f"{ACCESSURE}{CP_SEP}{build}"
        run(
            ["javac", "--release", "21", "-encoding", "UTF-8", "-cp", cp]
            + ["-d", str(test_build), *tests],
            ROOT,
            "javac (tests)",
        )
        if len(failures) == n:
            p = run(
                [
                    os.environ.get("PDF_REVIEW_JAVA", "java"),
                    "-cp",
                    f"{cp}{CP_SEP}{test_build}",
                    "pdfua.writer.WriterSelfTest",
                ],
                ROOT,
                "writer self-test",
            )
            print("  " + p.stdout.strip().splitlines()[-1] if p.stdout.strip() else "")


def gate_pipeline() -> None:
    # The pipeline itself is the package's; the gate only adds per-sample expectations.
    from pdf_accessibility_review.checks import (
        fidelity,
        structure_counts,
        structure_tree,
        tagged_text_by_page,
    )
    from pdf_accessibility_review.export import export
    from pdf_accessibility_review.finalize import MergeError
    from pdf_accessibility_review.fonts import font_report
    from pdf_accessibility_review.verapdf import failed_rules
    from pdf_accessibility_review.writer import WriterFailed

    stage("pipeline")
    OUT.mkdir(parents=True, exist_ok=True)
    py = ["uv", "run", "python"]
    for name, (edit_set, allowed) in GATE_SAMPLES.items():
        src = SPIKES / "samples" / name
        if not src.exists():
            failures.append(
                f"pipeline: sample {src} missing (run spikes/make_samples.py)"
            )
            continue
        stem = src.stem
        blocks, reviewed = OUT / f"{stem}.blocks.json", OUT / f"{stem}.reviewed.json"
        final = OUT / f"{stem}.final.pdf"
        n = len(failures)
        run(
            [
                *py,
                "-m",
                "pdf_accessibility_review",
                "detect",
                str(src),
                "-o",
                str(blocks),
            ],
            BACKEND,
            f"{name}: detect",
        )
        if len(failures) == n:
            run(
                [
                    *py,
                    "../spikes/make_reviewed.py",
                    str(blocks),
                    str(src),
                    str(reviewed),
                    "--edits",
                    edit_set,
                ],
                BACKEND,
                f"{name}: reviewed",
            )
        if len(failures) == n:
            # Nothing is dropped silently: a block type the proposals can't map is content nobody will review.
            for b in json.loads(reviewed.read_text(encoding="utf-8")).get(
                "dropped", []
            ):
                failures.append(
                    f"{name}: proposal dropped a {b['type']} block on page {b['page']}"
                )
        if len(failures) == n:
            try:
                result = export(reviewed, final, workdir=OUT / stem)
            except WriterFailed as e:
                failures.append(f"{name}: writer: {e}")
            except MergeError as e:
                failures.append(f"{name}: finalize: merge refused: {e}")
            else:
                # The writer reports what it could not do. On gate samples that is a
                # failure: a WARNING means structure was dropped or guessed, and real text left
                # as Artifact means content a screen reader will never announce.
                releveled: Counter[str] = Counter()
                for line in result.writer.warnings:
                    level = re.match(
                        r"WARNING #\d+ H: (set to level \d, written as level \d)", line
                    )
                    if level:
                        releveled[level[1]] += 1
                    else:
                        failures.append(f"{name}: [writer] {line}")
                expected = GATE_HEADING_LEVELS.get(name, {})
                if releveled != expected:
                    failures.append(
                        f"{name}: heading levels changed: {dict(releveled)}, "
                        f"expected {expected}"
                    )
                left = result.writer.text_left_as_artifact or 0
                if left != GATE_LEFT_TEXT.get(name, 0):
                    failures.append(
                        f"{name}: {result.writer.text_left_as_artifact} real text chunk(s) "
                        "left as Artifact"
                    )
        if len(failures) != n:
            continue

        failed = failed_rules(final)
        unexpected = {k: v for k, v in failed.items() if k not in allowed}
        for rule, desc in unexpected.items():
            failures.append(f"{name}: veraPDF ua1 rule {rule} failed: {desc[:100]}")
        # The font report (run on the original, before any work) must predict exactly the font
        # rules the export fails: it is what tells the user up front that tagging can't fix them.
        predicted = font_report(src).expected_rules
        actual_fonts = {r for r in failed if r.startswith("7.21")}
        if predicted != actual_fonts:
            failures.append(
                f"{name}: font report predicted {sorted(predicted)}, "
                f"veraPDF failed {sorted(actual_fonts)}"
            )
        with_text = OUT / stem / "with-recognised-text.pdf"
        fid = fidelity(
            src, final, text_reference=with_text if with_text.exists() else None
        )
        for problem in fid.problems:
            failures.append(f"{name}: fidelity: {problem}")
        for note in fid.notes:
            print(f"  {name}: note: {note}")
        have = structure_counts(final)
        for kind, want in GATE_STRUCTURE.get(name, {}).items():
            if have.get(kind, 0) != want:
                failures.append(
                    f"{name}: structure has {have.get(kind, 0)} {kind}, expected {want}"
                )
        if name in GATE_FIELDS:
            read = [
                f"{m[1]}: {m[2]}" if m[1] else m[2]
                for line in structure_tree(final)
                if (m := re.match(r'\s*Form(?:  \[Alt: "(.*?)"\])?  \| (.*)$', line))
            ]
            if read != GATE_FIELDS[name]:
                failures.append(f"{name}: fields are read as {read}")
        if name in GATE_TAGGED_TEXT:
            tagged_pages = tagged_text_by_page(final)
            for text, page in GATE_TAGGED_TEXT[name]:
                found = [
                    i + 1
                    for i, t in enumerate(tagged_pages)
                    for _ in range(t.count(text))
                ]
                if found != [page]:
                    failures.append(
                        f"{name}: tagged text {text[:40]!r} found on pages {found}, expected [{page}]"
                    )
        status = "ok" if not unexpected else "FAIL"
        allowed_hit = [k for k in failed if k in allowed]
        print(
            f"  {name}: veraPDF {status}"
            + (f" (allowed: {', '.join(allowed_hit)})" if allowed_hit else "")
        )


def main() -> int:
    keep_going = "--keep-going" in sys.argv
    stages = [gate_lint, gate_java, gate_tests]
    if "--skip-pipeline" not in sys.argv:
        stages.append(gate_pipeline)
    for s in stages:
        before = len(failures)
        s()
        if len(failures) > before and not keep_going:
            break
    print()
    if failures:
        print(f"QUALITY GATE FAILED ({len(failures)} problem(s)):")
        for f in failures:
            print("  - " + f.replace("\n", "\n    "))
        return 1
    print("QUALITY GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
