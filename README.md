# PDF Accessibility Review

An open-source, local, human-in-the-loop tool that makes untagged PDFs accessible to screen
readers: free PDF accessibility remediation (PDF tagging) for PDF/UA-1, WCAG 2.1 AA,
Section 508, ADA Title II and European Accessibility Act work. It runs on your computer;
documents are never uploaded unless you turn on a cloud AI provider yourself.

**A layout model proposes the structure → a person reviews it → the tags are written into the
untouched original → veraPDF validates the result.**

What you can do with it:

- Auto-tag an untagged PDF: headings, paragraphs, lists, tables with header cells, figures and
  reading order, proposed for you to check. In complex tables (two header rows, spanning
  headers) each cell is linked to all of its header cells.
- Review and fix the tags in your browser: reorder, retag, redraw boxes, add alt text, set table
  headers (and say what an empty header cell stands for), join small tables that share one header
  row, nest list items in the item before them, keep an item's second paragraph or table inside
  that item, mark images that say nothing as decorative and headers and footers as decoration.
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
- Get bookmarks built from the reviewed headings, nested by level, or keep the ones the PDF
  already has.
- Export a tagged PDF and see the veraPDF PDF/UA-1 machine checks, with proof that the page
  itself did not change.

> **Status: early development (pre-alpha).** The pipeline and the review UI run end to end on
> born-digital PDFs. Don't use it on documents you have to publish yet.

![The review workbench: reading order on the left, the page with numbered boxes in the middle, the element inspector and export checks on the right](docs/screenshots/review-workbench.png)

## Why

- **Deadlines:** US public entities must meet the DOJ ADA Title II rule (WCAG 2.1 AA, which
  covers PDFs): April 2027 for larger entities, April 2028 for smaller ones. The European
  Accessibility Act has applied since June 2025.
- **Cost:** commercial remediation runs at dollars per page, and fixing tags by hand in Acrobat
  takes minutes per page.
- **The gap:** veraPDF validates but doesn't fix. The good remediation tools are closed and
  expensive. Fully automatic taggers guess, and some corrupt the text layer. Free auto-taggers
  already exist; an open, trustworthy **review** step does not.

Who it's for: higher-ed accessibility offices, municipal and state IT, consultants, and
EU businesses that have to publish accessible PDFs.

## How it works

```
original.pdf
  │ detect    Docling layout model (CPU, no OCR on born-digital PDFs): headings, paragraphs,
  │           lists, tables, figures, reading order, headers/footers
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
  characters. The quality gate checks this on every change.
- **Machine-validated is not the same as accessible.** veraPDF checks about 87 machine-checkable
  conditions. Reading order, alt text quality, heading meaning and table headers need a person.
  The tool reports "machine-validated (PDF/UA-1)" and asks the reviewer to attest the rest.
- **Nothing is dropped silently.** Whatever the pipeline can't tag (fonts it can't fix, text it
  can't place) is reported.

## Screenshots

All screenshots use the synthetic sample documents from the test fixtures.

| | |
|---|---|
| ![Document library with upload, status filters and cards for each document](docs/screenshots/documents.png) | ![Table selected: header rows and columns, a preview of how a screen reader pairs headers with cells, and buttons to merge or split rows and columns](docs/screenshots/table-headers-and-grid.png) |
| **Documents:** upload, detection status, export result. | **Tables:** set header rows and columns, fix the grid. |
| ![List selected: its items with buttons to join, split or turn them into paragraphs](docs/screenshots/list-items.png) | ![Export result: machine checks passed (veraPDF, PDF/UA-1) and the reviewer's record](docs/screenshots/export-machine-checks-passed.png) |
| **Lists:** check, join and split items. | **Export:** veraPDF result and what the reviewer checked. |

## System requirements

- Windows, macOS or Linux; tested on Windows 11.
- CPU only; no GPU needed. We suggest at least 8 GB of RAM, and 16 GB for long documents.
- A few GB of disk for the Python environment (PyTorch, Docling) and Docling's models, which
  download once on first use. After that it works offline: models load from the local cache
  without contacting Hugging Face, which goes online only to download a model that is missing
  (after an upgrade, for example). Set `HF_HUB_OFFLINE=1` to never go online. Your documents
  are never sent.
- Detection takes roughly 1 second per page on a recent laptop CPU.
- Optional formula recognition would need more; see
  [docs/formula-recognition.md](docs/formula-recognition.md).

## Setup

Requirements: [uv](https://docs.astral.sh/uv/) (Python 3.14 is installed by uv), a JDK (tested with Java 24; the 21 and 25 LTS releases are not tested yet),
and veraPDF for validation.

```bash
cd backend
uv sync                                   # Python dependencies (Docling downloads its models on first run)
uv run python ../scripts/fetch_tools.py   # pinned Accessure jar -> tools/ (checksum verified)

# compile the tag writer (from the repo root; use ':' instead of ';' on macOS/Linux)
javac -encoding UTF-8 -cp tools/accessure/accessure-0.1.14-shaded.jar -d writer/build writer/src/main/java/pdfua/writer/*.java
```

veraPDF: install [veraPDF](https://verapdf.org/software/) (1.30 or later) into `tools/verapdf/`,
or put it on `PATH`, or set `PDF_REVIEW_VERAPDF` to its launcher.

## Usage

From `backend/`:

```bash
uv run python -m pdf_accessibility_review fonts   IN.pdf                        # font problems tagging can't fix
uv run python -m pdf_accessibility_review tags    IN.pdf                        # tags the PDF already has, and how much text they cover
uv run python -m pdf_accessibility_review detect  IN.pdf -o blocks.json         # layout proposals
uv run python -m pdf_accessibility_review propose blocks.json IN.pdf -o reviewed.json
#   ... review / edit reviewed.json (or use the review UI: `serve`) ...
uv run python -m pdf_accessibility_review export  reviewed.json -o OUT.pdf --check
uv run python -m pdf_accessibility_review inspect OUT.pdf --original IN.pdf     # tree with text + fidelity
uv run python -m pdf_accessibility_review validate OUT.pdf --flavour ua1

uv run python -m pdf_accessibility_review serve       # local review server on 127.0.0.1 (prints a private link)
```

`serve` opens the review UI in your browser: upload a PDF, check and fix the proposed structure
(reading order, tags, heading levels, alt text, headers and footers), then export and see the
veraPDF result. Documents stay in your per-user data folder and are never sent anywhere.
If the PDF is already tagged, the review shows how much of its text those tags cover, which
programs made it and which PDF/UA rules it fails, and you choose to tag it again, repair its
own tags (the review starts from them), or keep them as they are.
For math, the inspector can suggest LaTeX for a formula with a model that runs on this computer;
you compare it with the page before accepting it (see
[docs/formula-recognition.md](docs/formula-recognition.md)).

To script it instead, use the same HTTP API the UI uses: upload, read and change the proposed
structure, export and read the checks. See [`docs/api.md`](docs/api.md) for authentication,
every endpoint and a full example.

### Configuration

The UI sets each document's title and language. Everything else is set when you start `serve`:

| Setting | How | Default |
|---|---|---|
| Port | `--port N` | a random free port on 127.0.0.1 |
| Where documents and logs are kept | `--data-dir DIR` or `PDF_REVIEW_DATA_DIR` | `%LOCALAPPDATA%\pdf-accessibility-review` (Windows), `~/Library/Application Support/pdf-accessibility-review` (macOS), `$XDG_DATA_HOME/pdf-accessibility-review` (Linux) |
| Open the browser | `--no-browser` to only print the link | opens it |
| Show the log in the terminal | `--verbose` | log files only |
| Language of documents that don't state one | `--lang de-DE` or `PDF_REVIEW_LANG` | `en-US` |
| The built UI | `PDF_REVIEW_UI_DIR` | `frontend/dist` |
| veraPDF | `PDF_REVIEW_VERAPDF` (its launcher) | `tools/verapdf/`, then `PATH` |
| Accessure jar, compiled writer | `PDF_REVIEW_ACCESSURE`, `PDF_REVIEW_WRITER_CLASSES` | `tools/accessure/`, `writer/build` |
| Model cache (Docling, TexTeller) | Hugging Face's `HF_HOME`; `HF_HUB_OFFLINE=1` to never go online, not even to download a missing model | `~/.cache/huggingface` |

A document's language comes from the PDF when it states one. Otherwise the default above is
used, and the review asks you to confirm it before export.

Fixed for now: uploads are limited to 200 MB, validation is PDF/UA-1, and scanned pages are
refused rather than OCRed.

**Logs** are written to `logs/` in the data folder: `server.log` (the API) and `worker.log`
(detection), each rotating at 2 MB with 3 old files kept. They record each document's stages
with timings, export results and full tracebacks for failures. Documents appear by id only:
file names, page text, alt text, LaTeX and the access token are never logged. When something
fails, these files are what to look at, and what to attach to a bug report.

The UI is a static build. Build it once (needs Node 22 and pnpm via `corepack enable`):

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm build          # -> frontend/dist, which `serve` picks up
```

The reviewed-document format and how the pipeline, server and review UI work are in
[`docs/architecture.md`](docs/architecture.md); the HTTP API is in [`docs/api.md`](docs/api.md). Which models could recognise formulas (local and
cloud), with measurements, is in [`docs/formula-recognition.md`](docs/formula-recognition.md).

## Development

```bash
cd backend
uv run python ../scripts/quality_gate.py                   # lint, tests, Java build + self-test, full pipeline on samples
uv run python ../scripts/quality_gate.py --skip-pipeline   # fast loop
```

- Every change must keep the gate green: no new veraPDF failures on the sample PDFs, no pixel or
  character changes, no writer warnings, nothing dropped silently.
- Frontend: `cd frontend && pnpm typecheck && pnpm test && pnpm e2e` (see
  [`frontend/README.md`](frontend/README.md)).
- The sample PDFs in `spikes/samples/` are generated by `spikes/make_samples.py`;
  `spikes/make_reviewed.py` simulates reviewer edits so the gate proves edits reach the tagged PDF.

## Licence

[Apache-2.0](LICENSE).

Dependencies are permissively licensed only; no AGPL or GPL code is linked. The third-party
tools are downloaded separately and are not part of this repository:

- [Accessure](https://github.com/opendataloader-project/opendataloader-pdf-accessure) (Apache-2.0),
  the tagging engine the Java writer uses.
- [veraPDF](https://verapdf.org/) (GPLv3+ or MPL-2.0, used under MPL-2.0), run as a separate process.
- [Docling](https://github.com/docling-project/docling) (MIT) and its layout models.
- [TexTeller](https://github.com/OleehyO/TexTeller) (Apache-2.0, code and weights), the formula
  model behind "Suggest LaTeX"; its weights download on first use. Rendered with
  [KaTeX](https://katex.org/) (MIT).
