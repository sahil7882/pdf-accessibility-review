"""The local API: access checks, processing, saving reviews, events, export, deletion.

The worker runs in a thread with a stand-in detector, so these tests need neither Docling nor
veraPDF; the export test runs only where the Java writer and veraPDF are installed."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pdf_accessibility_review.server import worker as worker_mod
from pdf_accessibility_review.server.app import COOKIE, create_app, validate_reviewed
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.server.worker import Worker

TOKEN = "test-token"
HOST = "testserver"


def make_pdf(path: Path) -> bytes:
    from reportlab.pdfgen import canvas

    ttf = next(
        (
            f
            for f in (
                Path("C:/Windows/Fonts/arial.ttf"),
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            )
            if f.exists()
        ),
        None,
    )
    font = "Helvetica"
    if ttf:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        pdfmetrics.registerFont(TTFont("Body", str(ttf)))
        font = "Body"
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont(font, 20)
    c.drawString(72, 700, "Annual Report")
    c.setFont(font, 11)
    c.drawString(72, 660, "This paragraph explains the purpose of the report.")
    c.showPage()
    c.save()
    return path.read_bytes()


def fake_detect(pdf: Path) -> dict:
    return {
        "source": str(pdf),
        "pages": [{"page": 1, "width": 612.0, "height": 792.0}],
        "blocks": [
            {"order": 0, "type": "title", "page": 1, "bbox": [70, 695, 260, 718],
             "text": "Annual Report", "level": 1, "artifact": False},
            {"order": 1, "type": "text", "page": 1, "bbox": [70, 655, 400, 672],
             "text": "This paragraph explains the purpose of the report.", "artifact": False},
        ],
    }  # fmt: skip


class FakeRecognizer:
    """Stands in for TexTeller: records what it was shown, answers with model-style LaTeX."""

    name = "Fake"

    def __init__(self) -> None:
        self.images = []
        self.fail = False
        self.delay = 0.0  # seconds per formula, to catch a pass while it runs

    def __call__(self, image):
        if self.fail:
            raise RuntimeError("model download failed")
        time.sleep(self.delay)
        self.images.append(image)
        return r"\[a^{2}+b^{2}=c^{2}\qquad\qquad(1.2)\]"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker_mod,
        "_original_checks",
        lambda pdf: ({"available": False, "reason": "test"}, None),
    )
    store = Store(tmp_path / "data")
    detect = {"fn": fake_detect}
    app = create_app(
        store,
        TOKEN,
        {HOST},
        Worker(store, detect=lambda p: detect["fn"](p)),
        recognizer=FakeRecognizer(),
    )
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        yield client, store, detect, tmp_path


def wait_for(client, doc_id, done, timeout=60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        doc = client.get(f"/api/documents/{doc_id}").json()
        if done(doc):
            return doc
        time.sleep(0.05)
    raise AssertionError(f"timed out: {doc}")


def upload(client, tmp_path) -> dict:
    data = make_pdf(tmp_path / "report.pdf")
    r = client.post(
        "/api/documents", files={"file": ("report.pdf", data, "application/pdf")}
    )
    assert r.status_code == 201, r.text
    return r.json()


# --- access ---------------------------------------------------------------------------------


def test_requests_without_the_token_are_refused(setup):
    client, *_ = setup
    assert client.get("/api/health", headers={"Authorization": ""}).status_code == 401
    assert (
        client.get("/api/health", headers={"Authorization": "Bearer nope"}).status_code
        == 401
    )
    assert client.get("/api/health").json() == {"ok": True}


def test_token_link_sets_a_strict_httponly_cookie(setup):
    client, *_ = setup
    bare = TestClient(client.app)
    assert bare.get("/?token=wrong", follow_redirects=False).status_code == 401
    r = bare.get(f"/?token={TOKEN}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert bare.get("/api/health").status_code == 200  # the cookie now authorises


def test_foreign_host_and_origin_are_refused(setup):
    client, *_ = setup
    # DNS rebinding: a page on evil.example resolves to 127.0.0.1 but sends its own Host.
    assert (
        client.get("/api/health", headers={"Host": "evil.example"}).status_code == 421
    )
    r = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert (
        client.get("/api/health", headers={"Origin": f"http://{HOST}"}).status_code
        == 200
    )


def test_security_headers(setup):
    client, *_ = setup
    h = client.get("/api/health").headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-content-type-options"] == "nosniff" and h["cache-control"] == "no-store"


# --- processing -----------------------------------------------------------------------------


def test_upload_is_processed_into_a_reviewable_document(setup):
    client, store, _, tmp_path = setup
    doc = upload(client, tmp_path)
    assert doc["status"] == "queued" and doc["name"] == "report.pdf"
    doc = wait_for(client, doc["id"], lambda d: d["status"] in ("ready", "failed"))
    assert doc["status"] == "ready" and doc["pages"] == 1, doc
    reviewed = client.get(f"/api/documents/{doc['id']}/reviewed").json()
    assert [e["type"] for e in reviewed["elements"]] == ["H", "P"]
    assert reviewed["title"] == "Annual Report"
    assert (reviewed["lang"], reviewed["lang_from"]) == ("en-US", "default")
    assert "tags_choice" not in reviewed  # nothing to decide for an untagged original
    tags = client.get(f"/api/documents/{doc['id']}/existing-tags").json()
    assert tags["tagged"] is False and tags["ua1_failed"] is None
    links = client.get(f"/api/documents/{doc['id']}/links").json()
    assert links == {"links": [], "plain": []}
    fields = client.get(f"/api/documents/{doc['id']}/fields").json()
    assert fields == {"fields": [], "signed": 0, "xfa": None}
    marks = client.get(f"/api/documents/{doc['id']}/bookmarks").json()
    assert marks == {"original": 0, "pages": 1}
    assert Path(reviewed["source"]) == store.original(doc["id"]).resolve()
    assert client.get(f"/api/documents/{doc['id']}/fonts").json()["available"] is False
    pdf = client.get(f"/api/documents/{doc['id']}/original.pdf")
    assert pdf.content.startswith(b"%PDF-")
    assert [d["id"] for d in client.get("/api/documents").json()] == [doc["id"]]


def test_not_a_pdf_is_refused(setup):
    client, *_ = setup
    r = client.post(
        "/api/documents", files={"file": ("x.pdf", b"hello", "application/pdf")}
    )
    assert r.status_code == 415


def test_a_failing_detector_is_recorded_not_raised(setup):
    client, _, detect, tmp_path = setup

    def boom(pdf):
        raise RuntimeError("model crashed")

    detect["fn"] = boom
    doc = upload(client, tmp_path)
    doc = wait_for(client, doc["id"], lambda d: d["status"] in ("ready", "failed"))
    assert (
        doc["status"] == "failed"
        and "detecting: RuntimeError: model crashed" in doc["error"]
    )
    assert client.get(f"/api/documents/{doc['id']}/reviewed").status_code == 409


def test_the_log_names_documents_by_id_and_keeps_tracebacks(setup, caplog):
    """A failure is logged with its traceback; file names, page text and LaTeX never are."""
    client, _, detect, tmp_path = setup
    caplog.set_level(logging.INFO)

    def boom(pdf):
        raise RuntimeError("model crashed")

    detect["fn"] = boom
    data = make_pdf(tmp_path / "x.pdf")
    name = "grades-of-student-jane.pdf"
    r = client.post("/api/documents", files={"file": (name, data, "application/pdf")})
    failed = wait_for(client, r.json()["id"], lambda d: d["status"] == "failed")
    crash = next(
        rec for rec in caplog.records if "failed while detecting" in rec.getMessage()
    )
    assert failed["id"] in crash.getMessage() and crash.exc_info is not None

    detect["fn"] = fake_detect
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}"
    assert (
        client.post(
            f"{url}/formula", json={"page": 1, "bbox": [70, 695, 260, 718]}
        ).status_code
        == 200
    )
    reviewed = client.get(f"{url}/reviewed").json()
    assert client.put(f"{url}/reviewed", json=reviewed).status_code == 200
    client.app.state.recognizer.fail = True
    client.post(f"{url}/formula", json={"page": 1, "bbox": [70, 695, 260, 718]})

    text = "\n".join(
        logging.Formatter("%(message)s").format(rec) for rec in caplog.records
    )
    for expected in (
        f"{failed['id']}: uploaded",
        f"{doc['id']}: processing 1 pages",
        f"{doc['id']}: detected 2 blocks",
        f"{doc['id']}: ready in",
        f"{doc['id']}: formula suggested on page 1 by Fake",
        f"{doc['id']}: review saved, 2 elements",
        f"{doc['id']}: formula suggestion on page 1 failed",
        "RuntimeError: model download failed",
    ):
        assert expected in text, expected
    for secret in (name, "grades-of-student", "Annual Report", "a^{2}", TOKEN):
        assert secret not in text, secret


def test_unknown_or_malformed_ids(setup):
    client, *_ = setup
    assert client.get("/api/documents/" + "0" * 32).status_code == 404
    assert client.get("/api/documents/..%2F..%2Fetc").status_code in (404, 422)


def test_events_stream_until_ready(setup):
    client, _, _, tmp_path = setup
    doc = upload(client, tmp_path)
    seen = []
    with client.stream("GET", f"/api/documents/{doc['id']}/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("data: "):
                seen.append(json.loads(line[6:])["status"])
    assert seen[-1] == "ready"


def test_interrupted_documents_are_queued_again_at_start(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker_mod, "_original_checks", lambda pdf: ({"available": False}, None)
    )
    store = Store(tmp_path / "data")
    doc = store.create("a.pdf", make_pdf(tmp_path / "a.pdf"))
    store.update(doc.id, status="detecting")  # the previous run stopped mid-way
    app = create_app(store, TOKEN, {HOST}, Worker(store, detect=fake_detect))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        assert wait_for(client, doc.id, lambda d: d["status"] == "ready")


def test_the_server_default_language_is_a_default_the_reviewer_checks(
    tmp_path, monkeypatch
):
    import pikepdf

    monkeypatch.setattr(
        worker_mod, "_original_checks", lambda pdf: ({"available": False}, None)
    )
    store = Store(tmp_path / "data")
    plain = store.create("a.pdf", make_pdf(tmp_path / "a.pdf"))
    with pikepdf.open(tmp_path / "a.pdf") as pdf:
        pdf.Root.Lang = pikepdf.String("fr-FR")
        pdf.save(tmp_path / "fr.pdf")
    french = store.create("fr.pdf", (tmp_path / "fr.pdf").read_bytes())
    worker = Worker(store, detect=fake_detect, default_lang="de-DE")
    app = create_app(store, TOKEN, {HOST}, worker)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        langs = []  # both are queued, so the worker picks them up at start
        for doc in (plain, french):
            wait_for(client, doc.id, lambda d: d["status"] == "ready")
            r = client.get(f"/api/documents/{doc.id}/reviewed").json()
            langs.append((r["lang"], r["lang_from"]))
    assert langs == [("de-DE", "default"), ("fr-FR", "pdf")]


# --- saving the review ----------------------------------------------------------------------


def test_saving_a_review_validates_it_and_keeps_the_server_source(setup):
    client, store, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}/reviewed"
    reviewed = client.get(url).json()

    bad = dict(reviewed, elements=[{"type": "Blink", "page": 9, "bbox": [5, 5, 1, 1]}])
    r = client.put(url, json=bad)
    assert r.status_code == 422
    problems = r.json()["detail"]["problems"]
    assert any("unknown type" in p for p in problems)
    assert any("page 9" in p for p in problems) and any("bbox" in p for p in problems)

    reviewed["elements"][0]["level"] = 1
    reviewed["title"] = "Annual Report 2026"
    reviewed["source"] = (
        "C:/somewhere/else.pdf"  # a client can't point the writer elsewhere
    )
    assert client.put(url, json=reviewed).status_code == 200
    saved = client.get(url).json()
    assert saved["title"] == "Annual Report 2026"
    assert Path(saved["source"]) == store.original(doc["id"]).resolve()


def test_a_save_based_on_an_older_version_is_refused(setup):
    client, _, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}/reviewed"
    first = client.get(url)
    tag, reviewed = first.headers["etag"], first.json()

    def save(title, **headers):
        return client.put(url, json=dict(reviewed, title=title), headers=headers)

    one = save("Tab one", **{"If-Match": tag})
    assert one.status_code == 200 and one.headers["etag"] != tag
    two = save("Tab two", **{"If-Match": tag})  # made from the first version
    assert two.status_code == 412
    now = client.get(url)
    assert now.json()["title"] == "Tab one"
    assert now.headers["etag"] == one.headers["etag"]

    # The next save in the same tab uses the tag its last save returned.
    assert save("Tab one again", **{"If-Match": one.headers["etag"]}).status_code == 200
    # Without the header a save replaces what is there: scripts, or "keep my version".
    assert save("Forced").status_code == 200
    assert client.get(url).json()["title"] == "Forced"


def test_formula_suggestion_reads_the_box_on_this_computer(setup):
    import base64
    import io

    from PIL import Image

    client, _, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}/formula"
    recognizer = client.app.state.recognizer
    r = client.post(url, json={"page": 1, "bbox": [70, 695, 260, 718]})
    assert r.status_code == 200, r.text
    body = r.json()
    # cleaned: no display delimiters, no equation number
    assert body["latex"] == "a^{2}+b^{2}=c^{2}" and body["model"] == "Fake"
    assert body["image"].startswith("data:image/png;base64,")
    shown = Image.open(io.BytesIO(base64.b64decode(body["image"].split(",", 1)[1])))
    # the box plus 4 pt each side, at 3x
    assert shown.size == ((260 - 70 + 8) * 3, (718 - 695 + 8) * 3)
    assert recognizer.images[-1].size == shown.size

    for bad in (
        {"page": 2, "bbox": [70, 695, 260, 718]},
        {"page": 1, "bbox": [70, 695, 260]},
        {"page": 1, "bbox": [260, 695, 70, 718]},
        {"page": 1, "bbox": [700, 900, 800, 950]},
        {"bbox": [70, 695, 260, 718]},
    ):
        assert client.post(url, json=bad).status_code == 422, bad

    recognizer.fail = True
    r = client.post(url, json={"page": 1, "bbox": [70, 695, 260, 718]})
    assert r.status_code == 503 and "model download failed" in r.json()["detail"]


def _formula_pass(client, url, timeout=30) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        status = client.get(url).json()
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError(f"timed out: {status}")


def test_many_formulas_are_read_in_the_background(setup):
    client, store, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}/formulas"
    assert client.get(url).status_code == 404  # nothing read yet
    boxes = [
        {"page": 1, "bbox": [70, 695, 260, 718]},
        {"page": 1, "bbox": [700, 900, 800, 950]},  # off the page: an error, not a stop
        {"page": 1, "bbox": [70, 655, 400, 672]},
    ]
    r = client.post(url, json={"boxes": boxes})
    assert r.status_code == 202, r.text
    status = _formula_pass(client, url)
    assert (status["state"], status["total"], status["done"], status["failed"]) == (
        "done", 3, 3, 1,
    )  # fmt: skip
    first, bad, third = status["results"]
    assert first == {**boxes[0], "latex": "a^{2}+b^{2}=c^{2}"}
    assert "error" in bad and "latex" not in bad
    assert third["bbox"] == boxes[2]["bbox"]
    # only what came after a position, for polling
    assert [r["bbox"] for r in client.get(f"{url}?since=2").json()["results"]] == [
        boxes[2]["bbox"]
    ]
    saved = store.read_json(doc["id"], "formula_reads.json")
    assert saved["state"] == "done" and len(saved["results"]) == 3

    for bad_body in (
        {},
        {"boxes": []},
        {"boxes": [{"page": 2, "bbox": [0, 0, 1, 1]}]},
        {"boxes": [{"page": 1, "bbox": [0, 0, 1]}]},
    ):
        assert client.post(url, json=bad_body).status_code == 422, bad_body


def test_a_formula_pass_can_be_stopped_and_refuses_a_second_one(setup):
    client, _, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}/formulas"
    client.app.state.recognizer.delay = 0.2
    boxes = [{"page": 1, "bbox": [70, 695, 260, 718]}] * 50
    assert client.post(url, json={"boxes": boxes}).status_code == 202
    assert client.post(url, json={"boxes": boxes}).status_code == 409
    assert client.delete(url).status_code == 200
    status = _formula_pass(client, url)
    assert status["state"] == "cancelled" and 0 < status["done"] < 50
    assert client.post(url, json={"boxes": boxes[:1]}).status_code == 202  # a new pass


def test_a_formula_pass_reports_a_model_that_cannot_run(setup):
    client, _, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    url = f"/api/documents/{doc['id']}/formulas"
    client.app.state.recognizer.fail = True
    client.post(url, json={"boxes": [{"page": 1, "bbox": [70, 695, 260, 718]}]})
    status = _formula_pass(client, url)
    assert status["state"] == "failed" and "model download failed" in status["error"]


def test_validate_reviewed_shape():
    ok = {"title": "t", "lang": "en-US", "artifacts": [],
          "elements": [{"type": "P", "page": 1, "bbox": [0, 0, 10, 10]}]}  # fmt: skip
    assert validate_reviewed(ok, 1) == []
    assert validate_reviewed([], 1) == ["the reviewed document must be a JSON object"]
    assert "'title' must be a str" in validate_reviewed(dict(ok, title=None), 1)
    assert (
        validate_reviewed(dict(ok, formulas_choice="model", formulas_left_out=3), 1)
        == []
    )
    assert validate_reviewed(dict(ok, formulas_choice="all"), 1) == [
        "'formulas_choice' must be one of manual, model, leave_out, or null"
    ]
    assert validate_reviewed(dict(ok, bookmarks="headings"), 1) == []
    good = [{"page": 1, "index": 0, "text": "The form"}]
    assert validate_reviewed(dict(ok, links=good), 1) == []
    assert validate_reviewed(dict(ok, links=[{"page": 2}]), 1) == [
        "link #1: page 2 is not in 1..1"
    ]
    assert validate_reviewed(dict(ok, bookmarks="none"), 1) == [
        "'bookmarks' must be one of keep, headings, or null"
    ]
    assert validate_reviewed(dict(ok, formulas_left_out=-1), 1) == [
        "'formulas_left_out' must be a count (0 or more)"
    ]
    table = {"type": "Table", "page": 1, "bbox": [0, 0, 10, 10],
             "cells": [{"row": 0, "col": 0, "header": "column", "header_text": "Program"}]}  # fmt: skip
    assert validate_reviewed(dict(ok, elements=[table]), 1) == []
    table["cells"][0]["header_text"] = "x" * 201
    assert validate_reviewed(dict(ok, elements=[table]), 1) == [
        "element #1: a cell's header_text must be text of at most 200 characters"
    ]
    lst = {"type": "L", "page": 1, "bbox": [0, 0, 10, 10],
           "items": [{"bbox": [0, 0, 1, 1], "text": "a"},
                     {"bbox": [0, 0, 1, 1], "text": "b", "level": 1}]}  # fmt: skip
    assert validate_reviewed(dict(ok, elements=[lst]), 1) == []
    lst["items"][1]["level"] = 2
    assert validate_reviewed(dict(ok, elements=[lst]), 1) == [
        (
            "element #1: list levels: item 2 is more than one level deeper than the item "
            "before it"
        )
    ]
    lst["items"][1]["level"] = 1
    para = {"type": "P", "page": 1, "bbox": [0, 0, 10, 10], "in_item": True}
    assert validate_reviewed(dict(ok, elements=[lst, para]), 1) == []
    heading = {
        "type": "H",
        "page": 1,
        "bbox": [0, 0, 10, 10],
        "level": 2,
        "in_item": True,
    }
    assert validate_reviewed(dict(ok, elements=[lst, heading]), 1) == [
        "element #2: only a P or Table can be in a list item"
    ]
    given = [{"font": "ABCDEF+CMEX10", "code": 20, "text": "⎡"}]
    assert validate_reviewed(dict(ok, characters=given), 1) == []
    assert validate_reviewed(dict(ok, characters="x"), 1) == [
        "'characters' must be a list"
    ]
    assert validate_reviewed(dict(ok, characters=[{"font": "F", "code": -1}]), 1) == [
        "character #1 must be an object with a font name and a code (0 or more)"
    ]
    assert validate_reviewed(
        dict(ok, characters=[{"font": "F", "code": 1, "text": "a﻿"}]), 1
    ) == ["character #1: the text contains a character PDF/UA forbids in a Unicode map"]
    assert validate_reviewed(dict(ok, characters=given * 2), 1) == [
        "character #2: ABCDEF+CMEX10 code 20 is given twice"
    ]
    assert validate_reviewed(dict(ok, lang="de-DE", lang_from="set"), 1) == []
    assert validate_reviewed(dict(ok, lang="English"), 1) == [
        "'lang' must be a language tag such as en-US or de-DE, not 'English'"
    ]
    french = {"type": "P", "page": 1, "bbox": [0, 0, 9, 9], "lang": "fr"}
    assert validate_reviewed(dict(ok, elements=[french]), 1) == []
    assert validate_reviewed(dict(ok, elements=[{**french, "lang": "x y"}]), 1) == [
        "element #1: lang must be a language tag such as fr or de-DE, not 'x y'"
    ]
    assert validate_reviewed(dict(ok, lang_from="guess"), 1) == [
        "'lang_from' must be one of pdf, default, text, set"
    ]
    checked = dict(ok, elements=[dict(ok["elements"][0], confirmed=True)])
    assert validate_reviewed(checked, 1) == []
    bad = dict(ok, elements=[dict(ok["elements"][0], confirmed="yes")])
    assert validate_reviewed(bad, 1) == ["element #1: confirmed must be true or false"]
    latex = dict(ok, elements=[dict(ok["elements"][0], latex="x^{2}")])
    assert validate_reviewed(latex, 1) == []
    bad = dict(ok, elements=[dict(ok["elements"][0], latex=["x"])])
    assert validate_reviewed(bad, 1) == [
        "element #1: latex must be text of at most 20000 characters"
    ]


def test_delete_removes_every_file(setup):
    client, store, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    folder = store.folder(doc["id"])
    assert folder.exists()
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert (
        not folder.exists()
        and client.get(f"/api/documents/{doc['id']}").status_code == 404
    )


# --- checks by a person ---------------------------------------------------------------------


def test_checks_by_a_person_are_kept_and_tied_to_the_review(setup):
    client, _, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    at = f"/api/documents/{doc['id']}"
    start = client.get(f"{at}/checks").json()
    assert start["reviewer"] == "" and len(start["checks"]) == 8
    assert all(c["result"] is None and not c["outdated"] for c in start["checks"])
    assert client.get(f"{at}/report.html").status_code == 409  # nothing exported

    client.put(f"{at}/checks", json={"reviewer": " Ada  Reviewer "})
    client.put(f"{at}/checks/color", json={"result": "na"})
    saved = client.put(
        f"{at}/checks/contrast", json={"result": "problem", "note": " Grey "}
    ).json()
    by_key = {c["key"]: c for c in saved["checks"]}
    assert saved["reviewer"] == "Ada Reviewer"
    assert by_key["contrast"]["note"] == "Grey" and by_key["contrast"]["at"] > 0
    assert by_key["color"]["result"] == "na"

    # The review changes: the check was made on an earlier version, until it is made again.
    reviewed = client.get(f"{at}/reviewed").json()
    client.put(f"{at}/reviewed", json=dict(reviewed, title="Another title"))
    checks = client.get(f"{at}/checks").json()["checks"]
    assert [c["key"] for c in checks if c["outdated"]] == ["contrast", "color"]
    again = client.put(f"{at}/checks/color", json={"result": "na"}).json()
    assert [c["key"] for c in again["checks"] if c["outdated"]] == ["contrast"]
    taken = client.put(f"{at}/checks/contrast", json={"result": None}).json()
    assert not any(c["outdated"] for c in taken["checks"])

    assert client.put(f"{at}/checks/nope", json={"result": "ok"}).status_code == 404
    for bad in ({"result": "fine"}, {"result": "ok", "note": "x" * 2001}, []):
        assert client.put(f"{at}/checks/color", json=bad).status_code == 422
    assert client.put(f"{at}/checks", json={"reviewer": "x" * 201}).status_code == 422


# --- export ---------------------------------------------------------------------------------


def _export_tools() -> bool:
    from pdf_accessibility_review.verapdf import VeraPdfNotFound, find_verapdf
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
        find_verapdf()
    except (WriterNotFound, VeraPdfNotFound):
        return False
    return shutil.which("java") is not None


@pytest.mark.skipif(not _export_tools(), reason="Java writer or veraPDF not installed")
def test_export_end_to_end(setup):
    client, _, _, tmp_path = setup
    doc = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )
    assert client.get(f"/api/documents/{doc['id']}/export.pdf").status_code == 409
    r = client.post(f"/api/documents/{doc['id']}/export")
    assert r.status_code == 202 and r.json()["export_status"] == "exporting"
    doc = wait_for(
        client,
        doc["id"],
        lambda d: d["export_status"] in ("exported", "export_failed"),
        180,
    )
    assert doc["export_status"] == "exported", doc["export_result"]
    result = doc["export_result"]
    assert result["fidelity_problems"] == [] and result["writer_warnings"] == []
    assert result["machine_checks_passed"] is (not result["ua1_failed"])
    # Nothing was checked in this test: the attestation says so instead of implying a review.
    assert result["review"]["checked"] == 0
    assert result["review"]["elements"] > 0
    assert (
        result["attestation_embedded"] is True and result["xmp_schemas_described"] == []
    )
    pdf = client.get(f"/api/documents/{doc['id']}/export.pdf")
    assert pdf.content.startswith(b"%PDF-")
    assert "report-tagged.pdf" in pdf.headers["content-disposition"]

    # A check recorded on the exported file is in the report, and the export stays.
    at = f"/api/documents/{doc['id']}"
    done = {"result": "problem", "note": "Grey on white"}
    assert client.put(f"{at}/checks/contrast", json=done).status_code == 200
    page = client.get(f"{at}/report.html")
    assert page.status_code == 200 and "Grey on white" in page.text
    assert hashlib.sha256(pdf.content).hexdigest() in page.text
    assert "accessibility-report.html" in page.headers["content-disposition"]


# --- API description ------------------------------------------------------------------------


def test_the_openapi_spec_is_behind_the_token_and_matches_the_guide(setup):
    client, *_ = setup
    assert (
        client.get("/api/openapi.json", headers={"Authorization": ""}).status_code
        == 401
    )
    spec = client.get("/api/openapi.json").json()
    guide = (Path(__file__).parents[2] / "docs" / "api.md").read_text(encoding="utf-8")
    documented = 0
    for path, operations in spec["paths"].items():
        assert path.startswith("/api/"), path
        for method, op in operations.items():
            assert op.get("summary"), f"{method} {path} has no summary"
            line = f"`{method.upper()} {path.replace('{doc_id}', '{id}')}`"
            assert line in guide, f"docs/api.md does not describe {line}"
            documented += 1
    assert documented == 36
    assert "`GET /api/openapi.json`" in guide


def test_an_old_font_report_gets_its_pictures_when_it_is_opened(setup):
    from test_characters import make_symbols

    client, store, *_ = setup
    doc = store.create("old.pdf", b"%PDF-1.7")
    make_symbols(store.original(doc.id))
    old = {"font": "Symbols", "code": 65, "pages": [1], "uses": 1, "image": None}
    old |= {"fixable": True, "reason": None}
    store.write_json(doc.id, "fonts.json", {"available": True, "characters": [old]})
    store.write_json(doc.id, "reviewed.json", {"elements": [], "edits": ["mine"]})
    store.update(doc.id, status="ready", pages=1)
    version = store.version(doc.id, "reviewed.json")
    got = client.get(f"/api/documents/{doc.id}/fonts").json()["characters"]
    assert got[0]["image"].startswith("data:image/png")
    assert store.read_json(doc.id, "fonts.json")["characters"] == got  # drawn once
    assert store.version(doc.id, "reviewed.json") == version  # the review is untouched


def test_a_token_with_other_letters_is_refused(setup):
    client, *_ = setup
    for headers in (
        {"Authorization": "Bearer clé".encode("latin-1")},
        {"Authorization": "", "Cookie": f"{COOKIE}=clé".encode("latin-1")},
    ):
        assert client.get("/api/health", headers=headers).status_code == 401


def test_any_malformed_review_is_refused_not_an_error():
    """Every value in a review replaced by one of another kind: problems, never an exception."""
    import copy

    box = [0, 0, 9, 9]
    cell = {"row": 0, "col": 0, "header": "column", "text": "x", "header_text": "y"}
    good = {
        "title": "t", "lang": "en", "artifacts": [], "tags_choice": "retag",
        "bookmarks": "keep", "lang_from": "set", "elements_from": "tags",
        "formulas_choice": "manual", "formulas_left_out": 0,
        "links": [{"page": 1, "index": 0, "text": "x"}],
        "fields": [{"page": 1, "index": 0, "name": "x"}],
        "characters": [{"font": "F", "code": 1, "text": "x"}],
        "recognised": [{"page": 1, "bbox": box, "text": "x"}],
        "elements": [
            {"type": "P", "page": 1, "bbox": box, "role": "Note", "in_item": True,
             "lang": "fr", "fields": [0], "latex": "x", "confirmed": True},
            {"type": "L", "page": 1, "bbox": box, "continues": True,
             "items": [{"bbox": box, "text": "x", "level": 1}]},
            {"type": "Table", "page": 1, "bbox": box, "cells": [cell]},
        ],
    }  # fmt: skip
    assert validate_reviewed(good, 1) == []

    def places(node, path=()):
        if path:
            yield path
        if isinstance(node, dict):
            kids = list(node.items())
        else:
            kids = list(enumerate(node)) if isinstance(node, list) else []
        for key, value in kids:
            yield from places(value, (*path, key))

    tried = 0
    for path in list(places(good)):
        for other in (None, True, 5, -1.5, "é", [], [1], [[]], {}, {"a": []}):
            bad = copy.deepcopy(good)
            node = bad
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = other
            assert isinstance(validate_reviewed(bad, 1), list), (path, other)
            tried += 1
    assert tried > 500
    assert validate_reviewed({**good, "elements": 5}, 1) == [
        "'elements' must be a list"
    ]


@pytest.mark.parametrize("kind", ["password", "damaged"])
def test_a_pdf_that_cannot_be_opened_says_so_without_its_folder(setup, kind):
    import pikepdf

    client, store, _, tmp_path = setup
    data = b"%PDF-1.7 nothing more"
    if kind == "password":
        make_pdf(tmp_path / "open.pdf")
        with pikepdf.open(tmp_path / "open.pdf") as pdf:
            secret = pikepdf.Encryption(user="secret", owner="other")
            pdf.save(tmp_path / "locked.pdf", encryption=secret)
        data = (tmp_path / "locked.pdf").read_bytes()
    files = {"file": ("x.pdf", data, "application/pdf")}
    doc = client.post("/api/documents", files=files).json()
    doc = wait_for(client, doc["id"], lambda d: d["status"] in ("ready", "failed"))
    assert doc["status"] == "failed"
    assert ("password" in doc["error"]) is (kind == "password")
    assert str(store.data_dir) not in doc["error"] and doc["id"] not in doc["error"]


def test_an_error_message_names_the_file_not_the_folder(tmp_path):
    from pdf_accessibility_review.server.store import without_folder

    file = tmp_path / "original.pdf"
    for said in (str(file), repr(str(file)), file.as_posix()):
        found = without_folder(f"PdfError: {said}: broken", tmp_path)
        assert found.replace("'", "") == "PdfError: original.pdf: broken"


def test_requests_at_the_same_moment_start_one_export(setup, monkeypatch):
    import threading

    from pdf_accessibility_review.server import app as app_mod

    client, _, _, tmp_path = setup
    doc_id = wait_for(
        client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
    )["id"]
    runs, go_on = [], threading.Event()

    def run_export(store, doc_id):
        runs.append(doc_id)
        go_on.wait(30)
        store.update(doc_id, export_status="exported", export_result={})

    monkeypatch.setattr(app_mod, "run_export", run_export)
    barrier, answers = threading.Barrier(4), []

    def ask():
        barrier.wait()
        answers.append(client.post(f"/api/documents/{doc_id}/export").status_code)

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    go_on.set()
    assert sorted(answers) == [202, 409, 409, 409]
    wait_for(client, doc_id, lambda d: d["export_status"] == "exported")
    assert runs == [doc_id]
    # A finished export can be started again.
    assert client.post(f"/api/documents/{doc_id}/export").status_code == 202


# --- the model worker's lifetime ------------------------------------------------------------

STAND_IN_SERVER = """
import multiprocessing as mp, os, sys, time
from pathlib import Path
from pdf_accessibility_review.server import worker

if __name__ == "__main__":
    data = sys.argv[1]
    ctx = mp.get_context("spawn")
    # Keep the queue referenced, as the server does: on Linux its semaphore is freed with it, and a
    # worker that has not opened it yet fails to start.
    jobs = ctx.Queue()
    child = ctx.Process(target=worker._process_main, args=(data, jobs), daemon=True)
    child.start()
    log = Path(data) / "logs" / "worker.log"
    end = time.time() + 60
    while time.time() < end and child.is_alive() and "model worker started" not in (
        log.read_text() if log.exists() else ""
    ):
        time.sleep(0.2)
    print(f"worker alive={child.is_alive()} exitcode={child.exitcode}", flush=True)
    print(f"worker pid={child.pid}", flush=True)
    os._exit(1)  # killed outright: no stop message, no exit handlers
"""


def test_the_model_worker_exits_when_the_server_is_killed(tmp_path):
    import os
    import signal
    import subprocess
    import sys

    data = tmp_path / "data"
    out = tmp_path / "server.out"
    # Output to a file, not a pipe: a worker left behind would hold a pipe open forever.
    with out.open("w") as stdout:
        subprocess.run(
            [sys.executable, "-c", STAND_IN_SERVER, str(data)],
            check=False,  # it exits with 1 on purpose
            stdout=stdout,
            stderr=subprocess.STDOUT,
            timeout=180,
        )
    # Found by its tag: the multiprocessing resource tracker can print warnings after it.
    found = re.search(r"^worker pid=(\d+)$", out.read_text(), re.MULTILINE)
    assert found, out.read_text()
    pid = found.group(1)
    log = data / "logs" / "worker.log"

    def logged() -> str:
        return log.read_text() if log.exists() else "(no worker.log)"

    end = time.time() + 30
    while time.time() < end:
        if "model worker stopped: the server process ended" in logged():
            return
        time.sleep(0.2)
    try:
        os.kill(int(pid), signal.SIGTERM)  # don't leave it running after a failed test
    except OSError:
        pass
    raise AssertionError(
        f"the worker did not stop with the server.\n--- stand-in server output:\n"
        f"{out.read_text()}\n--- worker.log:\n{logged()}"
    )


def test_many_exports_in_one_zip(setup):
    import zipfile
    from io import BytesIO

    client, store, *_ = setup

    def exported(name: str, pdf: bytes) -> str:
        doc = store.create(name, b"%PDF-1.7")
        store.write_json(doc.id, "reviewed.json", {"elements": [], "edits": []})
        (store.folder(doc.id) / "export").mkdir()
        (store.folder(doc.id) / "export" / "final.pdf").write_bytes(pdf)
        result = {"machine_checks_passed": True, "ua1_failed": {}}
        store.update(
            doc.id,
            status="ready",
            pages=1,
            export_status="exported",
            export_result=result,
        )
        return doc.id

    a, b = exported("Plan.pdf", b"%PDF-one"), exported("plan.pdf", b"%PDF-two")
    r = client.get(f"/api/exports.zip?ids={a},{b},{a}")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert int(r.headers["content-length"]) == len(r.content)
    with zipfile.ZipFile(BytesIO(r.content)) as z:
        assert z.testzip() is None
        assert z.namelist() == [
            "Plan-tagged.pdf",
            "Plan-accessibility-report.html",
            "plan (2)-tagged.pdf",
            "plan (2)-accessibility-report.html",
        ]
        assert z.read("Plan-tagged.pdf") == b"%PDF-one"
        assert b"<h1>" in z.read("plan (2)-accessibility-report.html")
    # Nothing is left out without a word.
    new = store.create("new.pdf", b"%PDF-1.7")
    assert client.get(f"/api/exports.zip?ids={a},{new.id}").status_code == 409
    assert client.get(f"/api/exports.zip?ids={a},{'f' * 32}").status_code == 404
    assert client.get("/api/exports.zip?ids=").status_code == 422
    many = ",".join(str(i) for i in range(201))
    assert client.get(f"/api/exports.zip?ids={many}").status_code == 422


def test_an_export_cut_off_by_closing_the_app_can_be_started_again(tmp_path):
    store = Store(tmp_path / "data")
    doc = store.create("a.pdf", b"%PDF-1.7")
    store.update(doc.id, status="ready", pages=1, export_status="exporting")
    app = create_app(store, TOKEN, {HOST}, Worker(store, detect=fake_detect))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        now = client.get(f"/api/documents/{doc.id}").json()
        assert now["export_status"] == "export_failed"
        assert "closed" in now["export_result"]["error"]
        assert client.delete(f"/api/documents/{doc.id}").status_code == 204


def test_names_in_a_zip_can_be_unpacked_anywhere():
    from pdf_accessibility_review.server.app import distinct_names

    assert distinct_names(["a:b?.pdf", "../x.pdf", "..pdf", "A.pdf", "a.pdf"]) == [
        "a_b_", "x", "document", "A", "a (2)",
    ]  # fmt: skip


def test_export_uses_the_stored_original_after_the_data_folder_moved(
    tmp_path, monkeypatch
):
    from pdf_accessibility_review import export as export_mod
    from pdf_accessibility_review.server.app import run_export

    store = Store(tmp_path / "data")
    doc = store.create("a.pdf", b"%PDF-1.7")
    store.write_json(doc.id, "reviewed.json", {"source": "/old/place/original.pdf"})
    seen = []

    def fake(reviewed, *args, **kwargs):
        seen.append(reviewed["source"])
        raise RuntimeError("stop here")

    monkeypatch.setattr(export_mod, "export", fake)
    run_export(store, doc.id)
    assert seen == [str(store.original(doc.id).resolve())]
