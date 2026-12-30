# HTTP API

The review UI is a client of a small local HTTP API, and you can use the same API from your own
scripts or tools: upload PDFs, read and change the proposed structure, export tagged PDFs and read
the machine-check results.

If you don't need a server at all (scripts, CI), the command line does the same steps:
`detect`, `propose`, `export --check` (see `python -m pdf_accessibility_review --help`). To add a
whole folder of PDFs to the review app, use `batch`: see [many PDFs at once](configuration.md#many-pdfs-at-once).

- [Start the server for scripting](#start-the-server-for-scripting)
- [Authentication and the checks every request passes](#authentication-and-the-checks-every-request-passes)
- [The workflow](#the-workflow)
- [Endpoints](#endpoints)
- [Errors](#errors)
- [Example: a full round trip in Python](#example-a-full-round-trip-in-python)
- [OpenAPI](#openapi)

## Start the server for scripting

```bash
cd backend
uv run python -m pdf_accessibility_review serve --no-browser --port 8765
```

It prints a link, then keeps running until Ctrl+C:

```text
PDF Accessibility Review: http://127.0.0.1:8765/?token=Xy3...
```

- **The token is new on every start.** Read it from that line. A script that starts the server
  itself can read the line from the server's output.
- **`--port`** fixes the port. Without it, the server picks a free one, and the printed link says
  which.
- **Local only.** The server listens on 127.0.0.1 only. Other machines can't reach it, and documents
  never leave the computer unless you turn on a cloud [AI provider](#ai-providers). The other settings (data folder, default language, logs) are in
  [the configuration page](configuration.md).

## Authentication and the checks every request passes

Every request, including the OpenAPI spec, must pass three checks.

| Check | What to send | Otherwise |
|---|---|---|
| Token | `Authorization: Bearer <token>` | `401` |
| Host | `Host: 127.0.0.1:<port>` or `localhost:<port>`. HTTP clients send this by themselves when you use the printed address | `421` |
| Origin | No `Origin` header, or this server's own origin | `403` |

The browser UI gets the token as a cookie when the link is opened. Scripts use the header. These
checks stop other programs and web pages on the same computer from using the API, including through
DNS rebinding. Keep the token private while the server runs, because it grants full access.

## The workflow

```text
upload ──► queued ─►(recognising ─►) detecting ─► proposing ─► fonts ─► ready ──► (review) ──► export
                                                    └─► failed      PUT reviewed   export_status:
                                                                                   exporting ─► exported
                                                                                            └─► export_failed
```

1. **Upload** a PDF. Processing starts at once in a background process: Docling detects the
   layout, then the proposals and a font report are made. Follow `status`, either by polling the
   document or with the events stream. The first run also downloads the layout models, once.
2. **Read the reviewed document** when `status` is `ready`. It is the proposed structure: elements in
   reading order with their tags, boxes and review notes, plus the title and language. Its format
   is described in [architecture.md](architecture.md#reviewedjson-the-contract).
3. **Change it and save it** (optional). Send the whole document back with `PUT`. This is where a
   person, or your own tool, fixes the reading order, headings, alt text and table headers.
   Saving clears any earlier export.
4. **Export.** The server tags the untouched original with the saved structure, finalizes it, and
   runs veraPDF (PDF/UA-1) and a fidelity check (same pixels, same text). Follow `export_status`,
   then download the PDF and read `export_result`.

**Machine checks are not the whole review.** `machine_checks_passed: true` means veraPDF found
no failed PDF/UA-1 rule and nothing on the page changed. It does not mean the document is
accessible: reading order, alt text quality, heading levels and table headers still need a person
to confirm them.

## Endpoints

All paths start with `/api`. `{id}` is a document id (32 hex digits). Bodies are JSON unless noted.

| Method and path | What it does | Answers |
|---|---|---|
| `GET /api/health` | Is the server up | `{"ok": true}` |
| `GET /api/documents` | Every document, newest first | list of documents |
| `POST /api/documents` | Upload a PDF (multipart, field `file`, at most 200 MB); processing starts | `201`, the document |
| `GET /api/documents/{id}` | One document's status | the document |
| `GET /api/documents/{id}/events` | Status changes as server-sent events; ends when processing and export are finished | `text/event-stream` |
| `GET /api/documents/{id}/original.pdf` | The uploaded PDF, untouched | PDF |
| `GET /api/documents/{id}/pages.pdf` | The same, or for scanned pages a copy with the recognised text on them, invisible | PDF |
| `GET /api/documents/{id}/reviewed` | The reviewed document | reviewed JSON; its `ETag` header names this version |
| `PUT /api/documents/{id}/reviewed` | Save a reviewed document (the whole thing). Send the version you changed as `If-Match` (its `ETag`) so that a review saved by someone else in between is not overwritten; without the header the save replaces what is there | `{"saved": true}` and the new `ETag`; `412` when the review was changed since |
| `GET /api/documents/{id}/fonts` | Font problems in the original that tagging can't fix | font report |
| `GET /api/documents/{id}/existing-tags` | Whether the original was already tagged: share of text in tags, element counts, the programs that made it, the PDF/UA-1 rules it fails | existing-tags report |
| `GET /api/documents/{id}/bookmarks` | How many bookmarks (outline items, at every level) the original has, and its page count | `{"original", "pages"}` |
| `GET /api/documents/{id}/links` | The original's links: what each says and where it leads, and the addresses in the text that are not links | `{"links", "plain"}` (see below) |
| `GET /api/documents/{id}/fields` | The fields of a fillable form: what each one is, the name export gives it, and where it is read | `{"fields", "signed", "xfa"}` (see below) |
| `GET /api/documents/{id}/proposal/{source}` | The elements and artifacts to review, `source` = `detected` (the layout model) or `tags` (an already-tagged original's own tags), with `notes` on what could not be carried over | `{elements, artifacts, notes}`; 404 when there is none |
| `POST /api/documents/{id}/formula` | Suggest LaTeX for a box: `{"page": 1, "bbox": [x0, y0, x1, y1], "reader": "local"}`; `reader` `"ai"` asks the AI provider that is on | `{"latex", "model", "image"}`; `409` with `"ai"` when no provider is on, `502` when it can't be used |
| `POST /api/documents/{id}/alt-text` | Suggest alt text for a figure with the AI provider that is on: `{"page": 1, "bbox": [x0, y0, x1, y1], "context": "Figure 2. …"}` (`context`, optional, at most 2000 characters, is the text next to the figure, usually its caption) | `{"alt", "details", "decorative", "model", "image"}`; `409` when no provider is on, `422` when the model could not describe it, `502` when the provider can't be used |
| `POST /api/documents/{id}/formulas` | Read many formulas in the background: `{"boxes": [{"page", "bbox"}, …], "reader": "local"}` (at most 20,000; `"ai"` for the AI provider) | `202` with the pass's progress; `409` while one is running, or with `"ai"` when no provider is on |
| `GET /api/documents/{id}/formulas` | Progress of that pass and its results from position `since` on (`?since=120`) | `{"state", "total", "done", "failed", "model", "reader", "error", "seconds_per_formula", "results"}` |
| `DELETE /api/documents/{id}/formulas` | Stop the pass after the formula being read; what was read is kept | the progress |
| `GET /api/documents/{id}/refresh` | Whether the document's proposals were made by an older version and a refresh would change them, and how many saved edits a refresh would replace | `{"outdated", "reasons", "edits"}` |
| `POST /api/documents/{id}/refresh` | Rebuild the proposals and the review from the stored layout result and the page's text, without detecting again (seconds); keeps the title and language. Replaces the review: send `{"replace_review": true}` when edits were saved | the same, plus `"filled"`; `409` without `replace_review` when there are edits, or while exporting |
| `POST /api/documents/{id}/export` | Start an export in the background | `202`, the document |
| `GET /api/documents/{id}/export.pdf` | The tagged PDF | PDF |
| `GET /api/documents/{id}/checks` | What a person has to judge (contrast, use of color, reading order, …) and what was recorded | `{"reviewer", "checks"}` (see below) |
| `PUT /api/documents/{id}/checks` | Name the reviewer: `{"reviewer": "..."}` | the same |
| `PUT /api/documents/{id}/checks/{key}` | Record a check: `{"result": "ok", "note": "..."}`; `result` is `ok`, `problem`, `na` (does not apply) or `null` to take it back | the same |
| `GET /api/exports.zip` | The tagged PDFs of several exported documents, each with its accessibility report: `?ids=` with their ids, separated by commas (at most 200) | ZIP; `409` when one of them has no export |
| `GET /api/documents/{id}/report.html` | The accessibility report of the last export | HTML; `409` before the first export |
| `GET /api/overview.html` | Where every document stands: status, how much is reviewed, what is open, machine checks | HTML |
| `DELETE /api/documents/{id}` | Delete the document and every file kept for it; one that is still `queued` leaves the queue | `204`; `409` while it is processed or exported |
| `GET /api/settings/ai` | AI provider settings: providers, chosen provider and model, on or off, and whether a key is stored (never the key) | settings |
| `PUT /api/settings/ai` | Change them: `{"enabled", "provider", "providers": {id: {"model", "base_url", "parallel"}}}`, any subset (`parallel`, 1–16, for `openai_compatible` only) | settings; `422` lists what's missing |
| `PUT /api/settings/ai/{provider}/key` | Store a key in the operating system's keychain: `{"key": "..."}` | settings; `503` without a keychain |
| `DELETE /api/settings/ai/{provider}/key` | Remove that key (turns AI off if that provider was on) | settings |
| `POST /api/settings/ai/{provider}/models` | Test the connection: the models the stored key can use | `{"ok": true, "models": [{"id", "label", "images"}]}` or `{"ok": false, "message"}` |
| `GET /api/openapi.json` | This API as OpenAPI 3 | JSON |

### A document

```json
{
  "id": "3f2c9a0e5b7d4c1e8a6f0b2d4e6c8a10",
  "name": "syllabus.pdf",
  "pages": 2,
  "status": "ready",
  "error": null,
  "export_status": "exported",
  "export_result": { "machine_checks_passed": true, "ua1_failed": {}, "...": "see below" },
  "review": { "elements": 28, "checked": 12 },
  "created": 1766070000.0,
  "updated": 1766070042.5
}
```

| Field | Values |
|---|---|
| `status` | `queued`, `recognising` (only when pages have no text), `detecting`, `proposing`, `fonts`, `ready`, `failed` |
| `error` | Why processing failed (`status: failed`), else `null` |
| `export_status` | `none`, `exporting`, `exported`, `export_failed` |
| `review` | How many elements the review has and how many the reviewer checked; `null` until `ready` |
| `created`, `updated` | Unix time in seconds |

### The export result

`export_result` is set when `export_status` is `exported` or `export_failed`.

| Field | Meaning |
|---|---|
| `machine_checks_passed` | `true` when veraPDF found no failed PDF/UA-1 rule and the page did not change |
| `ua1_failed` | Failed rules: `{"7.21.4.1-1": "what the rule requires"}` |
| `fidelity_problems` | Differences in pixels or text between the original and the export. Text is compared with the original given the reviewer's character texts (below), since those change it on purpose. This should always be empty; anything here is a bug, so please report it |
| `writer_warnings` | What the writer could not do, such as an element whose box covers no text |
| `merged` | Tables and lists joined across pages |
| `review` | What the reviewer had done at export: `elements`, `checked`, `figures_without_alt`, `tables_without_headers`, `formulas_model_unchecked` (alt text a model wrote that no person checked), `formulas_left_out`, `figures_decorative` (images the reviewer marked as decorative), `characters_given_text`, `empty_header_cells` (header cells with no text and no header text, read as blank) |
| `attestation_embedded` | Whether that record was also written into the PDF's XMP metadata |
| `xmp_schemas_described` | In a file that claims PDF/A: the XMP schemas (`pdfuaid`, `pdfreview`) given the extension schema description PDF/A requires for them. Empty otherwise, or when the file already describes them |
| `characters_mapped`, `characters_skipped` | Characters given the reviewer's text in their font's Unicode map, and one line for each that could not be |
| `header_texts_written`, `header_texts_skipped` | Empty header cells given the reviewer's header text (as alt text on the header cell), and one line for each that could not be |
| `headers_linked` | Complex tables whose cells were linked to all of their header cells (Headers and IDs), one line each |
| `languages`, `languages_skipped` | Elements marked as in another language than the document (one line per language, with counts), and one line for each that could not be, with the reason |
| `semantic_tags`, `semantic_tags_skipped` | Captions, notes, quotes, code, formulas and tables of contents given their tag (one line per kind, with counts), and one line for each that stayed a plain paragraph, figure or list, with the reason |
| `blocks_in_items`, `blocks_in_items_skipped` | Paragraphs and tables put into the list item before them (one line each), and those left after the list with the reason |
| `lists_nested`, `lists_nested_skipped` | Lists given nested lists from their items' levels (one line each), and lists left flat with the reason |
| `links`, `links_skipped` | How the links are described (one line per kind, with counts), and one line for each description that could not be written |
| `fields`, `fields_skipped`, `fields_unchecked` | How the fields of a form are named and placed (one line each), what could not be done or needs a look, and how many names nobody has checked |
| `actualtext_restored`, `actualtext_skipped` | Replacement texts (ActualText) of the original put back after re-tagging, and one line per page where some could not be |
| `report` | The whole result as readable lines |
| `error` | Why the export failed (`export_status: export_failed`) |

A font problem in the original (see `GET …/fonts`, `expected_rules`) fails its rule in every export.
Only exporting the source document again, with its fonts embedded, fixes it. The one exception is
characters with no Unicode meaning (rule 7.21.7), which the reviewer can give a text.

### Characters with no Unicode meaning

The font report lists each such character drawn in page content under `characters`:
`{font, code, pages, uses, image, fixable, reason}`. `image` is the character drawn on its own
(a PNG data URL), so the reviewer can see what it is. `fixable` is `false` when the tool can't
address the font's character codes, and `reason` says why.

The reviewer's texts go into the reviewed document as `characters`:
`[{"font": "ABCDEF+CMEX10", "code": 20, "text": "⎡"}]`. Each text has 1 to 32 characters and
none of U+0000, U+FEFF or U+FFFE. At export each text is written into that font's ToUnicode
map. Screen readers, copy and search then get the text, and the rule passes for that character.
The page looks the same. The export records how many characters were given a text, as the
reviewer's reading of them.

### Many unreadable formulas

A formula whose characters don't read as text gets the review flag `formula-unreadable`. For a
document with hundreds of them, decide for all at once and record it in `formulas_choice`:

| `formulas_choice` | What you do |
|---|---|
| `"manual"` (or absent) | Handle each one: make it a Figure, suggest LaTeX with `POST …/formula`, check it against the page |
| `"model"` | Send every box to `POST …/formulas`, poll `GET …/formulas?since=n` (state `running`, then `done`, `cancelled`, `failed`, or `stopped` if the server stopped), and apply each `latex` result: type `Figure`, `latex` and `alt` set to it, the `formula-unreadable` flag replaced by `formula-model-read` |
| `"leave_out"` | Remove those elements (their content is exported as decoration, which screen readers skip) and add their number to `formulas_left_out` |

`"reader": "ai"` reads them with the AI provider turned on in settings instead of the model on
this computer: only each formula's crop is sent, four at a time. A problem with one crop (the
model declined, found no formula, or answered too long) becomes that box's `error`. A problem
with the provider (key refused, unknown model, no network) stops the pass: `state` `failed`, with
the reason in `error`.

Model results are readings nobody has checked. The export counts them in `review` and in the
PDF's metadata until a person sets `confirmed` on the element. A result with `error` instead of
`latex` is a box the model could not be shown.

### Already-tagged PDFs

When the original already has tags, `existing-tags` says how good they look and the reviewed
document has `"tags_choice": null`. Set it before export:

| `tags_choice` | Export |
|---|---|
| `"retag"` (or `null`) | New tags are written from the reviewed elements, as for an untagged PDF |
| `"repair"` | The same, but the review starts from the original's own tags: put `GET …/proposal/tags` into `elements` and `artifacts`, and set `"elements_from": "tags"` |
| `"keep"` | The original's own tags are kept; only the title, language and PDF/UA identification are set. The reviewed elements are not used |

The report's `coverage` counts the page text's characters: `tagged_percent` (in tags),
`artifact_percent` (marked as decoration) and `untagged_percent` (in neither, which a screen
reader may skip or misplace). A file can have many elements and still `0` percent tagged when its
tags don't reach the page content the way readers look for it (some design tools put the marked
content inside form XObjects without saying so). The `tags` proposal follows the tags' own
references, so `repair` can still recover what they meant.

### The accessibility report

`GET …/report.html` is one HTML file to send along with the exported PDF: what was done, the machine
checks, the checks by a person, and what is still open. It has no scripts and loads nothing. It is a
record, not a statement that the document conforms.

Software can't make some checks, so a person records them with `PUT …/checks/{key}`. `GET …/checks`
lists them, each with `key`, `title`, `about` (what to look for), `result`, `note`, `at` (when) and
`outdated`: `true` when the review was changed after the check. Recording a check doesn't clear the export, so
you can check the exported file and then get the report.

### Links

`GET …/links` lists the links of the original: the words each one covers (`text`), the `description`
export gives it, where it leads (`kind`, `target`), its boxes, and a `flag` when the description
deserves a look:

| `flag` | Why |
|---|---|
| `no-text` | No readable words, such as a linked logo: the address is all there is to say |
| `generic` | "click here", "read more" and the like |
| `address` | A raw web address |
| `differs` | The original's own description is not the words on the page |

Export describes a link by the original's own description, or by its visible words when there is
none, or it only repeats the address or is a program's ID. To say something else, add it to the reviewed document's `links`:
`[{"page": 1, "index": 3, "text": "Application form"}]`, with the `page` and `index` from the list
and 1 to 500 characters. It is then read instead of the words on the page. `plain` lists web and email
addresses in the text that are not links; export doesn't turn them into links, because that would change
the page. With `"tags_choice": "keep"` links go out as they are.

### Form fields

`GET …/fields` lists the visible fields of a fillable form, in page order. A screen reader says a
field's name, so each one needs one. The list has the name export gives the field when you say
nothing, and where it comes from:

| `name_from` | The name is |
|---|---|
| `pdf` | The form's own, unless it only repeats the field's internal name |
| `spoken` | The text its author wrote for screen readers in the form's second copy (XFA) |
| `caption` | The caption on a button |
| `page` | The words next to the field; in a table, its row and column |

Names other than the form's own are suggestions, and the export and the report say how many nobody
has checked. `flag` is `no-name`, `same-name` (another field is called the same) or `null`. `kind` is
`text`, `checkbox`, `radio`, `dropdown`, `list`, `button` or `signature`. Buttons that answer one
question share a `group` with the `question`; their `name` is the answer.

To name fields, add them to the reviewed document's `fields`, with the `page` and `index` from the
list and 1 to 500 characters:

```json
"fields": [
  {"page": 1, "index": 2, "name": "Email address"},
  {"page": 1, "index": 4, "question": "Which meal?"}
]
```

A `question` goes on the first button of its group (`group.page` and `group.index`).

Export reads a field inside the paragraph, list item or table cell its name comes from
(`places[].element` is that element's position in the saved review, with the table `cell` or list
`item`), or after the nearest element (`inside` is false).
To move it, put its `index` in `fields` on another element of the same page: `"fields": [2]`.

- `signed` counts digital signatures. Any change to a signed PDF makes them invalid, so the exported
  copy is no longer validly signed. The review screen asks before it exports one; the API does not.
- `xfa` is `copy` when the form has a second copy that some viewers use instead of the normal one.
  Export removes it, or they would ignore the names. It is `partial` when that copy has fields the
  normal form lacks; then it stays. A form that exists only as XFA is refused.
- What a field holds, submits and does is never changed. Export compares it with the original.
- With `"tags_choice": "keep"` fields get names but stay where they are.

### Bookmarks

Export builds the PDF's bookmarks from the reviewed headings: one per `H` element with text,
nested by `level`, in reading order, each pointing at its heading. A document of 21 pages or more
also opens with the bookmarks panel shown, unless the original chose another view. When the
original already has bookmarks (`GET …/bookmarks` counts them), they are kept unless the reviewed
document says otherwise:

| `bookmarks` | Export |
|---|---|
| `null` (or absent), `"keep"` | Keep the original's bookmarks; build them from the headings only when it has none |
| `"headings"` | Replace the original's bookmarks with ones built from the headings |

With `"tags_choice": "keep"` the original goes out as it is, bookmarks included. The report says
what was done (`bookmarks` in the export result).

`elements_from` (`"detected"` or `"tags"`) records which proposal the reviewed elements came
from. In the `tags` proposal, text the original's tags leave out is added from the layout model's
proposal, with a review flag `not-in-original-tags` to decide on.

### AI providers

The server can use an AI provider you set up: `anthropic` (Claude), `openai`, `gemini`, or
`openai_compatible`, which is any server with the OpenAI API shape, such as Ollama, LM Studio,
llama.cpp, vLLM or a hosted gateway, at the `base_url` you give (usually ending in `/v1`).

- Nothing is sent to a provider until it is chosen and `enabled` is `true`. Turning it on is
  the consent to send page crops and nearby text to that provider for every document. The
  settings answer `leaves_machine: true` unless the provider is an OpenAI-compatible endpoint on
  this computer (`localhost`).
- Keys go to the operating system's keychain (Windows Credential Manager, macOS Keychain, Secret
  Service on Linux). The answers only say `has_key`. `unencrypted: true` warns that a key would go
  over plain `http` to another machine.
- `POST …/models` lists models with the stored key: it checks the key and the address without
  sending any document or spending tokens. `images` is `true` or `false` when the provider says
  whether a model reads images, and `null` when it doesn't say. For an `openai_compatible`
  endpoint the server also asks llama.cpp (its model list), LM Studio (`/api/v0/models`) or
  Ollama (`/api/show`) about each model by name, and each model has a `preset`
  (`{family, licence, warning, figures}`, or `null`): the licence of an open model's weights,
  a licence restriction to know about, and `figures: false` for models that only transcribe.
  See [Running a model on your own computer](local-models.md).
- `parallel` is how many images a formula pass sends to the endpoint at once: 1 by default,
  because a model on one machine answers one image at a time. The cloud providers use 4.
- Formula reading uses it when asked: `"reader": "ai"` on `POST …/formula` and `POST …/formulas`.
- `POST …/alt-text` asks it to describe one figure: the crop of the box and the `context` text
  are sent, nothing else. `alt` is short; `details` is a chart's or diagram's longer
  description (`""` otherwise); `decorative: true` means the model thinks the figure conveys
  nothing. It is a suggestion: nothing is stored until the review is saved with it.
- Settings are kept in `settings.json` in the data folder, which holds no secrets.

### Boxes and pages

Boxes are `[x0, y0, x1, y1]` in PDF points, with the origin at the bottom-left of the page as it
is displayed (rotation applied). Pages count from 1. See
[architecture.md](architecture.md#reviewedjson-the-contract) for every element field.

## Errors

Errors answer with a status code and `{"detail": "..."}`:

| Status | When |
|---|---|
| `400` | The body is not JSON |
| `401` / `403` / `421` | Token, origin or host check failed (see above) |
| `404` | No such document or provider |
| `409` | Not possible in this state: the document isn't `ready` yet, an export is running, nothing exported yet, or deleting while busy |
| `412` | The review was saved by someone else since the version in `If-Match`: get it again before saving |
| `413` / `415` | The upload is larger than 200 MB, or not a PDF |
| `422` | The input is wrong. A refused save answers `{"detail": {"problems": ["element #3: page 9 is not in 1..2", ...]}}`. Numbers in messages count from 1, as on the review screen |
| `503` | Formula recognition could not run (for example, the model download failed), or there is no keychain to keep an AI key in |

## Example: a full round trip in Python

This script uploads a PDF, waits for the proposal, sets the language and lists the figures that
still need a description. It then exports, waits, and saves the tagged PDF. It needs `requests`
(`pip install requests`). Start the server in another terminal, then pass the link it printed:

```bash
python roundtrip.py "http://127.0.0.1:8765/?token=Xy3..." report.pdf
```

```python
import sys
import time
from pathlib import Path

import requests

link, pdf = sys.argv[1], Path(sys.argv[2])
base, token = link.split("/?token=")
api = requests.Session()
api.headers["Authorization"] = f"Bearer {token}"


def wait(doc_id, done):
    while True:
        doc = api.get(f"{base}/api/documents/{doc_id}").json()
        if done(doc):
            return doc
        time.sleep(1)


# 1. Upload, and wait until the structure is proposed.
with pdf.open("rb") as f:
    r = api.post(f"{base}/api/documents", files={"file": (pdf.name, f, "application/pdf")})
r.raise_for_status()
doc = wait(r.json()["id"], lambda d: d["status"] in ("ready", "failed"))
if doc["status"] == "failed":
    sys.exit(f"processing failed: {doc['error']}")

# 2. Read the proposal and change it.
url = f"{base}/api/documents/{doc['id']}"
reviewed = api.get(f"{url}/reviewed").json()
print(f"{len(reviewed['elements'])} elements, language {reviewed['lang']}")
reviewed["lang"], reviewed["lang_from"] = "en-GB", "set"
for i, e in enumerate(reviewed["elements"]):
    if e["type"] == "Figure" and not e.get("alt"):
        # Alt text has to come from a person who can see the figure: never invent it.
        print(f"element #{i + 1}, a figure on page {e['page']}, has no alt text yet")
r = api.put(f"{url}/reviewed", json=reviewed)
if r.status_code == 422:
    sys.exit("\n".join(r.json()["detail"]["problems"]))
r.raise_for_status()

# 3. Export, wait, and save the tagged PDF.
api.post(f"{url}/export").raise_for_status()
doc = wait(doc["id"], lambda d: d["export_status"] in ("exported", "export_failed"))
result = doc["export_result"]
if doc["export_status"] == "export_failed":
    sys.exit(f"export failed: {result['error']}")
print("\n".join(result["report"]))
out = pdf.with_name(f"{pdf.stem}-tagged.pdf")
out.write_bytes(api.get(f"{url}/export.pdf").content)
print(f"saved {out}")
```

To follow a document without polling, read the events stream. Each `data:` line holds the document
as JSON, and the stream ends when processing and any export are finished:

```python
import json

with api.get(f"{base}/api/documents/{doc_id}/events", stream=True) as r:
    for line in r.iter_lines(decode_unicode=True):
        if line.startswith("data: "):
            print(json.loads(line[6:])["status"])
```

With curl, using the token from the printed link:

```bash
TOKEN=...    # from the link the server printed
curl -s -H "Authorization: Bearer $TOKEN" -F "file=@report.pdf" http://127.0.0.1:8765/api/documents
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/api/documents/<id>
```

## OpenAPI

`GET /api/openapi.json` describes every endpoint as OpenAPI 3, behind the same token, for client
generators and API tools. The server doesn't host an interactive docs page (Swagger UI, ReDoc).
Those pages load scripts from the internet, and the server allows no third-party content. To
browse the spec, save it and open it in any OpenAPI viewer you have.
