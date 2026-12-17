# Architecture

How the pipeline is built, the reviewed-document format every component shares, and the design
decisions behind it. Decisions are numbered (D1, D2, ...) because the code refers to them.

## Design decisions

| | Decision | Why |
|---|---|---|
| D1 | Python for detection and orchestration; Java only for the tag writer. | No permissively licensed Python library can write a structure tree and marked-content IDs into an existing PDF. [Accessure](https://github.com/opendataloader-project/opendataloader-pdf-accessure) (Apache-2.0, Java) can, and veraPDF needs a JVM anyway. The writer sits behind the contract (D3), so it can be replaced. |
| D2 | Docling proposes the layout; Accessure only writes. | Docling's layout model is permissively licensed and runs on CPU. OCR stays off for born-digital PDFs, so the real text is never replaced by guesses. |
| D3 | The reviewed-document JSON is the contract. | The review UI, the detector and the writer only talk through it, so each can change on its own. |
| D4 | PDF/UA-1 first. | Section 508 names PDF/UA-1, and PAC, the checker reviewers use most, does not confirm PDF/UA-2 support. PDF/UA-2 comes later as an export option. |
| D5 | Never claim compliance from automation. | veraPDF checks the machine-checkable conditions only. Reading order, alt-text quality, heading meaning and table headers need a person, so results say "machine-validated (PDF/UA-1)" plus what the reviewer attested. |
| D6 | Apache-2.0, permissive dependencies only. | Universities, cities and consultants must be able to use and redistribute it. No AGPL/GPL code is linked; veraPDF runs as a separate process. |
| D7 | Remediation never changes what is on the page. | Export starts from the untouched original; every page must render pixel-identical. Auto-taggers that rewrite the text layer are the main failure of existing tools. |
| D8 | Local first. | Documents never leave the machine: a local server and browser UI first, then Docker for teams, then an installer. |
| D9 | Fidelity: the characters must match; how an extractor groups them may differ. | Tagging changes how text extractors order and space text. A change in the characters themselves is a failure; a whitespace or order difference is only a note. |
| D10 | Font problems are reported before review. | Fonts that are not embedded, or that have no Unicode mapping, can't be fixed by tagging without changing the page (D7). The font report says so up front, from veraPDF on the original. |
| D11 | Multi-page tables and lists are tagged per page, then merged in the structure tree. | The writing engine places content per page; merging afterwards gives one Table or L to a screen reader, and repeated header rows become pagination artifacts. |

## Pipeline

```
original.pdf
   │  backend: python -m pdfua_remediator detect      (Docling heron, OCR off, heading levels on)
   ▼
blocks.json            proposals: type, level, page, bbox, text, order, artifact
   │  pdfua_remediator.proposals.propose()  → unreviewed reviewed.json
   │  review UI (frontend/, below); spikes/make_reviewed.py simulates reviewer edits for the gate
   ▼
reviewed.json          THE CONTRACT (below)
   │  python -m pdfua_remediator export  (export.py: the two steps below, in a work folder)
   │  writer: java pdfua.writer.ReviewedTagWriter      (writer.py runs it; Accessure extraction + tagAsIs)
   ▼
tagged.pdf (+ .map.json)  StructTreeRoot, MCIDs, ParentTree, Artifacts, Figure /Alt, TH/Scope
   │  finalize.py: merge multi-page parts (D11), then /Lang, DisplayDocTitle, Title, XMP pdfuaid:part=1, Tabs, CIDSet
   ▼
final.pdf  ──► veraPDF ua1 (verapdf.py) + pixel/text fidelity (checks.py) + human attestation checklist
               (`export --check` runs both machine checks; `inspect` prints the tree with its text)
```

## blocks.json (detector output)

```json
{
  "source": "path.pdf", "seconds": 8.2,
  "pages": [{"page": 1, "width": 612.0, "height": 792.0}],
  "blocks": [
    {"order": 0, "type": "section_header", "page": 1, "bbox": [x0, y0, x1, y1],
     "text": "…", "level": 1, "artifact": false,
     "list_id": null, "marker": null, "rows": null, "cols": null, "cells": null}
  ]
}
```
Docling gives some blocks no text although the page has text under them: formulas (its formula
model is off) and tables of contents (`document_index`). For text-like blocks with empty text,
`detect` reads the PDF text layer under the bbox (pdfium, the writer's view of the box) and sets
`text_from_pdf: true`. `clean_text` shows characters a font maps to no Unicode (control,
private-use, unassigned) as U+FFFD and drops invisible format characters (soft hyphen). On a real
book this turned 3,860 empty elements into their real text (contents) or visibly broken text (math
in fonts without Unicode).
List items carry `list_id` (Docling's group ref; items of one list share it) and `marker`
(unreliable: Docling returned "\ufffd" for a real U+2022 bullet, so don't use it for labels).
Tables carry `rows`, `cols` and `cells` (one per *distinct* cell: `row`, `col`, `row_span`,
`col_span`, `bbox`, `header` = "column" | "row" | null, `text`, `bold` = share of the cell's
characters in a bold font, or null). Docling's grids can be wrong on
borderless tables (it merged two header rows and missed both spans on the budget sample),
which is exactly what the reviewer corrects.
`type` is Docling's label (`title`, `section_header`, `text`, `list_item`, `table`, `picture`,
`caption`, `footnote`, `page_header`, `page_footer`, …). `artifact` is true for furniture
(any non-body content layer). `order` is Docling's reading order.

## reviewed.json (the contract, D3)

```json
{
  "source": "C:/abs/path/original.pdf",
  "title": "Document title (becomes Info/XMP title, DisplayDocTitle)",
  "lang": "en-US",
  "edits": ["human-readable log of reviewer edits (audit trail)"],
  "dropped": [{"type": "…", "page": 1, "text": "…"}],
  "elements": [
    {"type": "H", "level": 1, "page": 1, "bbox": [x0, y0, x1, y1], "text": "…"},
    {"type": "P", "page": 1, "bbox": […]},
    {"type": "L", "page": 1, "bbox": […],
     "items": [{"bbox": […], "text": "• first item"}]},
    {"type": "Table", "page": 1, "bbox": […], "rows": 5, "cols": 3,
     "cells": [{"row": 0, "col": 0, "row_span": 2, "col_span": 1, "bbox": […],
                "header": "column", "text": "Program"}]},
    {"type": "Figure", "page": 1, "bbox": […], "alt": "…"}
  ],
  "artifacts": [
    {"kind": "page_footer", "page": 1, "bbox": […], "text": "…", "group": "page # of #",
     "pages": [1, 2, 3], "review": [{"code": "furniture-has-content", "level": "decide", "message": "…"}]}
  ]
}
```
Rules:
- `elements` order **is** the reading order.
- bbox: `[x0, y0, x1, y1]` in points in **displayed page space**: the page as a viewer shows it,
  with its `/Rotate` already applied, origin at the bottom-left corner of the visible page
  (MediaBox/CropBox offsets removed), y up. `page` is 1-based. This is what Docling reports and the
  space the tagging engine matches text in; it was checked on `/Rotate 90` slides and offset-MediaBox
  pages. The UI only flips y to draw (pdf.js `getViewport({scale: 1})` is the same page), and
  `frontend/tests/coords.pdfjs.test.ts` checks that pdf.js draws each text run inside its box on a
  normal, a rotated and an offset page.
- Any content not covered by an element becomes an **Artifact**. Leaving something out is how
  a reviewer marks decoration.
- `text` is informational (debugging and diffs); the writer uses bboxes, not text.
- **Table cells:** `header` "column" or "row" → `TH`; null → `TD`. The engine derives `Scope` from the
  pattern (a fully-header row → Column; a header in column 0 among data → Row; the top-left cell of a
  header row → Both). Spans become `RowSpan`/`ColSpan`. Uncovered grid slots become empty `TD`s.
- **Table proposals** (`pdfua_remediator/tables.py`, run by `proposals.propose`): overlapping cells are
  repaired (same rule as the writer), cell boxes are snapped to row/column bands so wrapped lines
  fall inside their cell (a row reaches down to the next row's text; skipped if Docling's rows
  overlap > 2 pt), and headers are proposed from bold styling when Docling has none or puts them
  on the wrong axis (key/value layouts). Never trusted silently: see `review`.
- **Multi-page tables and lists** (D11): a later part has `continues: true` (joins the nearest
  earlier element of the same type) and a table part may have `repeat_header_rows: n` (its first n
  rows repeat the header: left as pagination Artifact). `propose_continuations` sets these with
  strong evidence (tables: same column count and overlapping column bands, or an identical
  repeated header row; lists: same indent) and
  flags them "confirm"; weaker table evidence is only a "decide" flag. Docling gives each page's part
  of a list its own group id, so list ids can't be used.
- **`review`** (optional, any element): to-dos for the reviewer from the proposal stage,
  `[{"code", "level", "message"}]`. `level` "confirm" = we guessed, check it; "decide" = we couldn't.
  Codes so far: `table-no-headers` (decide), `table-headers-from-style` (confirm),
  `table-grid-repaired` (confirm), `table-continues` (confirm when joined, decide when only
  suspected), `list-continues` (confirm), `formula-as-text` (confirm: math tagged as a P of
  readable characters) and `formula-unreadable` (decide: more than 10 % of its characters are
  U+FFFD; make it a Figure with alt text, or remove it). The writer ignores it; the UI must show it and let the reviewer clear it, and
  export should warn while "decide" items remain.
- **`latex`** (optional, H/P/Figure; the writer ignores it): the formula in this box as LaTeX,
  accepted by the reviewer from a suggestion (`POST /api/documents/{id}/formula`, TexTeller on this
  computer: `pdfua_remediator/formulas.py`) or typed. It is a record and a starting point for the
  alt text, never spoken itself: a screen reader hears the Figure's `alt`, which the reviewer
  writes or copies from it. Suggestions are never stored until accepted (D5).
- **`confirmed`** (optional, any element; the writer ignores it): `true` when a reviewer checked
  the element. It answers that element's "confirm" notes and the proposal's `review` flags (the
  reviewer decided); notes that need an edit (figure without alt text, table without header
  cells, table/text overlap) stay until the edit is made. Each change is logged in `edits`
  (`#n P checked`, `page 4: 12 elements checked`). It is the record behind "human-attested" (D5).
  The export reports it back (`review.attestation`): how many elements were checked, and how many
  figures without alt text and tables without header cells went out. The CLI summary prints the
  same counts, and the server returns them as `export_result.review`. `finalize` also writes them
  into the PDF's XMP (`pdfuarev:` namespace, D13; `finalize.read_attestation`, shown by
  `inspect`), except in files that claim PDF/A (`export_result.attestation_skipped` says why).
- **`artifacts`** (informational; the writer ignores it): Docling's furniture (running headers,
  footers, page numbers) from `pdfua_remediator/furniture.py`, so the UI can show what will be
  skipped instead of hiding it. `group` is the text with digits as `#`; a fragment of a longer
  group's text joins that group (Docling splits a footer into lines on some pages). The first
  occurrence of a group with 8+ words gets `furniture-has-content` (decide): a notice in a
  footer is read by no one unless promoted. **Promoting** = moving that occurrence into
  `elements` as a P at its reading-order position (normally once, not on every page; edit set
  `schedule` in `make_reviewed.py`; the action is `review.promote`). Furniture left out stays an Artifact.
- **`dropped`**: Docling blocks of a type `proposals.TYPE_MAP` doesn't know. Their text would become
  an Artifact with nobody having looked at it, so the gate fails on any; the UI must show them.
- **List items:** the label (bullet, "1.", "a)", "(iv)") is detected from the start of the
  item's first line and becomes `Lbl`. Enumerators and ASCII-like bullets (- * − – —) need
  whitespace after them ("1.5 million", "e.g.", "-5 °C" are text); typographic bullets may touch
  the text. Checked by `writer/src/test/.../WriterSelfTest.java`; the engine sets `ListNumbering` (Disc, Decimal, …) from the labels.
- When you add fields (e.g. table cells, list item bboxes, multi-page spans), update this file,
  `proposals.py` and the writer together, and add a gate sample that exercises the new field.

## Writer internals (`ReviewedTagWriter`)

1. `DocumentProcessor.extractContents(pdf, new Config())` loads the document into veraPDF's
   static resources and returns semantic objects per page. Their leaf pieces (`TextChunk`,
   `ImageChunk`) carry **`StreamInfo`s**: links to the content-stream operators. MCIDs are
   attached through these links, so we never rewrite content streams ourselves.
2. All leaf chunks are pooled per page (walking `SemanticTextNode` → columns → lines → chunks,
   `TableBorder` cells, `PDFList` items, `SemanticHeaderOrFooter` contents). The engine wraps
   running headers/footers in `SemanticHeaderOrFooter`; until they were pooled, a promoted footer
   P found "no text inside bbox" and vanished. Header/footer chunks are counted apart
   ("header/footer text chunks left as Artifact (pagination)"), not as real text left behind.
   `LineChunk`/`LineArtChunk` (strokes, no text) are skipped; any other unknown kind is a WARNING
   (its text could not be tagged).
3. **Pass 1 (text elements, in reading order):** each H/P claims the unclaimed chunks whose
   *centre* is inside its bbox (2 pt tolerance), grouped into `TextLine`s → `TextColumn` →
   `SemanticParagraph` (→ `SemanticHeading` with `setHeadingLevel`). An H/P that finds no unclaimed
   text is skipped: a note if its text was already claimed by an earlier element (Docling often
   proposes a table and paragraphs over the same text) or if it has no text at all; a WARNING if
   the reviewed element has text but none is on the page in its bbox (a real loss).
   - **Table** is built from the reviewed grid. `TableGrid.plan` decides where each cell goes
     (pure logic, no engine objects; covered by `WriterSelfTest`), then `buildTable` turns the plan
     into `TableBorderRow[]` whose cell
     arrays point every grid slot at its `TableBorderCell` (a spanned cell fills several slots
     with the same object; that is how the engine sees spans). Headers use
     `setSemanticType(TABLE_HEADER)`. Each cell claims the chunks in its bbox → one
     `SemanticParagraph`. Text inside the table bbox but in no cell goes to the nearest cell
     (or the first cell if no cell has a bbox) with a WARNING. Overlapping cells: a cell whose
     span hits an occupied slot shrinks to 1×1, or, if its anchor slot is taken, its text joins
     the cell there (WARNING). Never let a later cell overwrite slots: the earlier cell would
     drop out of the grid with its text (and rows get unequal widths, veraPDF 7.2-42).
     Avoid 1×1 tables: the engine treats them as text blocks; `proposals` proposes P instead.
     Legacy (no `cells`): reuse Accessure's own table, with a WARNING.
   - **L** is built from the reviewed items (`buildList`): one `ListItem(bbox)` per item with
     its lines; `setLabelLength` from the label regex; `setContents(empty)`. Text inside the
     list bbox but in no item *or other element* is left as Artifact with a WARNING.
   - **Stray-text sweeps never run inside pass 1.** A list or table bbox can span columns and
     cover text of elements that come later in reading order; sweeping it early stole that text
     (582 chunks on one real tax form). Table strays are assigned in `postPass1`, list strays are
     only checked (not claimed) after all passes.
4. **Pass 2 (figures):** an `ImageChunk(bbox)` whose StreamInfos are the images, leftover text
   (e.g. chart axis labels) and vector paint operators inside the bbox
   (`PagePaints.takeInside`, after `markTaken` on text claimed by other elements). With alt
   text it becomes `EnrichedImageChunk(chunk, alt)`; without alt, Accessure writes a
   placeholder "image N", which the review UI must never let through.
**Invariant:** after building, every claimed non-blank chunk must be reachable from the built
tree (figure chunks count via their operators). Otherwise the writer reports "claimed text
missing from the structure tree", naming the element that claimed it. It caught two real
silent losses on real-world documents; keep it.
Every `[writer] WARNING` line means structure was dropped or guessed. The quality gate fails
on any WARNING, and on any real text left as Artifact.

5. Continuations: each part is built on its own page (StreamInfo has no page, so one object
   can't span pages). The writer checks a table part has the same column count as the part it
   continues and writes `OUT.pdf.map.json` (every built Table/L: index, type, page, rows/items,
   continues). `pdfua_remediator/continuations.py` merges after tagging (run by finalize when the
   map exists): matched by type+page+order, sizes verified, TR/LI moved, parts removed, ParentTree
   refs fixed. Any mismatch → nothing merged, finalize raises `MergeError` and export writes nothing.
6. `DocumentProcessor.setIDs` / `setIndexesForDocumentContents`, then
   `AutoTagger.tagAsIs(new ExtractionResult(contents, ns, null), null)` and `saveTo`.
7. Accessure normalises heading levels (no skips) and builds the ParentTree, RoleMap, Artifacts and link OBJRs.

Things the engine does *not* do (we must): `/Lang`, `ViewerPreferences/DisplayDocTitle`,
title, XMP `pdfuaid:part` (the paid "PDF/UA export" tier). This is `finalize.py`.
It also sets `/Tabs /S` on pages with annotations and removes `/CIDSet` from font descriptors
(optional in PDF/UA, often incomplete; kept if the file claims PDF/A-1).

## Font report (before review)

`python -m pdfua_remediator fonts IN.pdf [--json]` → `FontReport` (D10). veraPDF ua1 on the
**original**; only clause 7.21 is kept. Each check context is parsed for font name
(`/font[n](NAME)` or `/usedGlyphs[n](NAME NAME CODE …)`), page (`/pages[i]`, 0-based → 1-based)
and whether it's inside an annotation/form-field appearance (`/annots[`). Problems are grouped
by kind: `unicode` (7.21.7; "blocks reading" in page content, "fails PDF/UA" if only in form
fields), `not_embedded` (7.21.4.1-1), `font_data` (other 7.21), `auto_fixed` (7.21.4.2-2, the
CIDSet that finalize removes). `expected_rules` = what the export will still fail; the quality gate
asserts it matches veraPDF on the export exactly. The pikepdf `inventory` only
describes fonts (type, embedded, subset, standard-14); it lists fonts in resources that are never
drawn, so never derive problems from it. The UI will show this report on upload.

## Local server (`python -m pdfua_remediator serve`, D8)

`pdfua_remediator/server/`: a FastAPI app bound to **127.0.0.1 only**, on a random free port by
default, with a fresh token per launch.

- **Access:** the printed link carries the token once (`/?token=…`); the server answers with an
  HttpOnly, SameSite=Strict cookie and a redirect. API clients may send `Authorization: Bearer`.
  The `Host` header must be the server's own address (stops DNS rebinding) and an `Origin`
  header, when present, its own origin. Responses carry a strict Content-Security-Policy and
  `Cache-Control: no-store`.
- **Store** (`store.py`): SQLite for status, one folder per document under the per-user data
  directory (`PDFUA_DATA_DIR` overrides): `original.pdf` (never modified), `blocks.json`,
  `fonts.json`, `reviewed.json`, `export/`. Deleting a document removes the folder.
- **Model worker** (`worker.py`): one long-lived *spawned* process runs detect → propose → font
  report, one document at a time. Docling's models load once (the converter is cached); a crash
  there doesn't take the API down, and documents left half-processed are queued again at the next
  start.
- **Export** runs in one background thread (the writer and veraPDF are separate processes):
  `export(check=True)`; the result says `machine_checks_passed` — never "compliant" (D5).
- **Saving a review** (`PUT …/reviewed`) checks the shape (types, pages, boxes) and always resets
  `source` to the server's own copy of the original: a client can't point the writer at another file.
- Progress: `GET …/events` streams status changes as server-sent events.
- **Formula suggestions** (`POST …/formula`, `formulas.py`): renders the box (plus 4 pt) at 3x with
  pdfium and runs TexTeller on it in the API process, in a thread, one at a time (a lock).
  The model loads on the first request and stays loaded. Its weights (about 1.2 GB, pinned revision)
  download from Hugging Face on first use; nothing from the document is sent. It returns the
  cleaned LaTeX (no display delimiters, equation number or style wrappers) and the crop as a PNG
  `data:` URL. A bad page or box is a 422; a model that can't run (download, memory) is a 503
  with the reason. Nothing is saved: the UI stores `latex` only when the reviewer accepts it.

The endpoint list is in `server/app.py`. The review UI (a static build in `frontend/dist`) is
served from `/` by the same server. The CSP allows `'wasm-unsafe-eval'` only so pdf.js can compile
its WebAssembly image decoders; JavaScript eval stays blocked.

## Review UI (`frontend/`)

React 19 + TypeScript + Vite, built to static files the server serves; no third-party requests.

- **Page:** pdfjs-dist renders a bitmap only (no text or annotation layer). An **SVG** overlay in
  displayed-page points draws one box per element; boxes are focusable buttons (arrow keys move in
  reading order, Enter selects) with names that give type, position and text. Furniture
  (artifacts) is drawn dashed and hidden from assistive technology.
- **Reading order:** a dnd-kit sortable list is the authoritative order; mouse drag or Space, arrow
  keys, Space. Moves are announced.
- **Edits:** every change is a named command in a Zustand store (`src/store.ts`) recorded as Immer
  patches (undo/redo) and as a line in the contract's `edits` log. The skeleton covers retag H/P/Figure and
  heading level (a P or H made a Figure gets empty alt text to fill in; a Figure made text takes
  the text its box covers; either answers a formula note), Figure alt text, remove (content becomes an Artifact), promote furniture to content,
  title and language. Lists: join an item with the next (one item the detector split in two: the
  boxes are unioned, the texts joined), add the paragraph right after a list on the same page as its
  last item (the list box grows to hold it), or turn a list into one P per item. Boxes: see
  below. Table grids: see below.
- **Review aids:** each element gets notes, from the detector's flags plus UI checks (figure
  without alt text, table without header cells, skipped heading level, more than one H1). The
  reading order filters to "Needs review", and a dock steps through elements and jumps to the next
  one to review. The page fits the pane width by default, with fixed zoom steps and a switch that
  hides the boxes. Below 1024 px one pane shows at a time, chosen by tabs.
- **Long documents:** a 700-page book has over 10,000 elements. Review notes are computed once
  per edit; the reading order has a "Page n" view (the default above 300 elements) and pages its
  lists 100 rows at a time, turning to the list page that holds the selection; headers/footers and
  the document library are paged too. The page bitmap renders off screen and boxes are drawn only
  over the page whose bitmap is shown.
- **Checked state:** "Mark as checked" and "Check and go to next" in the inspector, "Check all
  on page n" in the Page view, a "Checked x / y" meter over the reading order, a tick on checked
  rows and boxes, and "Elements checked by you: x of y" in the export card.
- **Table headers:** the inspector sets headers as a pattern, n header rows at the top (cells get
  `header: "column"`) and m header columns at the left (`"row"`), with a preview rendered as a real
  `th`/`td` table. Headers that follow no such pattern show as "Custom" until a pattern replaces
  them. Choosing one clears the proposal's `table-no-headers` / `table-headers-from-style` flags
  and logs `#n Table headers: …` in `edits`.
- **Table/text overlaps:** a P, H or L with at least half its box inside a table on the same page
  is shown as two readings of the same words (notes on both, a checklist line per table). The
  inspector offers "Keep the table" or "Keep the text"; the other side is removed in one undoable
  step logged as `overlap on page N: kept #a, removed #b…`. The writer then tags the words once,
  in what was kept (it assigns each word to the first element in reading order that claims it).
- **Boxes:** H, P and Figure boxes can be moved and resized (lists and tables are made of their
  items and cells, so their outer box is not edited). Drag a corner of the selected box, or type
  its edges (points, origin bottom-left) in the inspector. "Add box" draws a new element for
  content the detector missed: text under it makes a P (retag it as a heading), none a Figure.
  It goes into reading order by position (the same rule as promoting furniture). An H or P takes
  the text its new box covers: pdf.js text runs whose centre is inside the box, the writer's
  rule, so it is a preview of what the writer tags (`src/pageText.ts`, page /Rotate and CropBox
  applied by the viewport). Dragged boxes are whole points. Logged as `#n P box changed to
  [x0, y0, x1, y1]` / `#n P added on page N at [...]`.
- **Table grid:** the inspector's "Fix the grid" picks a row and a column (the preview follows
  them) and offers: merge with the next row/column (a wrapped cell read as two lines: cells that
  meet across the two lines become one, a span crossing the stripe pulls its neighbours along,
  then the line is removed), split a row/column in two at the middle of its cells' boxes (each
  part takes the text under it; a box wholly on one side stays there with an empty cell beside
  it; spans across the line grow), and split a merged cell back into one cell per slot (its box
  shared out evenly). Pure functions in `src/tableGrid.ts`; every result keeps each slot covered
  once and `rows`/`cols` in step with the cells (`gridProblems`, checked by a randomized test).
  Cells an edit touches re-read their text from the page; others keep theirs. Logged as
  `#n Table rows 2 and 3 merged: now 3×2`. `repeat_header_rows` follows row edits inside it.
  `test_export_of_an_edited_table_grid` exports such a grid: no WARNING, veraPDF clean.
- **Text boxes over each other:** an H, P or L with at least half of the smaller box over an
  earlier one on the same page gets an `overlaps-element` decision: the writer tags the shared
  words in the earlier element and skips the later one (checked in `test_export.py`).
- **Formulas:** on a formula-flagged H/P and on figures, the inspector's Formula panel asks the
  server for a suggestion and shows the page crop next to the LaTeX rendered by KaTeX (loaded
  as a separate chunk, only when needed; its MathML output lets screen readers in the UI read it).
  The reviewer edits the LaTeX (a warning shows when it doesn't render), then accepts or discards
  it; "Type LaTeX" works without the model. Accepting logs `#n P formula LaTeX set`. On a
  figure, "Use as alt text" copies it into the alt text to reword. LaTeX alone doesn't answer the
  formula note: only a figure with alt text is read aloud.
- **Export checklist:** the export card lists the decisions still open (figures without alt text,
  tables without header cells, detector "decide" flags, headers/footers that may be content), with a
  link to the first. Exporting with any open asks first ("Review first" / "Export anyway"), from
  either export button. Nothing is blocked: the reviewer decides (D5).
- **Export:** saves, then runs the server's export and reports "machine checks passed" or the failed
  rules (D5), with the reminder that reading order, alt text, headings and table headers still need
  a person.
- **Tests:** Vitest for coordinates and commands; a pdf.js cross-check on a fixture made by the real
  pipeline (`tests/fixtures/make_fixtures.py`); Playwright against a mocked API under the server's
  real CSP, with axe (WCAG 2.1 AA) on both screens, keyboard-only reordering and a 300-box page.
- Packaging: phase 1 `uv tool install` + browser; phase 2 Docker; phase 3 a signed installer
  with relocatable Python, a jlink'd JRE and an offline model pack (heron has an ONNX export).
