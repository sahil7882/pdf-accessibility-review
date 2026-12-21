"""Refreshing an old document's proposals: blocks stored without text (formulas processed
before detection read their text from the page) get the page's text and a formula flag, without
detecting the layout again; a review with saved edits is replaced only when asked."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_server import HOST, TOKEN, fake_detect, upload, wait_for

from pdfua_remediator.server import worker as worker_mod
from pdfua_remediator.server.app import create_app
from pdfua_remediator.server.store import Store
from pdfua_remediator.server.worker import Worker


def old_detect(pdf):
    """What detection returned before formulas got their page text: an empty formula block."""
    result = fake_detect(pdf)
    result["blocks"][1] = {**result["blocks"][1], "type": "formula", "text": ""}
    return result


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker_mod,
        "_original_checks",
        lambda pdf: ({"available": False, "reason": "test"}, None),
    )
    store = Store(tmp_path / "data")
    app = create_app(store, TOKEN, {HOST}, Worker(store, detect=old_detect))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        doc = wait_for(c, upload(c, tmp_path)["id"], lambda d: d["status"] == "ready")
        yield c, store, doc["id"]


def test_an_old_formula_without_text_is_refreshed_from_the_page(client):
    c, store, doc_id = client
    url = f"/api/documents/{doc_id}/refresh"
    before = c.get(f"/api/documents/{doc_id}/reviewed").json()
    assert before["elements"][1]["text"] == ""

    found = c.get(url).json()
    assert found["outdated"] is True and found["edits"] == 0
    assert found["reasons"] == [
        (
            "1 formula without text: a refresh reads the page's text under them "
            "and flags them for review"
        )
    ]

    before["title"] = "My title"
    before["edits"] = ["title set"]
    assert c.put(f"/api/documents/{doc_id}/reviewed", json=before).status_code == 200
    assert c.get(url).json()["edits"] == 1
    r = c.post(url)
    assert r.status_code == 409 and "1 saved edits" in r.json()["detail"]
    assert c.post(url, json={"replace_review": False}).status_code == 409

    r = c.post(url, json={"replace_review": True})
    assert r.status_code == 200, r.text
    assert r.json() == {"outdated": False, "reasons": [], "edits": 0, "filled": 1}
    after = c.get(f"/api/documents/{doc_id}/reviewed").json()
    formula = after["elements"][1]
    assert formula["text"] == "This paragraph explains the purpose of the report."
    assert [f["code"] for f in formula["review"]] == ["formula-as-text"]
    assert after["title"] == "My title"  # kept
    assert "edits" not in after or after["edits"] == []
    stored = store.read_json(doc_id, "blocks.json")["blocks"][1]
    assert stored["text_from_pdf"] is True
    assert store.read_json(doc_id, "proposal_detected.json")["elements"][1]["text"]

    # Up to date now: a second refresh changes nothing that matters.
    assert c.get(url).json()["outdated"] is False


def test_a_current_document_is_not_outdated(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker_mod,
        "_original_checks",
        lambda pdf: ({"available": False, "reason": "test"}, None),
    )
    store = Store(tmp_path / "data")
    app = create_app(store, TOKEN, {HOST}, Worker(store, detect=fake_detect))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        doc = wait_for(c, upload(c, tmp_path)["id"], lambda d: d["status"] == "ready")
        assert c.get(f"/api/documents/{doc['id']}/refresh").json() == {
            "outdated": False,
            "reasons": [],
            "edits": 0,
        }
