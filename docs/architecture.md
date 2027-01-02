# Architecture

How the pipeline is built, and the reviewed-document format every component shares.

## Pipeline

```
original.pdf
   │  backend: python -m pdf_accessibility_review detect      (Docling heron, OCR off, heading levels on)
   ▼
blocks.json            proposals: type, level, page, bbox, text, order, artifact, print style
   │  pdf_accessibility_review.proposals.propose()  → unreviewed reviewed.json
   │  a person reviews and corrects it in the review UI (frontend/, below)
   ▼
reviewed.json          THE CONTRACT (below)
   │  python -m pdf_accessibility_review export  (export.py: the two steps below, in a work folder)
   │  writer: java pdfua.writer.ReviewedTagWriter      (writer.py runs it; Accessure extraction + tagAsIs)
   ▼
tagged.pdf (+ .map.json)  StructTreeRoot, MCIDs, ParentTree, Artifacts, Figure /Alt, TH/Scope
   │  finalize.py: merge multi-page parts, put back the original's ActualText, write the reviewer's
   │  character texts into ToUnicode, then /Lang, DisplayDocTitle, Title, XMP pdfuaid:part=1, Tabs, CIDSet
   ▼
final.pdf  ──► veraPDF ua1 (verapdf.py) + pixel/text fidelity (checks.py) + human attestation checklist
               (`export --check` runs both machine checks; `inspect` prints the tree with its text)
```

Python detects and orchestrates. The tag writer is Java because
[Accessure](https://github.com/opendataloader-project/opendataloader-pdf-accessure) (Apache-2.0)
can attach a structure tree and marked-content IDs to an existing PDF without rewriting its content
streams, and no permissively licensed Python library can. veraPDF runs as a separate process.
Export always starts from the untouched original: every page must render pixel-identical and keep
the same characters.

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
A paragraph that goes over a page or column is one block for each part, with that part's text.

**Scanned pages.** A page without a single character of text is read first (`recognise.py`), so real
text, and hidden text a scanner program added, is never replaced. The page is drawn at 200 dpi and
read by RapidOCR with the PP-OCRv6 models in its package, on OpenCV. The lines go into blocks.json
as `recognised` and onto a copy of the PDF as invisible text (`text_layer.py`: rendering mode 3, an
embedded font of plain boxes with a Unicode map, the page's own content untouched). Detection works
on that copy, and so does the review screen. The score of a line does not show whether it is right:
wrong words come with a high one. So each line is read again, enlarged, and a second reading that
differs is kept as `other`: on six pages with known text that marked 34 of 279 lines, among them 14
of the 17 with a mistake. Neither reading is right clearly more often, so the first one is used. Marks with a score under 0.5 are listed as `left_out` and not used.
Not handled: handwriting, pages lying on their side, formulas, and alphabets the models don't cover.

Docling gives some blocks no text although the page has text under them: formulas (its formula
model is off) and tables of contents (`document_index`). For text-like blocks with empty text,
`detect` reads the PDF text layer under the bbox (pdfium, the writer's view of the box) and sets
`text_from_pdf: true`. `clean_text` shows characters a font maps to no Unicode (control,
private-use, unassigned) as U+FFFD and drops invisible format characters (soft hyphen), so math in
fonts without Unicode shows as visibly broken text instead of an empty element.
List items carry `list_id` (the outermost Docling list group the item is in: a list nested in a
list item shares its outer list's id) and `marker`
(unreliable: Docling returned "\ufffd" for a real U+2022 bullet, so don't use it for labels).
Tables carry `rows`, `cols` and `cells` (one per *distinct* cell: `row`, `col`, `row_span`,
`col_span`, `bbox`, `header` = "column" | "row" | null, `text`, `bold` = share of the cell's
characters in a bold font, or null). Docling's grids can be wrong on borderless tables (merged
header rows, missed spans), which is what the reviewer corrects.
`type` is Docling's label (`title`, `section_header`, `text`, `list_item`, `table`, `picture`,
`caption`, `footnote`, `page_header`, `page_footer`, …). `artifact` is true for furniture
(any non-body content layer). `order` is Docling's reading order.

## reviewed.json (the contract)

The only interface between the detector, the review UI and the writer, so each can change on its
own.

```json
{
  "source": "C:/abs/path/original.pdf",
  "title": "Document title (becomes Info/XMP title, DisplayDocTitle)",
  "lang": "en-US",
  "lang_from": "pdf | default | text | set",
  "tags_choice": "retag | repair | keep | null (only for an original that is already tagged)",
  "elements_from": "detected | tags",
  "bookmarks": "keep | headings | null",
  "links": [{"page": 1, "index": 3, "text": "the reviewer's description"}],
  "formulas_choice": "manual | model | leave_out | null",
  "formulas_left_out": 0,
  "recognised": [{"page": 1, "bbox": [x0, y0, x1, y1], "text": "a line of a scanned page",
                  "score": 0.98, "other": "a line of a scanned pago", "checked": true}],
  "characters": [{"font": "ABCDEF+CMEX10", "code": 20, "text": "⎡"}],
  "edits": ["human-readable log of reviewer edits (audit trail)"],
  "dropped": [{"type": "…", "page": 1, "text": "…"}],
  "elements": [
    {"type": "H", "level": 1, "page": 1, "bbox": [x0, y0, x1, y1], "text": "…"},
    {"type": "P", "page": 1, "bbox": […]},
    {"type": "P", "page": 1, "bbox": […], "text": "Bonjour …", "lang": "fr"},
    {"type": "P", "role": "Caption", "page": 1, "bbox": […], "text": "Table 1. …"},
    {"type": "L", "page": 1, "bbox": […],
     "items": [{"bbox": […], "text": "• first item"},
               {"bbox": […], "text": "◦ nested item", "level": 1}]},
    {"type": "Table", "page": 1, "bbox": […], "rows": 5, "cols": 3,
     "cells": [{"row": 0, "col": 0, "row_span": 2, "col_span": 1, "bbox": […],
                "header": "column", "text": "Program"},
               {"row": 0, "col": 1, "row_span": 1, "col_span": 1, "bbox": […],
                "header": "column", "text": "", "header_text": "Notes"}]},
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
  pages. pdfium's characters and a bookmark's target are in the PDF's own space instead: convert with
  `_own_box` (`from_tags.py`) or `from_displayed` (`text_layer.py`). The engine measures a page turned
  sideways the wrong way round when it leaves out text beyond the page, so for documents with such a
  page the writer does that check itself. The UI only flips y to draw (pdf.js `getViewport({scale: 1})` is the same page), and
  `frontend/tests/coords.pdfjs.test.ts` checks that pdf.js draws each text run inside its box on a
  normal, a rotated and an offset page.
- Any content not covered by an element becomes an **Artifact**. Leaving something out is how
  a reviewer marks decoration.
- `text` is informational (debugging and diffs); the writer uses bboxes, not text.
- **Language:** `lang` is a BCP 47 tag; it becomes the catalog's `/Lang`. `lang_from` says where it
  came from: `pdf` (the original declares it; untagged PDFs often still do), `default` (the
  server's `--lang` / `PDF_REVIEW_LANG`, else `en-US`; nobody has checked it), `text` (most of the
  document's text is clearly in another language than the one declared or the default, so the
  proposal takes that one) or `set` (a person chose or confirmed it). The UI counts a `default` or
  `text` as an open decision until the reviewer confirms or changes it. Saving refuses a malformed tag.
- **Language of parts:** any element may carry its own `lang` when it is not in the document's
  language. The writer records such a P, H or Figure in its map (`nth` of `of` on its page);
  finalize (`language_tags.py`) finds the structure element before the page parts are merged and
  gives it `/Lang` after all moves. A table or list whose page parts differ gets it on its rows or
  items; a block put inside an element in another language (a paragraph in a list item, a caption
  in its table) states the document's. One that can't be identified with certainty gets none, and
  the export says why. Proposals (`languages.py`) come from the text alone: the share of a
  language's common small words, or the alphabet. Short texts, names, references and formulas give
  no answer, by design. Each proposal is flagged `lang-guessed` ("confirm"). Nothing is proposed
  when a person set a document language that most of the text is not in. Existing tags keep the
  `/Lang` of a whole element, from the tag or from its marked content (where Word writes it; there
  only another language counts, not another region); a language on some words inside an element
  can't be kept yet and is reported. One that the text contradicts is flagged `lang-differs`.
- **Recognised text:** `recognised` holds the lines read from scanned pages. At export they are put on
  a copy of the original, which the writer then tags; the page picture stays an Artifact. Each
  Figure on such a page without words in it gets one invisible character, since a tag has to hold
  something and a part of the page's picture can't be tagged by itself. Pixels are compared with the
  original, text with the copy. The reviewer corrects `text`; `read` then keeps what the model had read, and the elements
  the line is part of get the new text (`retext`, in recognise.py for proposals and scans.ts for
  the review). A line emptied by the reviewer is not text. The review screen takes the words of a
  scanned page from these lines, not from the PDF. A line counts as compared by a person when it has `checked: true`;
  the export, the report and the XMP record (`RecognisedLinesUnchecked`) say how many are not. With
  `tags_choice: "keep"` no text is added, and the export says so.
- **Already-tagged originals:** `tags_choice` is present only when the original already has a
  structure tree. `null` means nobody has decided (one open decision in the UI); `retag` tags the
  original again from `elements`, replacing its structure tree; `repair` exports the same way, but
  the review started from the original's own tags (`elements_from: "tags"`, below); `keep` exports the original's own
  tags unchanged: finalize still writes title, language, `MarkInfo` and the PDF/UA
  identification, but `elements` are not used and there is no review attestation.
- **Bookmarks:** finalize (`outlines.py`) builds the outline from the `H` elements with text, in
  `elements` order, nested by `level` (a skipped level nests under the nearest higher heading),
  each pointing at its heading's top-left corner (`/XYZ`) and, when the tagged H1–H6 elements line
  up one to one with the reviewed headings, at its structure element (`/SE`). The top level is
  open, deeper levels folded. 21 pages or more (Acrobat's threshold for bookmarks) also set
  `PageMode /UseOutlines` unless the original chose another view. An original's own bookmarks
  (the writer keeps them) stay unless `bookmarks` is `headings`; `null`/absent behaves as `keep`.
  Headings without text are left out and reported. With `tags_choice: "keep"` nothing changes.
- **Links:** the engine writes a link's address (or "Annotation" for a link inside the document) as the
  annotation's `/Contents` and as `/Alt` on its `Link` tag, where it replaces the visible words.
  Finalize (`links.py`) reads the original's links and rewrites both: `/Contents` gets the reviewer's
  text from `links`, else the original's description unless it only repeats the address or is a program's ID, else the
  words whose centres lie in the link's box. `/Alt` stays only when something other than the
  visible words should be read, or there are none. `index` is the annotation's place in the page's
  `/Annots` (the first, for a link that wraps over lines); a link whose box is not the same in the tagged
  file is reported and left. With `tags_choice: "keep"` nothing changes.
- **Form fields:** the engine puts each field in a `Form` tag at the end of the document with the
  alternative text "Annotation", which veraPDF accepts. `form_fields.py` reads the original's fields
  before the writer runs, suggests a name for each, and picks the element it belongs in: the one that
  holds the words that name it, the table cell it stands in, else the nearest element above. An
  element's `fields` (annotation indexes on its page) is the reviewer's choice and wins. The export
  marks the elements that get a field with `holds_fields`, so that the writer records them in its
  map; finalize pairs them before the page parts are merged and moves the `Form` tags after every
  other move. A field goes inside a P, LBody or table cell, and beside anything else. Names go to the
  field's `/TU`. A group of buttons has one field: `/TU` holds its question and each button's name is the
  `/Alt` of its tag, because the submitted values must stay as they are. A field without a name gets no
  description at all, so that the machine check fails (7.18.1-3) instead of hiding it. Reviewer's names
  are in `fields`: `{page, index, name?, question?}`. An XFA copy is removed when every field of its
  template is in the normal form; Adobe's usage-rights signature is removed too, since any change breaks it. The
  fidelity check draws the fields and compares their values, flags, options and actions. The review screen (`forms.ts`)
  reads the fields again after each save, because names and places follow the saved elements; between
  saves it follows each element through the edits. A field without a name is an open decision.
- **Table cells:** `header` "column" or "row" → `TH`; null → `TD`. An empty header cell is read as a
  blank header with every cell it heads, so the review asks the reviewer to make it a data cell
  (`header: null`) or give it `header_text`, the header it stands for. `header_texts.py` writes that
  as `/Alt` on the empty TH after tagging (the engine writes alt text only for figures): before
  multi-page parts are merged, each part is paired with its Table the same way as for the merge,
  and the TH is found by grid position (TRs in order, row and column spans). A TH with content of
  its own is never given /Alt. Header cells left empty are counted at export (`empty_header_cells`,
  XMP `EmptyHeaderCells`). The engine derives `Scope` from the
  pattern (a fully-header row → Column; a header in column 0 among data → Row; the top-left cell of a
  header row → Both). Spans become `RowSpan`/`ColSpan`. Uncovered grid slots become empty `TD`s.
- **Table proposals** (`pdf_accessibility_review/tables.py`, run by `proposals.propose`): overlapping cells are
  repaired (same rule as the writer), cell boxes are snapped to row/column bands so wrapped lines
  fall inside their cell (a row reaches down to the next row's text; skipped if Docling's rows
  overlap > 2 pt), and headers are proposed from bold styling when Docling has none or puts them
  on the wrong axis (key/value layouts). Never trusted silently: see `review`.
- **Nested lists:** a list item may carry `level` (0 when absent): 0 is the outer list, 1 a list
  inside the item before it, and so on, at most 7. The first item of a list that does not continue
  another is at level 0, and an item is at most one level deeper than the item before it (the
  server refuses a save that breaks this). Docling reads a nested list as one flat group, so the
  proposal takes levels from the items' left edges (`lists.infer_levels`: further right than the
  item before is one level deeper, back at an earlier indent returns to that level) and flags the
  list `list-nested` ("confirm"). A list read from existing tags keeps the depth of its L tags.
  A list part that continues on the next page carries the indents over: its first item takes the
  level whose indent it matches.
- **Paragraphs and tables in a list item:** a P or Table may carry `in_item: true`: it belongs to
  the item before it in reading order, the last item of the L right before it (past other
  `in_item` blocks). A list that goes on after such blocks is a later part (`continues: true`)
  of the same list. The writer builds each block beside the list and records in its map which
  list it follows (`item_of`), and for a P its place among the paragraphs built on its page
  (`nth` of `of`), since nothing else tells one /P from another; finalize
  (`list_blocks.attach_blocks`) moves it into that item's LBody, after the item's text, once
  the page parts are merged and before nesting, so a sub-list in the same item comes after it.
  A block it cannot identify with certainty stays after the list, and the export says why; a
  block with no list right before it (say, after a reorder) stays where it is, with a writer
  warning and a "decide" note in the UI. Proposals (`list_blocks.propose_in_item`) mark a P or
  Table that starts below the list's last item on the same page, within about two lines, at
  least 10 pt right of the item's left edge and at most 60 pt; a block after it joins the same
  item when it is also under the item, below that block within about two lines, and at most
  60 pt right of it (lined up, or indented like a vote line under a motion). A list that follows
  at one of the list's indents is joined to the list; both are flagged
  "confirm" (`list-item-block`, `list-continues`). Existing tags that put a P or Table inside a
  list item are read as part of the item's text for now.
- **Heading levels:** the layout model finds headings but calls nearly all of them level 1. Detection stores
  how each heading and paragraph is printed (`style`: size, bold, italic, colour, and whether it is an
  invisible layer over a scan), and `heading_levels.set_levels` ranks the headings by it: printed alike
  means the same level; larger, capital and bold ones rank higher. In a document that numbers its sections,
  the number gives the level ("3.2" is one below "3"). The first heading is the title, and no level is
  skipped. Text read from a scan has estimated sizes, so there sizes within 12 % count as the same.
  A heading that looks like body text and reads as a sentence, or three in a row that do, is flagged
  `heading-doubtful` ("confirm"); it stays a heading until a person changes it. Levels from existing tags are
  never touched. `tests/data/heading_levels.json` holds 384 headings of 17 public documents, labelled by hand
  (letters masked, print styles only): the test fails if fewer levels are right than before.
- **Captions, notes, quotes, code and formulas:** a P may carry a `role` (`Caption`, `Note`,
  `BlockQuote`, `Code`) and a Figure the role `Formula`. The engine has no objects for these, so
  the writer builds the P or Figure and records it in its map (`role`, `nth` of `of` on its page);
  finalize (`semantic_tags.py`) finds the element before the page parts are merged and gives it
  its tag after the other moves. `Note` gets an ID, which PDF/UA-1 requires; `BlockQuote` holds the
  P, and quoted paragraphs that follow each other share one; `Code` is an inline tag, so it goes
  inside a P; `Formula` needs `alt`, like a figure. A `Caption` right before or after a table on
  its page becomes the first or last child of that `Table` (one per table; not when a figure on
  the other side is nearer, its text starts like a figure's caption, or it stands between two
  page parts of the table). Any other caption stays beside what it describes: a figure's alt
  text replaces all that is inside the `Figure`, so a caption in there would not be read. The
  UI works out the same table (`review.tableOfCaption`). An element that can't be identified with
  certainty stays a P or Figure, and the export says why. Proposals take the roles from
  Docling's `caption`, `footnote` and `code` blocks (code is flagged `code-guessed`, "confirm");
  existing tags keep theirs.
- **Tables of contents:** an L with the role `TOC`; its items are the entries, with levels, and it
  goes on over pages (`continues`) like any list. Detection stores the page's text lines with a
  `document_index` block (`lines`), read from the PDF's text layer because the model's grid mixes
  lines up on a full page. `contents.entries` makes entries of them: levels come from the section
  numbers when most entries have one, else from the indents. A block whose page numbers don't grow
  is an index and stays a P. Proposals are flagged `contents-guessed` ("confirm"). After nesting,
  finalize makes `L` a `TOC`, `LI` a `TOCI` and the item's body a `Reference` (with the entry's
  link); nested contents sit in the `TOCI`. If an entry holds something a TOCI cannot, such as a
  table, it stays a list and the export says so.
- **Multi-page tables and lists:** a later part has `continues: true` (joins the nearest
  earlier element of the same type) and a table part may have `repeat_header_rows: n` (its first n
  rows repeat the header: left as pagination Artifact). `propose_continuations` sets these with
  strong evidence (tables: same column count and overlapping column bands, or an identical
  repeated header row; lists: the first item at the indent of one of the list's levels) and
  flags them "confirm"; weaker table evidence is only a "decide" flag. Docling gives each page's part
  of a list its own group id, so list ids can't be used.
  The same join works on one page, for small tables that share one header block (a header row
  printed once, then blocks of rows the detector reads as separate tables). The review UI offers it
  on a table without header cells whose previous table has the same column count
  (`review.tableJoin`). Joining sets `continues: true`, and each text element between the two
  tables (P or H, e.g. "Unit 2") becomes a full-width row (`col_span` = all columns) at the top of
  the joined part. Without that, the merge would move the label after the whole table. A join is
  refused when anything else lies between them, or text on another page. "Separate" clears
  `continues`. A joined part gets no "no header cells" note, because it is read with the first
  part's header row.
- **`review`** (optional, any element): to-dos for the reviewer from the proposal stage,
  `[{"code", "level", "message"}]`. `level` "confirm" = we guessed, check it; "decide" = we couldn't.
  Codes so far: `table-no-headers` (decide), `table-headers-from-style` (confirm),
  `table-grid-repaired` (confirm), `table-continues` (confirm when joined, decide when only
  suspected), `list-continues` (confirm), `list-item-block` (confirm), `formula-as-text` (confirm: math tagged as a P of
  readable characters) and `formula-unreadable` (decide: more than 10 % of its characters are
  U+FFFD; make it a Formula with alt text, or remove it), `formula-model-read` (confirm: a bulk
  model pass wrote this formula's LaTeX and alt text; see below). The writer ignores it; the UI shows it,
  lets the reviewer clear it, and asks before exporting while "decide" items remain.
- **`latex`** (optional, H/P/Figure; the writer ignores it): the formula in this box as LaTeX,
  accepted by the reviewer from a suggestion (`POST /api/documents/{id}/formula`, TexTeller on this
  computer: `pdf_accessibility_review/formulas.py`) or typed. It is a record and a starting point for the
  alt text, never spoken itself: a screen reader hears the Figure's `alt`, which the reviewer
  writes or copies from it. Suggestions are never stored until accepted: a model's guess is not a
  reviewer's decision.
- **Unreadable formulas, all at once** (`formulas_choice`): for documents with many
  `formula-unreadable` elements the reviewer decides for all of them. `manual`: one by one, as
  above. `model`: the UI sends every box to `POST …/formulas` (`server/formula_reads.py`: one
  background pass per document, sharing the recognizer's lock with single suggestions, results
  saved to `formula_reads.json` as they come) and applies the results as one undoable command,
  matched by page and box: each becomes a Figure with the role `Formula`, and `latex` and `alt` set to the model's LaTeX,
  `formula-unreadable` replaced by `formula-model-read`. That is the reviewer accepting the model's
  readings without checking each, so it is reported as such: the attestation counts
  `formulas_model_unchecked` (until the reviewer checks the element) and the XMP has
  `FormulasReadByModelUnchecked`. `leave_out`: the elements are removed (their content is exported
  as decoration) and `formulas_left_out` counts them (attestation and XMP `FormulasLeftOut`).
- **`confirmed`** (optional, any element; the writer ignores it): `true` when a reviewer checked
  the element. It answers that element's "confirm" notes and the proposal's `review` flags (the
  reviewer decided); notes that need an edit (figure without alt text, table without header
  cells, table/text overlap) stay until the edit is made. Each change is logged in `edits`
  (`#n P checked`, `page 4: 12 elements checked`). It is the record behind "human-attested": the
  tool never calls a document compliant on the strength of automated checks.
  The export reports it back (`review.attestation`): how many elements were checked, and how many
  figures without alt text, tables without header cells, formulas read by the model and not
  checked, and formulas left out went out, and how many characters the reviewer gave a text
  (`characters_given_text`, XMP `CharactersGivenText`). The CLI summary prints the
  same counts, and the server returns them as `export_result.review`. `finalize` also writes them
  into the PDF's XMP (`pdfreview:` namespace; `finalize.read_attestation`, shown by
  `inspect`). PDF/A allows only the XMP schemas it names plus those a file describes itself, so
  in a file that claims PDF/A, finalize also adds `pdfaExtension:schemas` descriptions for
  `pdfuaid` and `pdfreview` (`xmp_extension.py`); descriptions already there are kept and
  not repeated (`export_result.xmp_schemas_described`).
- **Decorative images:** marking a Figure as decorative moves it from `elements` to `artifacts` as
  `{"kind": "decorative", "page", "bbox", "text", "alt"}`: `text` is what is printed inside it (the
  reviewer is told that it is skipped too), `alt` the alt text it had, if any. Like anything not
  in `elements`, the image and that text become an Artifact. Keeping it listed makes the decision
  visible and reversible after the undo history is gone, and the attestation counts it
  (`figures_decorative`, XMP `FiguresDecorative`). Plain removal is for boxes that should not exist
  and is not counted.
- **`artifacts`** (informational; the writer ignores it): besides decorative images, Docling's furniture (running headers,
  footers, page numbers) from `pdf_accessibility_review/furniture.py`, so the UI can show what will be
  skipped instead of hiding it. `group` is the text with digits as `#`; a fragment of a longer
  group's text joins that group (Docling splits a footer into lines on some pages). The first
  occurrence of a group with 8+ words gets `furniture-has-content` (decide): a notice in a
  footer is read by no one unless promoted. **Promoting** = moving that occurrence into
  `elements` as a P at its reading-order position (normally once, not on every page). Furniture
  left out stays an Artifact.
- **`dropped`**: Docling blocks of a type `proposals.TYPE_MAP` doesn't know. Their text would become
  an Artifact with nobody having looked at it, so the gate fails on any; the UI must show them.
- **List items:** the label (bullet, "1.", "a)", "(iv)") is detected from the start of the
  item's first line and becomes `Lbl`. Enumerators and ASCII-like bullets (- * − – —) need
  whitespace after them ("1.5 million", "e.g.", "-5 °C" are text); typographic bullets may touch
  the text. Word's bullets count too: the Courier "o" sub-bullet (with whitespace after it) and
  Symbol/Wingdings bullets that extract as private-use characters (U+F0B7, U+F0A7, …). A bullet
  drawn a little lower than its text, and so sorted after it into the line, is moved back to the
  front when it lies wholly left of the rest of the line; nothing else in a line is reordered,
  because the tags' order becomes the content stream's. Checked by
  `writer/src/test/.../WriterSelfTest.java`; the engine sets `ListNumbering` (Disc, Decimal, …)
  from the labels, and `lists.nest_lists` sets it per list for nested lists. In proposals, an
  item that is only its bullet or number joins the item after it (`lists.join_bare_markers`).
- When you add fields (e.g. table cells, list item bboxes, multi-page spans), update this file,
  `proposals.py` and the writer together, and add a gate sample that exercises the new field.

## Writer internals (`ReviewedTagWriter`)

1. `DocumentProcessor.extractContents(pdf, new Config())` loads the document into veraPDF's
   static resources and returns semantic objects per page. Their leaf pieces (`TextChunk`,
   `ImageChunk`) carry **`StreamInfo`s**: links to the content-stream operators. MCIDs are
   attached through these links, so we never rewrite content streams ourselves.
2. All leaf chunks are pooled per page (walking `SemanticTextNode` → columns → lines → chunks,
   `TableBorder` cells, `PDFList` items, `SemanticHeaderOrFooter` contents: the engine wraps running headers and footers in it, and a
   promoted footer needs its text). Header/footer chunks are counted apart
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
     its lines; `setLabelLength` from the label regex; `setContents(empty)`. The list is built
     flat, whatever the items' levels: the nesting is done after tagging (step 5). Text inside the
     list bbox but in no item *or other element* is left as Artifact with a WARNING.
   - **Stray-text sweeps never run inside pass 1.** A list or table bbox can span columns and
     cover text of elements that come later in reading order; sweeping it early would steal that
     text. Table strays are assigned in `postPass1`, list strays are
     only checked (not claimed) after all passes.
4. **Pass 2 (figures):** an `ImageChunk(bbox)` whose StreamInfos are the images, leftover text
   (e.g. chart axis labels) and vector paint operators inside the bbox
   (`PagePaints.takeInside`, after `markTaken` on text claimed by other elements). With alt
   text it becomes `EnrichedImageChunk(chunk, alt)`; without alt, Accessure writes a
   placeholder "image N", which the review UI must never let through.
**Invariant:** after building, every claimed non-blank chunk must be reachable from the built
tree (figure chunks count via their operators). Otherwise the writer reports "claimed text
missing from the structure tree", naming the element that claimed it. Keep it: it is what
catches silent text loss.
Every `[writer] WARNING` line means structure was dropped, guessed or changed. The quality gate fails
on any WARNING, on any real text left as Artifact.

5. Continuations: each part is built on its own page (StreamInfo has no page, so one object
   can't span pages). The writer checks a table part has the same column count as the part it
   continues and writes `OUT.pdf.map.json` (every built Table/L: index, type, page, rows/items,
   continues; for a list also `levels` and `labels`, the level and label of each item built).
   After the merge, `pdf_accessibility_review/lists.py` (`nest_lists`) moves every deeper item into a new
   L inside the LBody of the item before it, which is how PDF expresses a nested list, and gives
   each list a ListNumbering from its own labels (Decimal, LowerAlpha, LowerRoman, Disc, …; the
   engine derives one for the whole flat list). Only structure elements move, so the ParentTree
   is unchanged. If the items in the tree don't match the recorded levels, the list stays flat
   and the export says so. `pdf_accessibility_review/continuations.py` merges after tagging (run by finalize when the
   map exists): matched by type+page+order, sizes verified, TR/LI moved, parts removed, ParentTree
   refs fixed. Any mismatch → nothing merged, finalize raises `MergeError` and export writes nothing.
6. `DocumentProcessor.setIDs` / `setIndexesForDocumentContents`, then
   `AutoTagger.tagAsIs(new ExtractionResult(contents, ns, null), null)` and `saveTo`.
7. Heading levels are written without gaps, as PDF/UA-1 requires (`closeHeadingGaps`, before step 6): a heading's
   level is its depth in the outline, so H1, H3, H2 is written as H1, H2, H2, and an outline without gaps stays as
   it was set. Each change is a WARNING in the export. (Left to itself, the engine closes gaps silently and moves
   the headings after them too.) Accessure then builds the ParentTree, RoleMap, Artifacts and link OBJRs.
   It sets each TH's Scope from its position (Column, Row, or Both for a corner).

**Complex tables (Headers/IDs):** after the merge and the list nesting, finalize runs
`table_headers.link_headers` on every Table in the tree (not with `tags_choice: "keep"`). A cell's headers are the nearest run
of column headers above it in each of its columns (Scope Column or Both, past data cells) and
the nearest run of row headers to its left (Scope Row or Both). A column header gets the column
headers above it, a row header the column headers above it and the row headers to its left, a
corner none. A table counts as complex when a header cell spans rows or columns, or a cell has
more than one column header or row header. Then each header cell it uses gets an `/ID` (kept in
the StructTreeRoot's IDTree; existing IDs are kept and never reused) and each cell a Headers
attribute in reading order. Scope stays. Simple tables are left to Scope. Because it reads the
tagged grid, it works the same for tables read from existing tags and tables joined across pages.
`inspect` prints `[Headers: …]` with the header texts.

Things the engine does *not* do (we must): `/Lang`, `ViewerPreferences/DisplayDocTitle`,
title, XMP `pdfuaid:part`. This is `finalize.py`.
It also sets `/Tabs /S` on pages with annotations and removes `/CIDSet` from font descriptors
(optional in PDF/UA, often incomplete; kept if the file claims PDF/A-1).

tagAsIs rewrites each page's marked content and drops the original's replacement texts
(`/Span <</ActualText …>> BDC … EMC`). Word, for example, puts one over each non-breaking
hyphen. Without them the extracted text changes. `actualtext.py` puts them back. The writer
keeps every text-showing operator (Tj, TJ, ', ") with the same operands and in the same order.
So each span is located by the text operators it encloses and wrapped again around the same
operators, inside the writer's tags. A span is put back only when it nests properly; otherwise
it is skipped and reported. If a page's text operators differ, nothing is put back on that page
and that is reported too. Form XObjects are not handled; the fidelity check would report text
they lose.

`unicode_map.py` writes the reviewer's `characters` into each font's ToUnicode CMap:
- A font that has a map gets a `bfchar` block before `endcmap`. A later entry wins, in both
  pdfium and veraPDF, so a wrong mapping is replaced as well.
- A font without a map gets a new one; other codes keep coming from the font's encoding.
- A map shared by several fonts is copied, so fonts the reviewer did not touch keep theirs.
- Fonts are found by the name veraPDF uses: a Type0 font under its descendant's name, a font
  without a name under `null`.
- Only simple fonts and Type0 fonts with an Identity encoding are handled; other encodings use
  codes of varying width.

ActualText does not help here: veraPDF's 7.21.7 checks only the ToUnicode value.

## Font report (before review)

Fonts that aren't embedded, or that have no Unicode mapping, can't be fixed by tagging without
changing the page, so the report says so before review.
`python -m pdf_accessibility_review fonts IN.pdf [--json]` → `FontReport`. veraPDF ua1 on the
**original**; only clause 7.21 is kept. Each check context is parsed for font name
(`/font[n](NAME)` or `/usedGlyphs[n](NAME NAME CODE …)`), page (`/pages[i]`, 0-based → 1-based)
and whether it's inside an annotation/form-field appearance (`/annots[`). Problems are grouped
by kind: `unicode` (7.21.7; "blocks reading" in page content, "fails PDF/UA" if only in form
fields), `not_embedded` (7.21.4.1-1), `font_data` (other 7.21), `auto_fixed` (7.21.4.2-2, the
CIDSet that finalize removes). `expected_rules` = what the export will still fail; the quality gate
asserts it matches veraPDF on the export exactly. The pikepdf `inventory` only
describes fonts (type, embedded, subset, standard-14); it lists fonts in resources that are never
drawn, so never derive problems from it. The server keeps the report (`GET …/fonts`). The review UI shows
it in a Fonts card (open when there are problems): each kind with its typefaces (subsets of one face
on one line), pages, explanation and what the author can do. After export, a failed rule that is in
`expected_rules` is marked as a font problem in the original.

For `unicode` problems, `characters` lists each (font, code) found in page content. Form-field
drawings are left out: fields are read by their name and value. Each entry has its pages, its
use count, a picture of the glyph drawn on its own (`glyph_image`: the font copied into a
one-page PDF, rendered by pdfium), `blank` when nothing of it is visible, and whether its font can be
addressed. The Fonts card shows them with one text field each. A report stored without `blank` was made
before the app drew them: the server draws them when the report is next asked for (`draw_missing`), which
leaves the review as it is. veraPDF lists up to 1000 failed checks per rule, so in a
truncated report the list can be incomplete; the export's veraPDF run reports any characters
that are still left.

## Existing tags (before review)

`python -m pdf_accessibility_review tags IN.pdf [--json]` → `ExistingTags` (`existing_tags.py`): whether
the original has a structure tree, `MarkInfo /Marked`, a PDF/UA claim (`pdfuaid:part`), the
programs that made it (Info or XMP), and the tree's element counts (RoleMap resolved; custom names
listed; stops at 500,000 elements). Coverage is counted in non-space characters with pdfium: text
in marked content whose MCID the page's structure tree references is *tagged*, text marked
`/Artifact` is *decoration*, the rest is *neither* (recursing into form XObjects). A tree whose
MCIDs match nothing on the pages (some design tools write one) shows 0% tagged. The worker stores
it as `existing_tags.json` with the original's failed PDF/UA-1 rules from the same veraPDF run as
the font report (`GET …/existing-tags`). The review UI shows it in an "Existing tags" card with the
choice of `tags_choice`.

**Repair** (`from_tags.py`): the original's structure tree becomes review elements. Each
structure element's content is followed through the tree's own references (`/K` MCIDs and MCRs
with the inherited `/Pg`), not the ParentTree, which is often missing or wrong in such files
(Canva puts marked content in form XObjects without the `/Stm` the reference needs; the tree still
says what it meant). pdfium locates each MCID: page objects (recursing into form XObjects with
their matrices) give the box, converted to displayed page space (crop box origin removed,
`/Rotate` applied, checked against pdfium's rendering at 0/90/180/270°); pdfium's text page gives
the text, so words break as a reader sees them even when every glyph is its own object. Types
follow the RoleMap: H1–H6 (`H` becomes level 1, flagged to confirm), L/LI (a list inside an item
becomes the items after it, one level deeper), Table/TR/TH/TD (RowSpan/ColSpan attributes; TH scope from `Scope`,
else the header pattern), Figure/Formula with `Alt`/`ActualText`, grouping types walked, other
types become P. Elements on several pages become one element per page (tables and lists with
`continues`). Screen readers skip what is inside a figure that has alt text, so text with a tag of
its own inside a figure (paragraph, heading, list, table, caption) becomes elements after the
figure, whose box is then its images and drawings (`figure-text-follows`, confirm). Words with no
tag of their own stay in a figure with alt text as its labels, quoted for the reviewer
(`figure-has-text`, confirm), unless there are more than 500 characters or no alt text. The writer
gives text to text elements before figures, so the boxes may overlap; an element the reviewer
removes goes back into the figure. Tags without content, and paragraphs without text, are left out and counted.
`fill_untagged` adds the layout model's elements that cover text in no tag (flag
`not-in-original-tags`, decide) where they don't overlap a tag element (a figure doesn't count: its text isn't read); detected headers and
footers stay unless a tag element covers them. The worker stores `proposal_detected.json` and
`proposal_tags.json` (`GET …/proposal/{detected|tags}`, with `notes`); the UI swaps them in one
undoable command and sets `elements_from`.

## Package (`scripts/build_package.py`)

One wheel with the built UI (without source maps, with the licences of what is in it) and the tag
writer compiled for Java 21 and later, in `pdf_accessibility_review/bundled/`. The build works on a
copy, so a checkout never holds bundled files that could go stale. `locations.py` decides where the app
finds its parts: environment variables first, then the checkout, then the package. The Accessure jar,
veraPDF and Java are not in the wheel: `setup` (`tools.py`) downloads pinned releases from their
publishers and verifies the checksums. veraPDF is its command-line jar from Maven Central, run with
the same Java as the writer. Java is downloaded only when `find_java` has none of version 21 or later
to offer. `doctor` starts each tool and reports what works.
On Windows, Java reads its command line in the system's code page, so a folder called `Łukasz` reaches it
as `?ukasz`. The jars and classes are therefore passed through `for_java` (`tools.py`), which uses Windows'
short name where needed. Java itself can't run from such a folder: `find_java` skips it and `setup` says so. Documents don't depend on short names: the writer gets `file:` addresses, and veraPDF
reads such a file from its standard input.
`scripts/smoke_test_install.py` tries an installed copy from `setup` to export and the review UI; the
release workflow runs it on clean Windows, macOS and Linux machines ([releasing.md](releasing.md)).
The Docling packages are pinned exactly in `pyproject.toml`, because an install does not use
`uv.lock` and another release proposes different headings and tables.

## Local server (`python -m pdf_accessibility_review serve`)

Documents never leave the computer unless the person turns on a cloud AI provider (below).
`pdf_accessibility_review/server/`: a FastAPI app bound to **127.0.0.1 only**, on a random free port by
default, with a fresh token per launch. Endpoints, authentication and a scripting example:
[api.md](api.md); the OpenAPI spec is served at `/api/openapi.json` (behind the token, no
interactive docs page, since that would load scripts from a CDN).

- **Access:** the printed link carries the token once (`/?token=…`); the server answers with an
  HttpOnly, SameSite=Strict cookie and a redirect. API clients may send `Authorization: Bearer`.
  The `Host` header must be the server's own address (stops DNS rebinding) and an `Origin`
  header, when present, its own origin. Responses carry a strict Content-Security-Policy and
  `Cache-Control: no-store`.
- **Store** (`store.py`): SQLite for status, one folder per document under the per-user data
  directory (`PDF_REVIEW_DATA_DIR` overrides): `original.pdf` (never modified), `blocks.json`,
  `fonts.json`, `existing_tags.json`, `proposal_detected.json`, `proposal_tags.json` (already-tagged
  originals only), `reviewed.json`, `export/`. Deleting a document removes the folder.
  Windows refuses to replace or remove a file that is open. Inside the server, reading a file and replacing one
  take turns; for another program a save waits up to two seconds. A deleted document leaves the list at
  once, and files still open are removed in the background or at the next start: the table `deleted` names
  them. Folders the database doesn't know are never removed, so a lost database doesn't cost the documents.
- **Model worker** (`worker.py`): one long-lived *spawned* process runs detect → propose → font
  report and existing tags, one document at a time. Docling's models load once (the converter is cached), from the
  local cache without contacting Hugging Face, which is used only to download a missing model
  (`hub.py`; TexTeller loads the same way); a crash
  there doesn't take the API down. The server watches the process: when it dies, the document it was working
  on is marked as failed, and a new process takes the documents that wait (after three deaths without
  taking a document, those fail too). Documents left half-processed by a server that ended are queued again
  at the next start. When veraPDF fails or takes longer than 15 minutes, the document is still ready to
  review, without a font report. The worker watches the server process and exits when it ends, even when the server is killed
  outright and never sends the stop message, so no worker is left holding the models in memory.
- **Export** runs in one background thread (the writer and veraPDF are separate processes):
  `export(check=True)`; the result says `machine_checks_passed`, never "compliant".
- **Saving a review** (`PUT …/reviewed`) checks the shape (types, pages, boxes) and always resets
  `source` to the server's own copy of the original: a client can't point the writer at another file.
- **Refreshing old proposals** (`server/refresh.py`, `GET/POST …/refresh`): stored documents keep
  the proposals made when they were processed. `check` looks at the stored layout result for what
  current proposal steps would change. For now that is blocks of the types whose text is read
  from the page (formulas, contents) still stored without text and not read from the page.
  `refresh` reads that text (`detect.fill_missing_text`) and re-runs the proposing step the
  worker uses (`worker.make_proposals`), keeping the review's title and language. It replaces the
  review, so the server refuses while saved edits exist unless `replace_review` is sent. The UI
  shows a "Proposals out of date" card and asks before replacing changes.
- **Many documents:** the `batch` command (`batch.py`) adds the PDFs of a folder to the same store and
  processes them in its own process, without the server. Whoever processes a document holds
  `processing.lock` in its folder, an operating-system lock that ends with its process, and claims it
  in the database, so the app and `batch` never work on the same one, and an app that starts
  meanwhile doesn't queue it again. A document that still waits can be deleted. `overview.py` makes
  one HTML page with where every document stands.
- Progress: `GET …/events` streams status changes of one document as server-sent events. The list of
  documents asks for the whole list every 1.5 seconds while any is processed: browsers open about six
  connections to one server, so a stream for each would block everything else.
- **Many exports:** the Documents page (`bulkExport.ts`) loads the review and form fields of each picked
  document and applies the rule of the review screen (`openDecisions`), so both say the same. It also stops at a document with
  no checked element and at a signed one. Those are left out unless the reviewer includes them. It then
  starts the ordinary export of each; the server runs them one after another, with or without the page.
  `GET /api/exports.zip` packs exported documents only. `batch` still never exports. An export cut off by
  closing the app is marked as failed at the next start.
- **Logs** (`logs.py`): `<data dir>/logs/server.log` for the API process and `worker.log` for the
  model worker. Each process has its own file, so two processes never rotate the same file.
  Files rotate at 2 MB, 3 kept. The log has stage timings and counts, export results (rule ids,
  counts) and tracebacks (`log.exception` wherever a failure is recorded for the UI). Documents are
  named by id. No file names, page text, alt text or LaTeX. No request log, because the launch link
  carries the token, and a filter also replaces the token anywhere it appears. Chatty libraries
  (Docling, transformers, HTTP clients) log warnings only. `serve --verbose` also prints the log to
  stderr.
- **Formula suggestions** (`POST …/formula`, `formulas.py`): renders the box (plus 4 pt) at 3x with
  pdfium and runs TexTeller on it in the API process, in a thread, one at a time (a lock).
  The model loads on the first request and stays loaded. Its weights (about 1.2 GB, pinned revision)
  download from Hugging Face on first use; nothing from the document is sent. It returns the
  cleaned LaTeX (no display delimiters, equation number or style wrappers) and the crop as a PNG
  `data:` URL. A bad page or box is a 422; a model that can't run (download, memory) is a 503
  with the reason. Nothing is saved: the UI stores `latex` only when the reviewer accepts it.

- **AI providers** (`pdf_accessibility_review/ai/`, `GET/PUT /api/settings/ai`): optional. The person
  chooses Claude (`anthropic` SDK), OpenAI (`openai`), Gemini (`google-genai`) or an
  OpenAI-compatible endpoint (the `openai` SDK with their `base_url`: Ollama, LM Studio,
  llama.cpp, vLLM, a hosted gateway), and a model. Turning it on (`enabled`) is the consent for
  every document: the settings page says what is sent where, and the top bar changes from "Local
  only" to "AI on · page crops can go to …" while a provider off this computer is on. An endpoint
  on `localhost` keeps everything here. Keys are stored in the OS keychain (`keyring`, service
  `pdf-accessibility-review`, one entry per provider), never in `settings.json`, the database, a
  response or the logs (a saved key is added to the log filter). Testing a connection lists the
  provider's models: it checks the key and address without sending a document or spending tokens.
  Whatever a model returns is a suggestion for the reviewer and is counted unchecked until a
  person confirms it.
- **Formulas with the AI provider** (`ai/vision.py`, `AiReader`): the same `image -> LaTeX` shape
  as TexTeller, so `POST …/formula` and the background pass take `"reader": "ai"`. It sends the
  crop's PNG and a fixed instruction (LaTeX only, no delimiters or equation number, `NONE` when
  there is no math), nothing else. Claude goes through the Messages API at effort `low`. Models
  that support them also get server-side refusal fallbacks (`fallbacks: "default"`). OpenAI and
  compatible endpoints get Chat Completions with a `data:` URL. Gemini gets `generate_content`.
  The reply is tidied (code fence, `NONE`) and then cleaned like TexTeller's. In a pass, crops are
  rendered one at a time in the pass's thread (pdfium is not thread-safe) and sent four at a
  time. Results keep box order. A per-image problem (`ImageError`: declined, cut off, no formula,
  rate limit) is that box's `error`. A provider problem (`ProviderError`: key, model, network)
  stops the pass with its reason.
- **Figure alt text with the AI provider** (`AiReader.describe`, `POST …/alt-text`): one figure
  at a time, from the inspector. It sends the figure's crop (scaled to at most 1568 px on its
  longest side) and, as context, the text of the elements just before and after it in reading
  order on the same page, usually its caption. That text is fenced and labelled as document
  content, not instructions. Claude runs at effort `medium`. The model answers `ALT:` (short)
  and `DETAILS:` (a chart's or diagram's data and trends, or `NONE`), or `DECORATIVE`. `NONE` or
  no alt text is an `ImageError` (422). The longer description can only go into the alt text,
  because export never adds anything to the page. The reviewer chooses whether to append it,
  edits both, and uses or discards the suggestion. Using it records "alt text set from <model>'s
  suggestion" in the edits and doesn't mark the figure as checked. A decorative answer is only
  shown; removing the figure stays the reviewer's action.
- **Open models on an endpoint** (`ai/presets.py`): a preset is found from the model id the
  endpoint reports (normalised to letters and digits, first matching pattern wins). It holds the
  licence of the weights, a warning for restrictive ones (Llama vision's EU exclusion,
  Qwen2.5-VL 3B's non-commercial licence, Gemma 3's terms, dots.ocr's ban on document scanning,
  AGPL MinerU2.5-2509, non-commercial Nougat), the fixed prompt a specialist needs
  (PaddleOCR-VL: `Formula Recognition:`), `figures: false` for models that only transcribe, extra
  request fields (Qwen3.5: `chat_template_kwargs.enable_thinking = false`) and temperature 0.
  Presets apply to `openai_compatible` only, never to the cloud providers. A model without one is
  used as is, with no licence claim. Answers are read leniently: reasoning in `<think>` blocks,
  code fences and `$$`/`\[ \]` wrappers are dropped, `ALT:` labels in any case or bold are
  accepted, and a description that repeats one run of text 25 times is refused (a formula relies
  on the output cap instead: a matrix row of zeros repeats legitimately). Endpoint requests wait
  up to 300 s, because a model on a laptop CPU can take a minute per image.

The endpoint list is in `server/app.py`. The review UI (a static build in `frontend/dist`) is
served from `/` by the same server. The CSP allows `'wasm-unsafe-eval'` only so pdf.js can compile
its WebAssembly image decoders; JavaScript eval stays blocked.

## Review UI (`frontend/`)

React 19 + TypeScript + Vite, built to static files the server serves; no third-party requests.

- **Saving:** (`src/saving.ts`) edits are saved by themselves 1.5 s after the last one and when the
  reviewer leaves the document; Ctrl+S saves now. Saves run one at a time. A save that fails is
  tried again every 10 s, and edits left unsaved on leaving are kept in memory and restored when the
  document is opened again; closing the window asks first while there are any. Each save carries
  the version it was made to (`If-Match`): a review saved elsewhere since, such as in another tab,
  stops autosave until the reviewer loads that version or keeps their own. No autosave runs during
  an export; a save after one removes the exported file, which no longer matches the review.
- **Page:** pdfjs-dist renders a bitmap only (no text or annotation layer). An **SVG** overlay in
  displayed-page points draws one box per element; boxes are focusable buttons (arrow keys move in
  reading order, Enter selects) with names that give type, position and text. Furniture
  (artifacts) is drawn dashed and hidden from assistive technology.
- **Reading order:** a dnd-kit sortable list is the authoritative order; mouse drag or Space, arrow
  keys, Space. Moves are announced.
- **Bookmarks:** the export card says how many bookmarks the headings will give (from
  `GET …/bookmarks`, the original's count and pages). When the original has its own, it offers
  keeping them or replacing them with the headings (`bookmarks` in the contract, an undoable edit).
- **Right-hand cards:** each card (proposals out of date, existing tags, unreadable formulas,
  inspector, export, report, headings, links, fonts, headers and footers) folds away from its heading, a button with
  `aria-expanded`. Which are folded (except fonts and headers and footers) is kept in the browser's `localStorage`
  (`src/panels.ts`). A card unfolds when the app takes the reviewer into it: selecting an
  element opens the inspector, and asking to export with decisions open opens the export card
  and the card the "go to" link points at. Fonts opens when there are font problems, and headers
  and footers start open, as before.
- **Headings card:** the outline, indented by level, 15 headings at a time. Select headings one by one, by level,
  every H1 after the first, or those that may not be headings (`heading-doubtful`), then set them to H1–H6 or P, or move them one level up or down. That is
  one command (`levelHeadings`): one undo, one line in `edits`. If a move would take any of them past H1
  or H6, nothing changes. It does not mark the headings as checked. The inspector links to the card.
- **Report card:** the checks software can't make (`report.py`, `CHECKS`), each with a result and a note, and
  the report's download. They are stored in `checks.json`, not in the contract: saving a review clears the
  export, and these checks are often made on the exported file. Each remembers the version (`ETag`) of the
  review it was made on, so a check older than the last change says so, in the card and in the report.
- **Links card:** from `GET …/links`, the links whose description needs a look (or all of them), each with a
  text field, its target, and a button that outlines it on the page. Not an open decision: it never
  holds up an export.
- **Edits:** every change is a named command in a Zustand store (`src/store.ts`) recorded as Immer
  patches (undo/redo) and as a line in the contract's `edits` log. Edits cover retag H/P/Figure and
  heading level (a P or H made a Figure gets empty alt text to fill in; a Figure made text takes
  the text its box covers; either answers a formula note), Figure alt text, remove (content becomes an Artifact), promote furniture to content,
  title and language (committing the same language confirms a default). Lists: join an item with the next (one item the detector split in two: the
  boxes are unioned, the texts joined), add the paragraph right after a list on the same page as its
  last item (the list box grows to hold it), indent or outdent an item (with the items nested
  in it; indent only to one level deeper than the item before), or turn a list into one P per item. Boxes: see
  below. Table grids: see below.
- **Review aids:** each element gets notes, from the detector's flags plus UI checks (figure
  without alt text, table without header cells, skipped heading level, more than one H1). The
  reading order filters to "Needs review", and a dock steps through elements and jumps to the next
  one to review. Its number is every element with a note; the export card counts the open decisions, and
  apart from them the elements that only have something to check (`reviewCounts`). The page fits the pane width by default, with fixed zoom steps and a switch that
  hides the boxes. Below 1024 px one pane shows at a time, chosen by tabs.
- **Read as text:** the dock swaps the page for the whole document as text, the way a screen reader
  gives it (`reading.ts`, tested without the UI). It follows what the export writes: page parts are
  joined, blocks are read inside their list item, each table cell comes with the headers that
  `table_headers.py` would link to it, and headings have the levels the writer gives them. A heading whose
  level the writer changes is marked. Links are not announced yet.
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
  either export button. Nothing is blocked: the reviewer decides.
- **Export:** saves, then runs the server's export and reports "machine checks passed" or the failed
  rules, never "compliant", with the reminder that reading order, alt text, headings and table headers still need
  a person.
- **Tests:** Vitest for coordinates and commands; a pdf.js cross-check on a fixture made by the real
  pipeline (`tests/fixtures/make_fixtures.py`); Playwright against a mocked API under the server's
  real CSP, with axe (WCAG 2.1 AA) on both screens, keyboard-only reordering and a 300-box page.
