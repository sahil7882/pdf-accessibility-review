# PDF Accessibility Review: free, open-source PDF accessibility remediation

[![CI](https://github.com/sahil7882/pdf-accessibility-review/actions/workflows/ci.yml/badge.svg)](https://github.com/sahil7882/pdf-accessibility-review/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/pdf-accessibility-review)](https://pypi.org/project/pdf-accessibility-review/)
[![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue)](LICENSE)

Make untagged PDFs work with screen readers, without Adobe Acrobat. The tool proposes the headings,
reading order, lists and tables, and you check them in your browser. It then saves a tagged copy that
looks exactly like the original, and checks it against PDF/UA-1 with veraPDF.

It runs on your computer. Documents are never uploaded unless you turn on a cloud AI provider
yourself. Use it for PDF/UA-1, WCAG 2.1 AA, Section 508, ADA Title II and European Accessibility Act
work.

![The review workbench: reading order on the left, a course syllabus with numbered boxes in the middle, and on the right the selected heading with its suggested check](docs/screenshots/review-workbench.png)

**[Install](#install)** ·
**[Guide: tag a PDF without Acrobat](docs/guides/tag-a-pdf-without-acrobat.md)** ·
[What it does](#what-it-does) · [Screenshots](#screenshots) ·
[How it works](#how-it-works) · [Documentation](#documentation)

## What it does

- Auto-tag an untagged PDF: headings, paragraphs, lists, tables with header cells, figures and
  reading order, proposed for you to check. In complex tables (two header rows, spanning
  headers) each cell is linked to all of its header cells.
- Review and fix the tags in your browser: reorder, retag, redraw boxes, add alt text, set table
  headers (and say what an empty header cell stands for), join small tables that share one header
  row, nest list items in the item before them, keep an item's second paragraph or table inside
  that item, mark images that say nothing as decorative and headers and footers as decoration.
- Tag a table of contents entry by entry, each at its level, found and split up for you to check.
- Work on scans, too: the text of scanned pages is read on your computer, and you compare it with the
  page line by line and correct it. The page itself stays as it was scanned.
- Work on fillable forms: every field gets a name a screen reader can say, suggested from the form or
  the words next to it and checked by you, and is read next to its question. What the form holds and
  submits stays the same.
- Add many PDFs at once, or a whole folder from the command line, and see where each one stands in one
  overview report.
- Mark passages in another language, such as a French quotation in an English report, so a screen
  reader pronounces them right. Clear ones are found for you to check.
- Tag captions, footnotes, quotations, program code and formulas as what they are. A table's caption
  goes inside the table; a figure's stays beside it, where its alt text can't hide it.
- Read the whole document as text, the way a screen reader reads it, before you export: heading
  levels, the length of each list, the headers of each table cell and the alt text.
- Find elements by their text or type, go to a page by its number, and change, move, check or remove
  several elements at once.
- See the outline your headings make, and set the level of several headings in one step. If the levels
  skip one, the export closes the gap and lists each heading it changed.
- Repair a PDF that is already tagged, or see how much of it its tags cover.
- Turn formulas into LaTeX with a model that runs on your computer, or with the AI provider you
  connected: one at a time, checked against the page, or a whole book's worth at once.
- Ask the AI provider you connected for a figure's alt text, with a longer description for
  charts and diagrams. You check and edit the suggestion against the figure before using it.
- Give characters that have no Unicode meaning (symbols, ligatures, bracket pieces) the text they
  stand for, so screen readers, copy and search get it right.
- Optionally connect an AI provider: Claude, OpenAI, Gemini, or an OpenAI-compatible endpoint,
  such as a model you run yourself with Ollama, LM Studio, llama.cpp or vLLM. Keys are kept in your
  operating system's keychain. It is off until you turn it on, and the app shows when page crops
  can leave your computer.
  For a model you run yourself, see [Running a model on your own computer](docs/local-models.md).
- Check the document's links: find "click here" and bare web addresses, and say where each link leads.
  Links are read by their own words, not by their address.
- Get bookmarks built from the reviewed headings, nested by level, or keep the ones the PDF
  already has.
- Get an accessibility report for each export: what was done, what the machine checks found, what a
  person checked (contrast, use of color, a screen reader and more), and what is still open.
- Export a tagged PDF and see the veraPDF PDF/UA-1 machine checks, with proof that the page
  itself did not change.

## Why

- **Deadlines:** US public entities must meet the DOJ ADA Title II rule (WCAG 2.1 AA, which
  covers PDFs): April 2027 for larger entities, April 2028 for smaller ones. The European
  Accessibility Act has applied since June 2025.
- **Cost:** commercial remediation runs at dollars per page, and fixing tags by hand in Acrobat
  takes minutes per page.
- **The gap:** veraPDF validates but doesn't fix. Fully automatic taggers guess, and some corrupt
  the text layer. Free taggers and tag editors exist. This project puts the two together: it
  proposes the tags, a person **reviews** them, and it checks that the page did not change.

Who it's for: higher-ed accessibility offices, municipal and state IT, consultants, and
EU businesses that have to publish accessible PDFs.

## System requirements

- Windows, Linux, or a Mac with Apple silicon and macOS 15 or later; tested on Windows 11.
- Scanned pages take longer: roughly 5 to 10 seconds each. The text recognition reads about 50
  languages, most of them in the Latin alphabet, plus Chinese and Japanese. It can't read
  handwriting, pages lying on their side, or alphabets such as Arabic and Cyrillic.
- No GPU needed: detection always runs on the CPU, so every computer gets the same result. We suggest at least 8 GB of RAM, and 16 GB for long documents.
- A few GB of disk for the Python environment (PyTorch, Docling) and Docling's models, which
  download once on first use. After that it works offline: models load from the local cache
  without contacting Hugging Face, which goes online only to download a model that is missing
  (after an upgrade, for example). Set `HF_HUB_OFFLINE=1` to never go online. Your documents
  are never sent.
- Detection takes roughly 1 second per page on a recent laptop CPU.
- Optional formula recognition would need more; see
  [docs/formula-recognition.md](docs/formula-recognition.md).

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and nothing else: it brings its
own Python, and `setup` downloads veraPDF and, if your computer has none, Java.

```bash
uv tool install --python 3.12 --torch-backend cpu pdf-accessibility-review
pdf-accessibility-review setup    # once
pdf-accessibility-review serve    # opens the review in your browser
```

The first PDF takes longer, because the layout models are downloaded once. If something doesn't work,
`pdf-accessibility-review doctor` says what is missing.

To update, run the install command again with `--upgrade` after `install`, then `setup`. (Plain
`uv tool upgrade` forgets the CPU option, and on Linux could download several GB for graphics cards.)

## Command line and scripting

```bash
pdf-accessibility-review fonts   IN.pdf                        # font problems tagging can't fix
pdf-accessibility-review tags    IN.pdf                        # tags the PDF already has, and how much text they cover
pdf-accessibility-review detect  IN.pdf -o blocks.json         # layout proposals
pdf-accessibility-review propose blocks.json IN.pdf -o reviewed.json
#   ... review / edit reviewed.json (or use the review UI: `serve`) ...
pdf-accessibility-review export  reviewed.json -o OUT.pdf --check
pdf-accessibility-review inspect OUT.pdf --original IN.pdf     # tree with text + fidelity
pdf-accessibility-review validate OUT.pdf --flavour ua1

pdf-accessibility-review batch   FOLDER --report overview.html # add every PDF in a folder, ready to review
pdf-accessibility-review serve       # local review server on 127.0.0.1 (prints a private link)
```

`serve` opens the review UI in your browser: upload a PDF, check and fix the proposed structure
(reading order, tags, heading levels, alt text, headers and footers), then export and see the
veraPDF result. Documents stay in your per-user data folder, on your computer, unless you turn on a cloud AI
provider.
If the PDF is already tagged, the review shows how much of its text those tags cover, which
programs made it and which PDF/UA rules it fails, and you choose to tag it again, repair its
own tags (the review starts from them), or keep them as they are.
For math, the inspector can suggest LaTeX for a formula with a model that runs on this computer;
you compare it with the page before accepting it (see
[docs/formula-recognition.md](docs/formula-recognition.md)).

To script it instead, use the same HTTP API the UI uses: upload, read and change the proposed
structure, export and read the checks. See [`docs/api.md`](docs/api.md) for authentication,
every endpoint and a full example.

Ports, data folders, languages and logs: see [`docs/configuration.md`](docs/configuration.md).

## Screenshots

All screenshots use the synthetic sample documents from the test fixtures.

| | |
|---|---|
| ![Documents page: a place to drop PDFs, and a card for each document with its first page, its status and how much of it is checked](docs/screenshots/documents.png) | ![The text of a scan, line by line: the picture of each line, its text to edit, and a button to mark it as right. One line lacks a space, and a second reading of it is offered](docs/screenshots/scanned-text.png) |
| **Documents:** add many at once, see how far each one is. | **Scans:** compare what was read with the page, and correct it. |
| ![A registration form with its fields outlined, the Email field marked, and the Form fields card on the right with a name for each field, two of them checked](docs/screenshots/form-fields.png) | ![The form as text: "First name, edit, required", and for the radio buttons "Meal: Vegetarian, radio button, required"](docs/screenshots/form-read-as-text.png) |
| **Form fields:** check the name of each field, or type a better one. | **Forms read as text:** each field next to its question. |
| ![The document as text: "heading level 2 Grading", then the table row by row, with the column header read before each value](docs/screenshots/read-as-text.png) | ![The heading "Course Overview" selected, with the note "Another H1" and buttons to choose its level or another tag](docs/screenshots/guide-heading-levels.png) |
| **Read as text:** what a screen reader will say. | **Headings:** set the level, or choose another tag. |
| ![Table selected: header rows and columns, a preview of how a screen reader pairs headers with cells, and buttons to merge or split rows and columns](docs/screenshots/table-headers-and-grid.png) | ![List selected: its three items with buttons to indent them, join them or turn the list into paragraphs](docs/screenshots/list-items.png) |
| **Tables:** set header rows and columns, fix the grid. | **Lists:** join and indent items, or turn them into paragraphs. |
| ![The chart selected, with its alternative text typed in](docs/screenshots/guide-alt-text.png) | ![Export result: machine checks passed (veraPDF, PDF/UA-1), 28 of 28 elements checked, and what machine checks cannot judge](docs/screenshots/guide-export.png) |
| **Pictures:** describe them, or mark them as decorative. | **Export:** veraPDF result and what the reviewer checked. |

## How it works

```
original.pdf
  │ detect    text of scanned pages read first (only pages without any); then the Docling
  │           layout model on the CPU: headings, paragraphs, lists, tables, figures, reading
  │           order, headers/footers
  ▼
blocks.json
  │ propose   repaired tables, multi-page tables and lists, furniture, review flags
  ▼
reviewed.json   ← the contract: a person confirms or corrects it in the review UI
  │ export    Java writer (Accessure tagAsIs) tags the untouched original; finalize adds
  │           language, title, PDF/UA identification, merges multi-page tables and lists
  ▼
final.pdf  ──► veraPDF PDF/UA-1 + pixel-and-text comparison with the original
```

Principles:

- **The page never changes.** Every page must render pixel-identical and keep exactly the same
  characters. Only a scanned page, which has none, gets text: invisible, over its picture. The
  quality gate checks this on every change.
- **Machine-validated is not the same as accessible.** veraPDF checks about 87 machine-checkable
  conditions. Reading order, alt text quality, heading meaning and table headers need a person.
  The tool reports "machine-validated (PDF/UA-1)" and asks the reviewer to attest the rest.
- **Nothing is dropped silently.** Whatever the pipeline can't tag (fonts it can't fix, text it
  can't place) is reported.

## Documentation

- [How to tag a PDF without Acrobat](docs/guides/tag-a-pdf-without-acrobat.md): a step-by-step guide, from
  installing to a checked, tagged PDF
- [Configuration, data folders and logs](docs/configuration.md)
- [HTTP API](docs/api.md): authentication, every endpoint and a full example
- [Architecture](docs/architecture.md): the reviewed-document format, pipeline, server and review UI
- [Running a model on your own computer](docs/local-models.md)
- [Formula recognition](docs/formula-recognition.md): which models work, with measurements
- [Releasing](docs/releasing.md): how a version is built, tested and published

## Development

To run it from the source you need uv, a JDK (21 or later) to compile the tag writer, and Node 22 for
the review UI.

**1. Get the code and the Python packages**

```bash
git clone https://github.com/sahil7882/pdf-accessibility-review.git
cd pdf-accessibility-review/backend
uv sync                                   # Docling downloads its models on first use
uv run python -m pdf_accessibility_review setup   # tagging engine and veraPDF -> tools/ (checksums verified)
cd ..
```

**2. Compile the tag writer**

```bash
javac --release 21 -encoding UTF-8 -cp tools/accessure/accessure-0.1.14-shaded.jar -d writer/build writer/src/main/java/pdfua/writer/*.java
```

**3. Build the review UI**

```bash
cd frontend
corepack pnpm install --frozen-lockfile   # Corepack comes with Node 22
corepack pnpm build                       # -> frontend/dist, which `serve` picks up
cd ..
```

**4. Start it**

```bash
cd backend
uv run python -m pdf_accessibility_review doctor  # says what is missing, if anything
uv run python -m pdf_accessibility_review serve   # opens the review UI in your browser
```

In a copy of the source, `uv run python -m pdf_accessibility_review` in `backend/` takes the place of
`pdf-accessibility-review`. Checks and builds:

```bash
cd backend
uv run python ../scripts/quality_gate.py                   # lint, tests, Java build + self-test, full pipeline on samples
uv run python ../scripts/quality_gate.py --skip-pipeline   # fast loop
uv run python ../scripts/build_package.py                  # one installable wheel -> dist/
```

- Every change must keep the gate green: no new veraPDF failures on the sample PDFs, no pixel or
  character changes, no writer warnings, nothing dropped silently.
- Frontend: `cd frontend && pnpm typecheck && pnpm test && pnpm e2e` (see
  [`frontend/README.md`](frontend/README.md)).
- The sample PDFs in `spikes/samples/` are generated by `spikes/make_samples.py`;
  `spikes/make_reviewed.py` simulates reviewer edits so the gate proves edits reach the tagged PDF.

How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md). Security and privacy problems:
[SECURITY.md](SECURITY.md), please not in a public issue.

## Licence

[Apache-2.0](LICENSE).

Dependencies are permissively licensed only; no AGPL or GPL code is linked. The third-party
tools are downloaded separately and are not part of this repository:

- [Accessure](https://github.com/opendataloader-project/opendataloader-pdf-accessure) (Apache-2.0),
  the tagging engine the Java writer uses.
- [veraPDF](https://verapdf.org/) (GPLv3+ or MPL-2.0, used under MPL-2.0), run as a separate process.
- [Eclipse Temurin](https://adoptium.net/) (GPLv2 with the Classpath Exception), a Java runtime that
  `setup` downloads only when the computer has no Java 21 or later; run as a separate process.
- [Docling](https://github.com/docling-project/docling) (MIT) and its layout models.
- [RapidOCR](https://github.com/RapidAI/RapidOCR) with PaddleOCR's PP-OCRv6 models (Apache-2.0),
  which read scanned pages.
- [TexTeller](https://github.com/OleehyO/TexTeller) (Apache-2.0, code and weights), the formula
  model behind "Suggest LaTeX"; its weights download on first use. Rendered with
  [KaTeX](https://katex.org/) (MIT).
