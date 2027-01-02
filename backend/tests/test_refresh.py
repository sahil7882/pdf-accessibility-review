"""Refreshing an old document's proposals: blocks stored without text (formulas processed
before detection read their text from the page) get the page's text and a formula flag, without
detecting the layout again; a review with saved edits is replaced only when asked."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_server import HOST, TOKEN, fake_detect, upload, wait_for

from pdf_accessibility_review.from_tags import TagsProposal
from pdf_accessibility_review.server import refresh as refresh_mod
from pdf_accessibility_review.server import worker as worker_mod
from pdf_accessibility_review.server.app import create_app
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.server.worker import Worker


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

    store.update(doc_id, export_status="exported", export_result={"review": None})
    r = c.post(url, json={"replace_review": True})
    assert r.status_code == 200, r.text
    exported = c.get(f"/api/documents/{doc_id}").json()
    assert exported["export_status"] == "none"  # it was made from the old review
    assert exported["export_result"] is None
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


def test_a_repair_review_that_lost_text_in_figures_is_refreshed(client, monkeypatch):
    c, store, doc_id = client
    url = f"/api/documents/{doc_id}/refresh"
    c.post(url, json={"replace_review": True})  # the formula: nothing left to refresh
    figure = {"type": "Figure", "page": 1, "bbox": [0, 0, 600, 700], "alt": "Page"}
    old = {"elements": [figure], "artifacts": [], "notes": []}
    reviewed = store.read_json(doc_id, "reviewed.json")
    found = [120]
    read = []

    def tags(pdf):
        read.append(pdf)
        return TagsProposal([figure], {}, [], figure_text=found[0])

    monkeypatch.setattr(refresh_mod, "elements_from_tags", tags)

    def reasons(**choice):
        store.write_json(doc_id, "reviewed.json", {**reviewed, **choice})
        return c.get(url).json()["reasons"]

    store.write_json(doc_id, "proposal_tags.json", old)
    lost = reasons(tags_choice="repair", elements_from="tags")
    assert len(lost) == 1 and "text inside figures" in lost[0]
    assert reasons(tags_choice=None, elements_from="detected") == lost
    # The review doesn't come from the tags, and the reviewer chose that.
    assert reasons(tags_choice="retag", elements_from="detected") == []

    found[0] = 0  # nothing was lost: the tags are read once, not at every visit
    read.clear()
    assert reasons(tags_choice="repair", elements_from="tags") == []
    assert reasons(tags_choice="repair", elements_from="tags") == []
    assert len(read) == 1


def test_headings_whose_print_style_was_never_read_are_refreshed(client):
    c, store, doc_id = client
    url = f"/api/documents/{doc_id}/refresh"
    c.post(url, json={"replace_review": True})  # the formula: nothing left to refresh
    blocks = store.read_json(doc_id, "blocks.json")
    heading = next(
        b for b in blocks["blocks"] if b["type"] in ("title", "section_header")
    )
    old = {k: v for k, v in heading.items() if k != "style"}
    blocks["blocks"] = [old, dict(old)]
    store.write_json(doc_id, "blocks.json", blocks)
    reviewed = store.read_json(doc_id, "reviewed.json")

    def reasons(**choice):
        store.write_json(doc_id, "reviewed.json", {**reviewed, **choice})
        return c.get(url).json()["reasons"]

    assert len(found := reasons()) == 1 and "heading levels" in found[0]
    # The levels are the original's own, or no levels are written at all.
    assert reasons(tags_choice="repair", elements_from="tags") == []
    assert reasons(tags_choice="keep", elements_from="detected") == []

    assert reasons() == found
    after = c.post(url, json={"replace_review": True}).json()
    assert after["outdated"] is False
    levels = [e["level"] for e in store.read_json(doc_id, "reviewed.json")["elements"]]
    assert levels == [1, 2]  # printed alike: the title and a section
