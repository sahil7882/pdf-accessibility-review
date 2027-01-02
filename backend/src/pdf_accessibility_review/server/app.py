"""The local API. Documents stay on this computer unless the person turns on a cloud AI provider.

Bound to 127.0.0.1 only. Three checks stop other local processes and web pages (including DNS
rebinding) from using it:
  - a per-launch token: the URL printed at start carries it once (/?token=...); the server then
    sets it as an HttpOnly, SameSite=Strict cookie. API clients may send `Authorization: Bearer`.
  - the Host header must be this server's own address;
  - an Origin header, when present, must be this server's own origin.

Endpoints (all under /api, JSON unless noted):
  GET    /health
  GET    /documents                       list
  POST   /documents                       upload a PDF (multipart "file"); processing starts
  GET    /documents/{id}                  status
  GET    /documents/{id}/events           status changes (server-sent events)
  GET    /documents/{id}/original.pdf     the untouched upload
  GET    /documents/{id}/reviewed         the contract to review
  PUT    /documents/{id}/reviewed         save the reviewer's version
  GET    /documents/{id}/fonts            the font report
  GET    /documents/{id}/existing-tags    how much of an already-tagged original is tagged, by what
  GET    /documents/{id}/bookmarks        how many bookmarks the original has
  GET    /documents/{id}/links            its links: what each says and where it leads
  GET    /documents/{id}/fields           its form fields: what each is called and where it is read
  GET    /documents/{id}/checks           checks by a person; PUT to record them
  GET    /documents/{id}/report.html      the accessibility report of the last export
  GET    /documents/{id}/proposal/{src}   proposed elements: from the layout model or its own tags
  POST   /documents/{id}/formula          suggest LaTeX for a box ({page, bbox, reader}): local or AI
  POST   /documents/{id}/formulas         read many formulas in the background (local or AI)
  POST   /documents/{id}/alt-text         suggest alt text for a figure with the AI provider
  GET    /documents/{id}/formulas         that pass: progress and results (?since=n)
  DELETE /documents/{id}/formulas         stop that pass
  GET    /documents/{id}/refresh          are the proposals out of date (made by an older version)
  POST   /documents/{id}/refresh          rebuild them from the stored layout result (replaces the review)
  POST   /documents/{id}/export           tag + finalize + check, in the background
  GET    /documents/{id}/export.pdf       the exported PDF
  GET    /exports.zip?ids=a,b             many exported PDFs, each with its report
  DELETE /documents/{id}                  remove the document and all its files
  GET    /settings/ai                     AI provider settings (whether a key is stored; never the key)
  PUT    /settings/ai                     change them: provider, models, endpoint, on/off
  PUT    /settings/ai/{provider}/key      store a key in the OS keychain
  DELETE /settings/ai/{provider}/key      remove it
  POST   /settings/ai/{provider}/models   test the connection: the models the key can use
  GET    /openapi.json                    this API as OpenAPI 3 (behind the token like the rest)

For people scripting the API: docs/api.md.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

import pikepdf
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

from pdf_accessibility_review import logs
from pdf_accessibility_review.ai.providers import PROVIDERS, ProviderError, list_models
from pdf_accessibility_review.ai.settings import AiSettings, NoKeychain, SettingsError
from pdf_accessibility_review.existing_tags import ELEMENT_SOURCES, TAGS_CHOICES
from pdf_accessibility_review.finalize import tool_name
from pdf_accessibility_review.fonts import draw_missing
from pdf_accessibility_review.form_fields import (
    element_fields_problem,
    fields_problem,
    read_fields,
)
from pdf_accessibility_review.formulas import Recognizer, TexTeller, crop, suggest
from pdf_accessibility_review.header_texts import MAX_HEADER_TEXT
from pdf_accessibility_review.language_tags import lang_problem
from pdf_accessibility_review.languages import valid_lang
from pdf_accessibility_review.links import links_problem, read_links
from pdf_accessibility_review.list_blocks import in_item_problem
from pdf_accessibility_review.lists import level_problem
from pdf_accessibility_review.outlines import BOOKMARK_CHOICES, count_outline
from pdf_accessibility_review.overview import build_overview, progress
from pdf_accessibility_review.proposals import FORMULA_CHOICES, LANG_SOURCES
from pdf_accessibility_review.recognise import lines_problem
from pdf_accessibility_review.report import (
    CHECK_KEYS,
    MAX_REVIEWER,
    ReportData,
    build_report,
    check_problem,
    checks_view,
)
from pdf_accessibility_review.semantic_tags import role_problem
from pdf_accessibility_review.server import refresh as proposals_refresh
from pdf_accessibility_review.server.formula_reads import (
    Busy,
    FormulaReads,
    valid_boxes,
)
from pdf_accessibility_review.server.store import (
    EXPORT_DONE,
    MAX_UPLOAD,
    PROCESSING_DONE,
    Document,
    Store,
    without_folder,
)
from pdf_accessibility_review.server.worker import Worker
from pdf_accessibility_review.tools import sha256
from pdf_accessibility_review.unicode_map import text_problem
from pdf_accessibility_review.wording import nr

log = logs.get("server")

COOKIE = "pdf_review_token"
ELEMENT_TYPES = {"H", "P", "L", "Table", "Figure"}
MAX_LATEX = 20_000
DocId = PathParam(
    pattern=r"^[0-9a-f]{32}$", description="the document id (32 hex digits)"
)

API_DESCRIPTION = """\
The local API behind the review UI. It listens on 127.0.0.1 only. Send the access token from the
link `serve` prints as `Authorization: Bearer <token>`. Guide with examples: docs/api.md.
Machine checks are veraPDF PDF/UA-1; passing them does not make a document accessible on its own.
"""

# pdf.js renders with a worker from the same origin and decodes some images (JPEG 2000, JBIG2) in
# WebAssembly, which needs 'wasm-unsafe-eval' (compiling wasm only; JavaScript eval stays blocked).
# No third-party sources.
CSP = (
    "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
    "img-src 'self' blob: data:; "
    "style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)

PLACEHOLDER = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>PDF Accessibility Review</title></head><body><main>
<h1>PDF Accessibility Review</h1><p>The server is running. The review UI is not built
(<code>frontend/dist</code> is missing); the API is at <code>/api</code>.</p>
</main></body></html>"""


def create_app(
    store: Store,
    token: str,
    allowed_hosts: set[str],
    worker: Worker,
    static_dir: Path | None = None,
    recognizer: Recognizer | None = None,
    ai_settings: AiSettings | None = None,
    model_lister=list_models,
) -> FastAPI:
    origins = {f"http://{h}" for h in allowed_hosts}
    recognizer = recognizer or TexTeller()
    exporter = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-review-export")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for doc in store.list():
            # Exports run in this process: one from before was cut off, and nothing can be saved
            # or deleted while a document says it is being exported.
            if doc.export_status == "exporting":
                why = {"error": "the app was closed before it was finished"}
                store.update(doc.id, export_status="export_failed", export_result=why)
                log.info("%s: an export was cut off when the app stopped", doc.id)
        store.remove_deleted()
        worker.start()
        try:
            yield
        finally:
            worker.stop()
            exporter.shutdown(wait=False, cancel_futures=True)

    # No interactive docs pages: they load scripts from a CDN, which the CSP (and "nothing leaves
    # this computer") rules out. The spec itself is served, behind the token. Guide: docs/api.md.
    app = FastAPI(
        title="PDF Accessibility Review",
        version=_version(),
        description=API_DESCRIPTION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.recognizer = recognizer
    ai = ai_settings or AiSettings(store.data_dir)
    app.state.ai_settings = ai
    reads = FormulaReads(store, recognizer)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host") not in allowed_hosts:
            return _plain(421, "unknown host")
        origin = request.headers.get("origin")
        if origin is not None and origin not in origins:
            return _plain(403, "cross-origin request refused")
        given = request.query_params.get("token")
        if request.url.path == "/" and given is not None:
            if not secrets.compare_digest(given, token):
                return _plain(401, "wrong token: open the link the server printed")
            resp = RedirectResponse("/", status_code=303)
            resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")
            return _secure(resp)
        if not _authorised(request, token):
            return _plain(
                401, "open the link the server printed (it carries the access token)"
            )
        return _secure(await call_next(request))

    def doc_or_404(doc_id: str) -> Document:
        doc = store.get(doc_id)
        if doc is None:
            raise HTTPException(404, "no such document")
        return doc

    counted: dict[str, tuple[tuple[int, int], dict]] = {}

    def view(doc: Document) -> dict:
        """A document as the API gives it: with how much of its review is done. Counted again
        only when the review was saved: a long one takes a moment to read."""
        review = None
        path = store.folder(doc.id) / "reviewed.json"
        if doc.status == "ready" and path.exists():
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if (known := counted.get(doc.id)) and known[0] == stamp:
                review = known[1]
            else:
                review = progress(store.read_json(doc.id, "reviewed.json") or {})
                counted[doc.id] = (stamp, review)
        return doc.to_dict() | {"review": review}

    @app.get("/api/health", summary="Is the server up")
    def health() -> dict:
        return {"ok": True}

    def provider_or_404(provider: str) -> str:
        if provider not in PROVIDERS:
            raise HTTPException(404, "no such provider")
        return provider

    def chosen_reader(body: object) -> Recognizer | None:
        """None for the local model; the AI provider's reader for "reader": "ai"."""
        name = body.get("reader", "local") if isinstance(body, dict) else "local"
        if name == "local":
            return None
        if name != "ai":
            raise HTTPException(422, "reader must be 'local' or 'ai'")
        found = ai.reader()
        if found is None:
            raise HTTPException(409, "no AI provider is turned on (Settings)")
        return found

    async def json_body(request: Request) -> object:
        try:
            return await request.json()
        except ValueError as e:
            raise HTTPException(400, "body is not JSON") from e

    @app.get("/api/settings/ai", summary="AI provider settings")
    def get_ai_settings() -> dict:
        """The providers, the chosen one and model, whether AI is on, and per provider whether
        a key is stored in the keychain (`has_key`). Keys are never sent back."""
        return ai.public()

    @app.put("/api/settings/ai", summary="Change the AI provider settings")
    async def put_ai_settings(request: Request) -> dict:
        """`{enabled?, provider?, providers?: {id: {model?, base_url?}}}`. Turning AI on
        (`enabled: true`) is the consent to send page crops and nearby text to the chosen
        provider for every document; it needs a model, a stored key (unless the endpoint takes
        none) and, for an OpenAI-compatible endpoint, its address. 422 lists what is missing."""
        try:
            return ai.update(await json_body(request))
        except SettingsError as e:
            raise HTTPException(422, {"problems": e.problems}) from e

    @app.put("/api/settings/ai/{provider}/key", summary="Store an AI key")
    async def put_ai_key(request: Request, provider: str) -> dict:
        """`{key}`: kept in the operating system's keychain, never in a file or a response.
        503 when this computer has no keychain."""
        body = await json_body(request)
        key = body.get("key") if isinstance(body, dict) else None
        try:
            return ai.set_key(provider_or_404(provider), key)
        except SettingsError as e:
            raise HTTPException(422, {"problems": e.problems}) from e
        except NoKeychain as e:
            raise HTTPException(
                503, "no keychain on this computer to keep the key in"
            ) from e

    @app.delete("/api/settings/ai/{provider}/key", summary="Remove an AI key")
    def delete_ai_key(provider: str) -> dict:
        """Removes the key from the keychain. If that provider was on, AI is turned off."""
        try:
            return ai.delete_key(provider_or_404(provider))
        except NoKeychain as e:
            raise HTTPException(503, "no keychain on this computer") from e

    @app.post("/api/settings/ai/{provider}/models", summary="Test an AI connection")
    def ai_models(provider: str) -> dict:
        """Lists the models the stored key can use, with the saved endpoint address. This checks
        the key and the address without sending any document or spending tokens. Always 200:
        `{ok: true, models: [{id, label, images}]}` or `{ok: false, message}`."""
        key, base_url = ai.connection(provider_or_404(provider))
        try:
            models = model_lister(provider, key, base_url)
        except ProviderError as e:
            log.info("AI models for %s: %s", provider, e)
            return {"ok": False, "message": str(e)}
        log.info("AI models for %s: %d", provider, len(models))
        return {"ok": True, "models": [m.to_dict() for m in models]}

    @app.get("/api/documents", summary="List documents")
    def list_documents() -> list[dict]:
        """Every document, newest first, with its processing and export status."""
        return [view(d) for d in store.list()]

    @app.get(
        "/api/overview.html",
        summary="Where all documents stand",
        response_class=HTMLResponse,
    )
    def overview() -> HTMLResponse:
        """One HTML file with a row per document, in the order they were added: its status, how
        much of the review is done, what is open, and the machine checks of its export. A record,
        not a statement of conformance."""
        rows = [store.overview_row(d) for d in reversed(store.list())]
        now = time.time()
        name = f"accessibility-overview-{time.strftime('%Y-%m-%d', time.localtime(now))}.html"
        return HTMLResponse(
            build_overview(rows, now, tool_name()),
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.post("/api/documents", status_code=201, summary="Upload a PDF")
    async def upload(file: UploadFile) -> dict:
        """Multipart field `file`, at most 200 MB. Processing (detection, proposals, font report)
        starts at once in the background: follow `status` until `ready` or `failed`."""
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, f"larger than {MAX_UPLOAD // (1024 * 1024)} MB")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(415, "not a PDF")
        name = Path(file.filename or "document.pdf").name[:200]
        doc = store.create(name, data)
        log.info("%s: uploaded, %d bytes", doc.id, len(data))  # never the file name
        worker.submit(doc.id)
        return view(doc)

    @app.get("/api/documents/{doc_id}", summary="Document status")
    def get_document(doc_id: str = DocId) -> dict:
        return view(doc_or_404(doc_id))

    @app.delete("/api/documents/{doc_id}", status_code=204, summary="Delete a document")
    def delete_document(doc_id: str = DocId) -> Response:
        """Removes the document and every file kept for it. One that still waits (`queued`) is
        taken out of the queue. 409 while it is being processed or exported."""
        doc = doc_or_404(doc_id)
        if doc.status == "queued" and store.drop_queued(doc_id):
            log.info("%s: deleted before it was processed", doc_id)
            return Response(status_code=204)
        doc = doc_or_404(doc_id)
        if doc.status not in PROCESSING_DONE or doc.export_status not in EXPORT_DONE:
            raise HTTPException(409, "still being processed")
        reads.forget(doc_id)
        store.delete(doc_id)
        counted.pop(doc_id, None)
        log.info("%s: deleted", doc_id)
        return Response(status_code=204)

    @app.get(
        "/api/documents/{doc_id}/events", summary="Status changes (server-sent events)"
    )
    async def events(request: Request, doc_id: str = DocId) -> StreamingResponse:
        """`text/event-stream`: one `data:` line with the document (as from the status endpoint)
        per change. The stream ends when processing and any export are finished."""
        doc_or_404(doc_id)

        async def stream():
            last, idle = None, 0.0
            while not await request.is_disconnected():
                doc = store.get(doc_id)
                if doc is None:
                    return
                state = (doc.status, doc.export_status, doc.error, doc.updated)
                if state != last:
                    last, idle = state, 0.0
                    yield f"data: {json.dumps(view(doc))}\n\n"
                    if (
                        doc.status in PROCESSING_DONE
                        and doc.export_status in EXPORT_DONE
                    ):
                        return
                elif idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.5)
                idle += 0.5

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )

    @app.get(
        "/api/documents/{doc_id}/original.pdf", summary="The uploaded PDF, untouched"
    )
    def original(doc_id: str = DocId) -> FileResponse:
        doc = doc_or_404(doc_id)
        return FileResponse(
            store.original(doc_id), media_type="application/pdf", filename=doc.name
        )

    @app.get(
        "/api/documents/{doc_id}/pages.pdf", summary="The pages, with recognised text"
    )
    def pages_pdf(doc_id: str = DocId) -> FileResponse:
        """The original, unless pages of it were scanned: then the same pages with the recognised
        text on them, invisible. The review screen shows this one and reads text from it."""
        doc = doc_or_404(doc_id)
        return FileResponse(
            store.pages(doc_id), media_type="application/pdf", filename=doc.name
        )

    def ready(doc_id: str) -> Document:
        doc = doc_or_404(doc_id)
        if doc.status != "ready":
            raise HTTPException(409, f"not ready ({doc.status})")
        return doc

    @app.get("/api/documents/{doc_id}/reviewed", summary="The reviewed document")
    async def get_reviewed(response: Response, doc_id: str = DocId) -> dict:
        """The structure to review (reading order, tags, alt text, tables, title, language), in
        the format described in docs/architecture.md. 409 until the document is ready. The
        `ETag` header names this version: send it back as `If-Match` when saving."""
        ready(doc_id)
        # Not in a thread: a save can't land between the tag and the content.
        if tag := store.version(doc_id, "reviewed.json"):
            response.headers["ETag"] = tag
        return store.read_json(doc_id, "reviewed.json")

    @app.put(
        "/api/documents/{doc_id}/reviewed",
        summary="Save the reviewed document",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": {"type": "object"}}},
            }
        },
    )
    async def put_reviewed(
        request: Request, response: Response, doc_id: str = DocId
    ) -> dict:
        """Replaces the reviewed document. 422 with `detail.problems` (a list of sentences) when
        its shape is wrong; `source` is always set by the server. Clears any earlier export.
        With an `If-Match` header (the `ETag` of the version the changes were made to), 412
        when the review was changed since, for example in another tab; without it, the save
        replaces whatever is there. The answer's `ETag` names the saved version."""
        ready(doc_id)
        try:
            body = await request.json()
        except ValueError as e:
            raise HTTPException(400, "body is not JSON") from e
        # Checked after the body arrived; nothing below waits, so no other save gets between.
        doc = ready(doc_id)
        if doc.export_status == "exporting":
            raise HTTPException(409, "an export is running")
        expected = request.headers.get("if-match")
        if expected not in (None, "*", store.version(doc_id, "reviewed.json")):
            raise HTTPException(
                412, "the review was changed since these changes were started"
            )
        problems = validate_reviewed(body, doc.pages or 0)
        if problems:
            log.warning("%s: save refused, %d problems", doc_id, len(problems))
            raise HTTPException(422, {"problems": problems})
        # The writer opens `source`: it is the server's own copy, never a client-chosen path.
        body["source"] = str(store.original(doc_id).resolve())
        store.write_json(doc_id, "reviewed.json", body)
        store.update(doc_id, export_status="none", export_result=None)
        log.info(
            "%s: review saved, %d elements, %d edits",
            doc_id,
            len(body["elements"]),
            len(body.get("edits") or []),
        )
        response.headers["ETag"] = store.version(doc_id, "reviewed.json")
        return {"saved": True}

    @app.get("/api/documents/{doc_id}/fonts", summary="Font report of the original")
    def fonts(doc_id: str = DocId) -> dict:
        """Font problems that tagging cannot fix, found by veraPDF before review.
        `available: false` with a `reason` when veraPDF was not installed or failed."""
        ready(doc_id)
        report = store.read_json(doc_id, "fonts.json")
        if report and draw_missing(store.original(doc_id), report):
            store.write_json(doc_id, "fonts.json", report)
        return report

    @app.get(
        "/api/documents/{doc_id}/existing-tags",
        summary="Existing tags of the original",
    )
    def existing_tags(doc_id: str = DocId) -> dict:
        """Whether the uploaded PDF was already tagged, and if so: the share of its text in
        tags, in Artifacts and in neither; element counts; the programs that made it; and the
        PDF/UA-1 rules the original fails (`ua1_failed`, null when veraPDF was missing). The
        reviewer chooses what to do with them in the reviewed document's `tags_choice`."""
        ready(doc_id)
        report = store.read_json(doc_id, "existing_tags.json")
        if report is None:  # processed before this report existed
            raise HTTPException(404, "no existing-tags report for this document")
        return report

    @app.get(
        "/api/documents/{doc_id}/bookmarks",
        summary="Bookmarks of the original",
    )
    def original_bookmarks(doc_id: str = DocId) -> dict:
        """How many bookmarks (outline items, at every level) the uploaded PDF has, and its
        page count. An original's bookmarks are kept at export unless the reviewed document's
        `bookmarks` is "headings"; without any, bookmarks are built from the headings."""
        ready(doc_id)
        with pikepdf.open(store.original(doc_id)) as pdf:
            return {"original": count_outline(pdf), "pages": len(pdf.pages)}

    @app.get("/api/documents/{doc_id}/links", summary="Links of the original")
    def original_links(doc_id: str = DocId) -> dict:
        """The uploaded PDF's `links`, in page order: the words each covers (`text`), the
        `description` export gives it, where it leads (`kind`, `target`), its boxes, and a `flag`
        when the description deserves a look: `no-text`, `generic` ("click here"), `address` (a
        raw web address) or `differs` (the original's description is not the words on the page).
        Change a description in the reviewed document's `links`, by `page` and `index`.
        `plain` lists the web and email addresses in the text that are not links."""
        ready(doc_id)
        found = read_links(store.original(doc_id))
        return {"links": [x.as_json() for x in found.links], "plain": found.plain}

    @app.get("/api/documents/{doc_id}/fields", summary="Form fields of the original")
    def original_fields(doc_id: str = DocId) -> dict:
        """The uploaded PDF's form `fields`, in page order: what each is (`kind`), the `name` export
        gives it and where that name comes from (`name_from`: `pdf`, `spoken`, `caption` or
        `page`), its `group` when it is one of several buttons that answer one question, and its
        `places`: boxes, and the element of the saved review its tag goes into. A `flag` marks a
        field with `no-name`, or the `same-name` as another. Change a name in the reviewed
        document's `fields`, by `page` and `index`; move a field with `fields` on an element.
        `signed` counts digital signatures (an export makes them invalid); `xfa` says whether the
        form has a second copy that export removes (`copy`) or has to keep (`partial`)."""
        ready(doc_id)
        reviewed = store.read_json(doc_id, "reviewed.json") or {}
        return read_fields(store.original(doc_id), reviewed.get("elements")).as_json()

    @app.get(
        "/api/documents/{doc_id}/proposal/{source}",
        summary="Proposed elements from the layout model or the original's tags",
    )
    def proposal(source: Literal["detected", "tags"], doc_id: str = DocId) -> dict:
        """The elements and artifacts the review started from: `detected` (the layout model)
        or, for an already-tagged original, `tags` (its own structure tree, with text it leaves
        out added from the layout model and flagged), plus `notes` on what could not be carried
        over. Swap them into the reviewed document with `elements_from` set to the source."""
        ready(doc_id)
        found = store.read_json(doc_id, f"proposal_{source}.json")
        if found is None:
            raise HTTPException(404, f"no {source} proposal for this document")
        return found

    @app.post(
        "/api/documents/{doc_id}/formula",
        summary="Suggest LaTeX for a box",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "required": ["page", "bbox"],
                            "properties": {
                                "reader": {
                                    "type": "string",
                                    "enum": ["local", "ai"],
                                    "default": "local",
                                    "description": "local: the formula model on this "
                                    "computer; ai: the AI provider turned on in settings",
                                },
                                "page": {"type": "integer", "minimum": 1},
                                "bbox": {
                                    "type": "array",
                                    "items": {"type": "number"},
                                    "minItems": 4,
                                    "maxItems": 4,
                                    "description": "[x0, y0, x1, y1] in PDF points, "
                                    "origin bottom-left",
                                },
                            },
                        }
                    }
                },
            }
        },
    )
    async def formula(request: Request, doc_id: str = DocId) -> dict:
        """A LaTeX suggestion for the box (the reviewer accepts, edits or rejects it).

        With `reader` `local` (the default) the model runs here; only the model itself is ever
        downloaded (once, on first use). With `ai` the crop of the box, and only that, is sent to
        the provider turned on in settings; 409 when none is, 502 when the provider can't be used
        (key refused, unknown model, no network).
        """
        doc = ready(doc_id)
        try:
            body = await request.json()
        except ValueError as e:
            raise HTTPException(400, "body is not JSON") from e
        page = body.get("page") if isinstance(body, dict) else None
        bbox = body.get("bbox") if isinstance(body, dict) else None
        if not isinstance(page, int) or not 1 <= page <= (doc.pages or 0):
            raise HTTPException(422, "page is not in the document")
        if not (
            isinstance(bbox, list)
            and len(bbox) == 4
            and all(isinstance(v, int | float) for v in bbox)
        ):
            raise HTTPException(422, "bbox must be [x0, y0, x1, y1]")
        reader = chosen_reader(body) or recognizer
        began = time.perf_counter()
        try:
            # The model holds a lock and takes seconds: keep it off the event loop.
            result = await asyncio.to_thread(
                suggest, reader, store.original(doc_id), page, bbox
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except ProviderError as e:
            raise HTTPException(502, str(e)) from e
        except Exception as e:  # the model could not run (download, memory): say why
            log.exception("%s: formula suggestion on page %d failed", doc_id, page)
            raise HTTPException(
                503, f"formula recognition failed: {type(e).__name__}: {e}"[:500]
            ) from e
        log.info(  # never the LaTeX: it is document content
            "%s: formula suggested on page %d by %s in %.1f s",
            doc_id,
            page,
            result.model,
            time.perf_counter() - began,
        )
        png = base64.b64encode(result.image_png).decode("ascii")
        return {
            "latex": result.latex,
            "model": result.model,
            "image": f"data:image/png;base64,{png}",
        }

    @app.post(
        "/api/documents/{doc_id}/alt-text",
        summary="Suggest alt text for a figure",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "required": ["page", "bbox"],
                            "properties": {
                                "page": {"type": "integer", "minimum": 1},
                                "bbox": {
                                    "type": "array",
                                    "items": {"type": "number"},
                                    "minItems": 4,
                                    "maxItems": 4,
                                    "description": "[x0, y0, x1, y1] in PDF points, "
                                    "origin bottom-left",
                                },
                                "context": {
                                    "type": "string",
                                    "maxLength": 2000,
                                    "description": "text printed next to the figure "
                                    "(usually its caption), sent with the crop",
                                },
                            },
                        }
                    }
                },
            }
        },
    )
    async def alt_text(request: Request, doc_id: str = DocId) -> dict:
        """Alt text suggested by the AI provider turned on in settings, for the reviewer to
        accept, edit or discard. The crop of the box and `context` are sent to the provider,
        nothing else. `details` is a chart's longer description ("" for other figures);
        `decorative` is true when the model thinks the figure conveys nothing. 409 when no
        provider is on, 422 when the model could not describe it, 502 when the provider can't be
        used (key refused, unknown model, no network).
        """
        doc = ready(doc_id)
        body = await json_body(request)
        if not isinstance(body, dict):
            raise HTTPException(422, "body must be an object")
        page, bbox, context = (
            body.get("page"),
            body.get("bbox"),
            body.get("context", ""),
        )
        if not isinstance(page, int) or not 1 <= page <= (doc.pages or 0):
            raise HTTPException(422, "page is not in the document")
        if not (
            isinstance(bbox, list)
            and len(bbox) == 4
            and all(isinstance(v, int | float) for v in bbox)
        ):
            raise HTTPException(422, "bbox must be [x0, y0, x1, y1]")
        if not isinstance(context, str) or len(context) > 2000:
            raise HTTPException(422, "context must be text of at most 2000 characters")
        reader = ai.reader()
        if reader is None:
            raise HTTPException(409, "no AI provider is turned on (Settings)")

        def run():
            image = crop(store.original(doc_id), page, bbox)
            return image, reader.describe(image, context)

        began = time.perf_counter()
        try:
            image, found = await asyncio.to_thread(run)
        except ProviderError as e:
            raise HTTPException(502, str(e)) from e
        except ValueError as e:  # a bad box, or the model could not describe this one
            raise HTTPException(422, str(e)) from e
        log.info(  # never the text: it is document content
            "%s: alt text suggested on page %d by %s in %.1f s",
            doc_id,
            page,
            reader.name,
            time.perf_counter() - began,
        )
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        png = base64.b64encode(buf.getvalue()).decode("ascii")
        return {
            "alt": found.alt,
            "details": found.details,
            "decorative": found.decorative,
            "model": reader.name,
            "image": f"data:image/png;base64,{png}",
        }

    @app.post(
        "/api/documents/{doc_id}/formulas",
        status_code=202,
        summary="Read many formulas with the model",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "required": ["boxes"],
                            "properties": {
                                "reader": {
                                    "type": "string",
                                    "enum": ["local", "ai"],
                                    "default": "local",
                                    "description": "local: the formula model on this "
                                    "computer; ai: the AI provider turned on in settings",
                                },
                                "boxes": {
                                    "type": "array",
                                    "maxItems": 20000,
                                    "items": {
                                        "type": "object",
                                        "required": ["page", "bbox"],
                                        "properties": {
                                            "page": {"type": "integer", "minimum": 1},
                                            "bbox": {
                                                "type": "array",
                                                "items": {"type": "number"},
                                                "minItems": 4,
                                                "maxItems": 4,
                                            },
                                        },
                                    },
                                },
                            },
                        }
                    }
                },
            }
        },
    )
    async def read_formulas(request: Request, doc_id: str = DocId) -> dict:
        """Start one background pass of the formula model over the boxes, in order. Results
        are model readings, not checked by anyone: whoever applies them must say so. 409 while
        a pass is running for this document. `reader` `ai` sends each box's crop to the AI
        provider turned on in settings (409 when none is), several at a time."""
        doc = ready(doc_id)
        try:
            body = await request.json()
        except ValueError as e:
            raise HTTPException(400, "body is not JSON") from e
        boxes, problem = valid_boxes(body, doc.pages or 0)
        if problem:
            raise HTTPException(422, problem)
        try:
            return reads.start(doc_id, boxes, chosen_reader(body))
        except Busy as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/documents/{doc_id}/formulas", summary="Progress of the formula pass")
    def formula_pass(doc_id: str = DocId, since: int = 0) -> dict:
        """State (`running`, `done`, `cancelled`, `failed`, or `stopped` when the server
        stopped during the pass), counts, and the results from position `since` on:
        `{page, bbox, latex}` or `{page, bbox, error}`, in the order the boxes were sent."""
        ready(doc_id)
        found = reads.status(doc_id, max(since, 0))
        if found is None:
            raise HTTPException(404, "no formulas have been read for this document")
        return found

    @app.delete("/api/documents/{doc_id}/formulas", summary="Stop the formula pass")
    def stop_formula_pass(doc_id: str = DocId) -> dict:
        """Stop after the formula being read; what was read is kept."""
        ready(doc_id)
        found = reads.cancel(doc_id)
        if found is None:
            raise HTTPException(404, "no formulas have been read for this document")
        return found

    @app.get("/api/documents/{doc_id}/refresh", summary="Are the proposals out of date")
    def refresh_check(doc_id: str = DocId) -> dict:
        """`{outdated, reasons, edits}`: whether this document's proposals were made by an
        older version and a refresh would change them, and how many saved edit lines a refresh
        would replace."""
        ready(doc_id)
        return proposals_refresh.check(store, doc_id)

    @app.post("/api/documents/{doc_id}/refresh", summary="Refresh the proposals")
    async def refresh_proposals(request: Request, doc_id: str = DocId) -> dict:
        """Rebuilds the proposals and the review from the stored layout result and the page's
        text layer, without detecting the layout again. Keeps the title and language. It
        replaces the review: when edits were saved, send `{"replace_review": true}` (409
        otherwise). 409 while an export runs."""
        doc = ready(doc_id)
        if doc.export_status == "exporting":
            raise HTTPException(409, "an export is running")
        body = await json_body(request) if await request.body() else {}
        found = proposals_refresh.check(store, doc_id)
        if found["edits"] and not (
            isinstance(body, dict) and body.get("replace_review") is True
        ):
            raise HTTPException(
                409,
                f"the review has {found['edits']} saved edits; a refresh replaces them "
                '(send {"replace_review": true})',
            )
        return await asyncio.to_thread(
            proposals_refresh.refresh, store, doc_id, worker.default_lang
        )

    @app.post(
        "/api/documents/{doc_id}/export", status_code=202, summary="Start an export"
    )
    def start_export(doc_id: str = DocId) -> dict:
        """Tags the original with the saved review, finalizes it and runs the machine checks, in
        the background. Follow `export_status` until `exported` or `export_failed`; the
        document's `export_result` then holds the checks."""
        doc = ready(doc_id)
        if doc.export_status == "exporting":
            raise HTTPException(409, "an export is already running")
        store.update(doc_id, export_status="exporting", export_result=None)
        log.info("%s: export started", doc_id)
        exporter.submit(run_export, store, doc_id)
        return view(store.get(doc_id))

    def exported_pdf(doc: Document) -> Path:
        path = store.folder(doc.id) / "export" / "final.pdf"
        if doc.export_status != "exported" or not path.exists():
            raise HTTPException(409, "no export yet")
        return path

    @app.get("/api/documents/{doc_id}/export.pdf", summary="The tagged PDF")
    def exported(doc_id: str = DocId) -> FileResponse:
        doc = doc_or_404(doc_id)
        return FileResponse(
            exported_pdf(doc),
            media_type="application/pdf",
            filename=f"{Path(doc.name).stem}-tagged.pdf",
        )

    checks_lock = threading.Lock()

    def current_checks(doc_id: str) -> dict:
        return checks_view(
            store.read_json(doc_id, "checks.json"),
            store.version(doc_id, "reviewed.json"),
        )

    @app.get("/api/documents/{doc_id}/checks", summary="Checks by a person")
    def get_checks(doc_id: str = DocId) -> dict:
        """What software can't judge: `checks`, each with `key`, `title`, `about`, `result` (`ok`,
        `problem`, `na`, or null while nobody checked), `note`, `at` (Unix time) and `outdated`
        (recorded before the review last changed), and the `reviewer`'s name. They go into the
        report. They are kept apart from the review: recording one doesn't clear the export."""
        ready(doc_id)
        return current_checks(doc_id)

    @app.put("/api/documents/{doc_id}/checks", summary="Name the reviewer")
    async def put_reviewer(request: Request, doc_id: str = DocId) -> dict:
        """`{"reviewer": "..."}`, at most 200 characters; empty for no name."""
        ready(doc_id)
        body = await json_body(request)
        name = body.get("reviewer") if isinstance(body, dict) else None
        if not isinstance(name, str) or len(name) > MAX_REVIEWER:
            raise HTTPException(
                422, f"reviewer must be text of at most {MAX_REVIEWER} characters"
            )
        with checks_lock:
            stored = store.read_json(doc_id, "checks.json") or {}
            stored["reviewer"] = " ".join(name.split())
            store.write_json(doc_id, "checks.json", stored)
        return current_checks(doc_id)

    @app.put("/api/documents/{doc_id}/checks/{key}", summary="Record a check")
    async def put_check(request: Request, key: str, doc_id: str = DocId) -> dict:
        """`{"result": "ok" | "problem" | "na" | null, "note": "..."}`, dated now and tied to the
        review as it is saved now. null takes the check back."""
        ready(doc_id)
        if key not in CHECK_KEYS:
            raise HTTPException(404, "no such check")
        body = await json_body(request)
        if why := check_problem(body):
            raise HTTPException(422, why)
        with checks_lock:
            stored = store.read_json(doc_id, "checks.json") or {}
            done = stored.setdefault("checks", {})
            if body.get("result") is None:
                done.pop(key, None)
            else:
                done[key] = {
                    "result": body["result"],
                    "note": body.get("note", "").strip(),
                    "at": time.time(),
                    "version": store.version(doc_id, "reviewed.json"),
                }
            store.write_json(doc_id, "checks.json", stored)
        return current_checks(doc_id)

    def report_page(doc: Document, path: Path) -> str:
        fonts_found = store.read_json(doc.id, "fonts.json") or {}
        return build_report(
            ReportData(
                name=doc.name,
                pages=doc.pages or 0,
                exported_at=path.stat().st_mtime,
                sha256=sha256(path),
                tool=tool_name(),
                reviewed=store.read_json(doc.id, "reviewed.json"),
                result=doc.export_result or {},
                checks=current_checks(doc.id),
                font_rules=tuple(fonts_found.get("expected_rules") or ()),
            )
        )

    @app.get("/api/exports.zip", summary="Many tagged PDFs with their reports")
    def exports_zip(ids: str) -> StreamingResponse:
        """One ZIP file with the tagged PDF and the accessibility report of each document in
        `ids`, separated by commas (at most 200). 409 when one of them has no export: nothing is
        left out without a word."""
        wanted = list(dict.fromkeys(x for x in ids.split(",") if x))
        if not wanted or len(wanted) > MAX_ZIP:
            raise HTTPException(422, f"ids must name 1 to {MAX_ZIP} documents")
        docs = [doc_or_404(x) for x in wanted]
        paths = [exported_pdf(d) for d in docs]
        # Closed, and with that deleted, when it has been sent or the browser has gone.
        file = tempfile.TemporaryFile()  # noqa: SIM115
        try:
            names = distinct_names([d.name for d in docs])
            with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
                for doc, path, name in zip(docs, paths, names, strict=True):
                    # A PDF is compressed already.
                    z.write(path, f"{name}-tagged.pdf", zipfile.ZIP_STORED)
                    z.writestr(
                        f"{name}-accessibility-report.html", report_page(doc, path)
                    )
            size = file.tell()
            file.seek(0)
        except BaseException:
            file.close()
            raise

        def parts():
            with file:
                while part := file.read(1024 * 1024):
                    yield part

        today = time.strftime("%Y-%m-%d")
        return StreamingResponse(
            parts(),
            media_type="application/zip",
            headers={
                "Content-Length": str(size),
                "Content-Disposition": f'attachment; filename="tagged-pdfs-{today}.zip"',
            },
        )

    @app.get(
        "/api/documents/{doc_id}/report.html",
        summary="The accessibility report",
        response_class=HTMLResponse,
    )
    def report(doc_id: str = DocId) -> HTMLResponse:
        """One HTML file about the last export: what was done, the machine checks, the checks by a
        person and what is still open. A record, not a statement of conformance. 409 before the
        first export."""
        doc = doc_or_404(doc_id)
        page = report_page(doc, exported_pdf(doc))
        name = quote(f"{Path(doc.name).stem}-accessibility-report.html")
        return HTMLResponse(
            page,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
        )

    if static_dir is not None and (static_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    else:

        @app.get("/", include_in_schema=False)
        def placeholder() -> HTMLResponse:
            return HTMLResponse(PLACEHOLDER)

    return app


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("pdf-accessibility-review")
    except PackageNotFoundError:
        return "unknown"


MAX_ZIP = 200  # documents in one ZIP file: their IDs are in the address
_NOT_IN_A_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def distinct_names(names: list[str]) -> list[str]:
    """File names without their ending that any system can unpack side by side: two uploads can
    have the same name, and "A.pdf" and "a.pdf" are one file on Windows and macOS."""
    out: list[str] = []
    taken: set[str] = set()
    for name in names:
        base = re.split(r"[\\/]", name)[-1]  # the same on every system, unlike Path
        stem = _NOT_IN_A_NAME.sub("_", base.rpartition(".")[0] or base).strip(" .")
        stem = stem or "document"
        unique, n = stem, 1
        while unique.casefold() in taken:
            n += 1
            unique = f"{stem} ({n})"
        taken.add(unique.casefold())
        out.append(unique)
    return out


def validate_reviewed(body: object, pages: int) -> list[str]:
    """Shape checks on a saved reviewed document; the writer reports anything subtler."""
    if not isinstance(body, dict):
        return ["the reviewed document must be a JSON object"]
    problems = []
    for key, kind in (
        ("elements", list),
        ("artifacts", list),
        ("title", str),
        ("lang", str),
    ):
        if not isinstance(body.get(key), kind):
            problems.append(f"'{key}' must be a {kind.__name__}")
    if isinstance(body.get("lang"), str) and not valid_lang(body["lang"]):
        problems.append(
            f"'lang' must be a language tag such as en-US or de-DE, not {body['lang']!r}"
        )
    if "recognised" in body and (why := lines_problem(body["recognised"], pages)):
        problems.append(why)
    if body.get("tags_choice") not in (None, *TAGS_CHOICES):
        problems.append(
            f"'tags_choice' must be one of {', '.join(TAGS_CHOICES)}, or null"
        )
    if body.get("bookmarks") not in (None, *BOOKMARK_CHOICES):
        problems.append(
            f"'bookmarks' must be one of {', '.join(BOOKMARK_CHOICES)}, or null"
        )
    if body.get("links") is not None and (why := links_problem(body["links"], pages)):
        problems.append(why)
    if body.get("fields") is not None and (
        why := fields_problem(body["fields"], pages)
    ):
        problems.append(why)
    if isinstance(body.get("elements"), list) and (
        why := element_fields_problem(body["elements"])
    ):
        problems.append(why)
    if body.get("formulas_choice") not in (None, *FORMULA_CHOICES):
        problems.append(
            f"'formulas_choice' must be one of {', '.join(FORMULA_CHOICES)}, or null"
        )
    left_out = body.get("formulas_left_out", 0)
    if not isinstance(left_out, int) or isinstance(left_out, bool) or left_out < 0:
        problems.append("'formulas_left_out' must be a count (0 or more)")
    if body.get("elements_from", "detected") not in ELEMENT_SOURCES:
        problems.append(f"'elements_from' must be one of {', '.join(ELEMENT_SOURCES)}")
    if body.get("lang_from", "set") not in LANG_SOURCES:
        problems.append(f"'lang_from' must be one of {', '.join(LANG_SOURCES)}")
    characters = body.get("characters", [])
    if not isinstance(characters, list):
        problems.append("'characters' must be a list")
        characters = []
    seen: set[tuple[str, int]] = set()
    for i, c in enumerate(characters):
        code = c.get("code") if isinstance(c, dict) else None
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("font"), str)
            or not isinstance(code, int)
            or isinstance(code, bool)
            or code < 0
        ):
            problems.append(
                f"character {nr(i)} must be an object with a font name and a code (0 or more)"
            )
            continue
        why = text_problem(c.get("text"))
        if why:
            problems.append(f"character {nr(i)}: {why}")
        if (c["font"], code) in seen:
            problems.append(
                f"character {nr(i)}: {c['font']} code {code} is given twice"
            )
        seen.add((c["font"], code))
    elements = body.get("elements")
    for i, e in enumerate(elements if isinstance(elements, list) else []):
        if not isinstance(e, dict):
            problems.append(f"element {nr(i)} is not an object")
            continue
        known = isinstance(e.get("type"), str) and e["type"] in ELEMENT_TYPES
        if not known:
            problems.append(f"element {nr(i)}: unknown type {e.get('type')!r}")
        page = e.get("page")
        if not isinstance(page, int) or not 1 <= page <= pages:
            problems.append(f"element {nr(i)}: page {page!r} is not in 1..{pages}")
        bbox = e.get("bbox")
        if not (
            isinstance(bbox, list)
            and len(bbox) == 4
            and all(isinstance(v, int | float) for v in bbox)
            and bbox[0] <= bbox[2]
            and bbox[1] <= bbox[3]
        ):
            problems.append(
                f"element {nr(i)}: bbox must be [x0, y0, x1, y1] with x0<=x1, y0<=y1"
            )
        if "confirmed" in e and not isinstance(e["confirmed"], bool):
            problems.append(f"element {nr(i)}: confirmed must be true or false")
        if "latex" in e and not (
            isinstance(e["latex"], str) and len(e["latex"]) <= MAX_LATEX
        ):
            problems.append(
                f"element {nr(i)}: latex must be text of at most {MAX_LATEX} characters"
            )
        for cell in e.get("cells") or [] if isinstance(e.get("cells"), list) else []:
            text = cell.get("header_text") if isinstance(cell, dict) else None
            if text is not None and not (
                isinstance(text, str) and len(text) <= MAX_HEADER_TEXT
            ):
                problems.append(
                    f"element {nr(i)}: a cell's header_text must be text of at most "
                    f"{MAX_HEADER_TEXT} characters"
                )
                break
        items = e.get("items")
        if e.get("type") == "L" and isinstance(items, list):
            why = (
                "items must be objects"
                if not all(isinstance(it, dict) for it in items)
                else level_problem(items, e.get("continues") is True)
            )
            if why:
                problems.append(f"element {nr(i)}: list levels: {why}")
        if known and (
            why := in_item_problem(elements, i) or role_problem(e) or lang_problem(e)
        ):
            problems.append(f"element {nr(i)}: {why}")
    return problems[:50]


def run_export(store: Store, doc_id: str) -> None:
    """Writer + finalize + checks for the saved reviewed document. Recorded, never raised."""
    from pdf_accessibility_review.export import export

    work = store.folder(doc_id) / "export"
    began = time.perf_counter()
    try:
        shutil.rmtree(work, ignore_errors=True)
        reviewed = store.read_json(doc_id, "reviewed.json")
        # Not the saved path: the data folder may have moved since.
        reviewed["source"] = str(store.original(doc_id).resolve())
        result = export(
            reviewed,
            work / "final.pdf",
            check=True,
            workdir=work,
        )
        store.update(
            doc_id,
            export_status="exported",
            export_result={
                # "machine checks passed" is never "compliant"; the reviewer attests the rest.
                "machine_checks_passed": not result.ua1_failed
                and not result.fidelity_problems,
                "ua1_failed": result.ua1_failed,
                "fidelity_problems": result.fidelity_problems,
                "fidelity_notes": result.fidelity_notes,
                "writer_warnings": result.writer.warnings,
                "text_left_as_artifact": result.writer.text_left_as_artifact,
                "merged": result.finalize.merged,
                "review": result.review
                or None,  # none when the existing tags were kept
                "attestation_embedded": result.finalize.attestation_written,
                "xmp_schemas_described": result.finalize.xmp_schemas_described,
                "characters_mapped": result.finalize.characters_mapped,
                "characters_skipped": result.finalize.characters_skipped,
                "actualtext_restored": result.finalize.actualtext_restored,
                "actualtext_skipped": result.finalize.actualtext_skipped,
                "header_texts_written": result.finalize.header_texts_written,
                "header_texts_skipped": result.finalize.header_texts_skipped,
                "blocks_in_items": result.finalize.blocks_in_items,
                "blocks_in_items_skipped": result.finalize.blocks_in_items_skipped,
                "lists_nested": result.finalize.lists_nested,
                "lists_nested_skipped": result.finalize.lists_nested_skipped,
                "headers_linked": result.finalize.headers_linked,
                "semantic_tags": result.finalize.semantic_tags,
                "semantic_tags_skipped": result.finalize.semantic_tags_skipped,
                "languages": result.finalize.languages,
                "languages_skipped": result.finalize.languages_skipped,
                "bookmarks": result.finalize.bookmarks,
                "links": result.finalize.links,
                "links_skipped": result.finalize.links_skipped,
                "fields": result.finalize.fields,
                "fields_skipped": result.finalize.fields_skipped,
                "fields_unchecked": result.finalize.fields_unchecked,
                "report": result.summary(),
            },
        )
        log.info(
            "%s: exported in %.1f s: machine checks %s; PDF/UA-1 rules failed: %s; "
            "%d fidelity problems, %d writer warnings, attestation %s",
            doc_id,
            time.perf_counter() - began,
            "passed"
            if not result.ua1_failed and not result.fidelity_problems
            else "failed",
            ", ".join(sorted(result.ua1_failed)) or "none",
            len(result.fidelity_problems),
            len(result.writer.warnings),
            "embedded" if result.finalize.attestation_written else "not embedded",
        )
    except Exception as exc:  # logged and recorded for the UI
        log.exception("%s: export failed", doc_id)
        store.update(
            doc_id,
            export_status="export_failed",
            export_result={
                "error": without_folder(f"{type(exc).__name__}: {exc}", work.parent)[
                    :1000
                ]
            },
        )


def _authorised(request: Request, token: str) -> bool:
    given = request.cookies.get(COOKIE)
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        given = auth[len("Bearer ") :]
    # As bytes: compare_digest refuses text that isn't ASCII.
    return given is not None and secrets.compare_digest(given.encode(), token.encode())


def _plain(status: int, message: str) -> Response:
    return _secure(JSONResponse({"detail": message}, status_code=status))


def _secure(resp: Response) -> Response:
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if "cache-control" not in resp.headers:
        resp.headers["Cache-Control"] = "no-store"
    return resp
