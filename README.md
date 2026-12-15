# PDF/UA Remediator

An open-source, local, human-in-the-loop tool that makes untagged PDFs accessible to screen
readers.

**A layout model proposes the structure → a person reviews it → the tags are written into the
untouched original → veraPDF validates the result.**

> **Status: early development (pre-alpha).** The pipeline runs end to end from the command line.
> The review UI is not built yet. Don't use it on documents you have to publish yet.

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
reviewed.json   ← the contract: a person confirms or corrects it (review UI: planned)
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
or put it on `PATH`, or set `PDFUA_VERAPDF` to its launcher.

## Usage

From `backend/`:

```bash
uv run python -m pdfua_remediator fonts   IN.pdf                        # font problems tagging can't fix
uv run python -m pdfua_remediator detect  IN.pdf -o blocks.json         # layout proposals
uv run python -m pdfua_remediator propose blocks.json IN.pdf -o reviewed.json
#   ... review / edit reviewed.json (or use the review UI: `serve`) ...
uv run python -m pdfua_remediator export  reviewed.json -o OUT.pdf --check
uv run python -m pdfua_remediator inspect OUT.pdf --original IN.pdf     # tree with text + fidelity
uv run python -m pdfua_remediator validate OUT.pdf --flavour ua1

uv run python -m pdfua_remediator serve       # local review server on 127.0.0.1 (prints a private link)
```

`serve` opens the review UI in your browser: upload a PDF, check and fix the proposed structure
(reading order, tags, heading levels, alt text, headers and footers), then export and see the
veraPDF result. Documents stay in your per-user data folder and are never sent anywhere.

The UI is a static build. Build it once (needs Node 22 and pnpm via `corepack enable`):

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm build          # -> frontend/dist, which `serve` picks up
```

The reviewed-document format, the pipeline internals and the design decisions are in
[`docs/architecture.md`](docs/architecture.md).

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
