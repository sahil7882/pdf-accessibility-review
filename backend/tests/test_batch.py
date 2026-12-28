"""Many documents at once: the `batch` command, the overview, and who processes what."""

from __future__ import annotations

import pytest
from test_server import fake_detect, make_pdf, setup, wait_for  # noqa: F401

from pdf_accessibility_review.__main__ import main as cli
from pdf_accessibility_review.overview import Row, build_overview
from pdf_accessibility_review.server import worker as worker_mod
from pdf_accessibility_review.server.batch import find_pdfs, run_batch
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.server.worker import interrupted, process


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker_mod, "_original_checks", lambda pdf: ({"available": False}, None)
    )
    return Store(tmp_path / "data")


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "in"
    (f / "more").mkdir(parents=True)
    data = make_pdf(f / "b.pdf")
    (f / "A.PDF").write_bytes(data + b"\n%")
    (f / "broken.pdf").write_bytes(b"%PDF-1.7 nothing here")
    (f / "text.pdf").write_bytes(b"hello")
    (f / "notes.txt").write_text("x")
    (f / "more" / "copy.pdf").write_bytes(data)
    return f


def test_pdfs_are_found_once_in_name_order(folder, tmp_path):
    names = [p.name for p in find_pdfs([folder, folder / "b.pdf"])[0]]
    assert names == ["A.PDF", "b.pdf", "broken.pdf", "text.pdf"]
    assert "copy.pdf" in [p.name for p in find_pdfs([folder], recursive=True)[0]]
    assert find_pdfs([tmp_path / "none"]) == ([], [tmp_path / "none"])


def test_a_folder_is_processed_and_reported(folder, store, tmp_path):
    said = []
    out = tmp_path / "overview.html"
    pdfs, _ = find_pdfs([folder], recursive=True)
    failed = run_batch(pdfs, store, detect=fake_detect, say=said.append, report=out)
    assert failed == 2
    assert sorted(d.name for d in store.list() if d.status == "ready") == [
        "A.PDF",
        "b.pdf",
    ]
    text = "\n".join(said)
    assert "[1/5] A.PDF: ready to review, 1 page, 2 elements" in text
    assert "copy.pdf: already in the app" in text
    assert "broken.pdf: FAILED: detecting" in text
    assert "text.pdf: FAILED: not a PDF" in text
    assert "2 ready to review, 1 already in the app, 2 failed." in text
    page = out.read_text(encoding="utf-8")
    assert (
        page.count('<th scope="row">') == 3
    )  # each document once; text.pdf is not one
    assert "0 of 2" in page and "compliant" not in page

    said.clear()  # again: nothing is done twice
    run_batch(pdfs[:2], store, detect=fake_detect, say=said.append)
    assert said[-1] == "2 already in the app."
    assert len(store.list()) == 3


def test_the_command_checks_what_it_is_given(folder, tmp_path, capsys):
    data = ["--data-dir", str(tmp_path / "d")]
    assert cli(["batch", str(tmp_path / "none"), *data]) == 2
    assert "no such file or folder" in capsys.readouterr().err
    (tmp_path / "empty").mkdir()
    assert cli(["batch", str(tmp_path / "empty"), *data]) == 2
    assert "--recursive" in capsys.readouterr().err
    report = str(tmp_path / "none" / "r.html")
    assert cli(["batch", str(folder), "--report", report, *data]) == 2
    assert not (tmp_path / "d").exists()


def test_a_document_is_processed_by_one_process_only(store, tmp_path):
    doc = store.create("a.pdf", make_pdf(tmp_path / "a.pdf"))
    calls = []

    def detect(pdf):
        calls.append(pdf)
        # The app starts now: it must not queue the document that is being processed.
        assert interrupted(store) == []
        process(store, doc.id, fake_detect)
        return fake_detect(pdf)

    process(store, doc.id, detect)
    process(store, doc.id, detect)  # done already
    assert len(calls) == 1 and store.get(doc.id).status == "ready"
    store.update(doc.id, status="fonts")  # its process was killed
    assert interrupted(store) == [doc.id]
    assert store.get(doc.id).status == "queued"


def test_a_waiting_document_can_be_deleted(setup, tmp_path):  # noqa: F811
    client, store, detect, _ = setup
    import threading

    go = threading.Event()

    def slow(pdf):
        go.wait(30)
        return fake_detect(pdf)

    detect["fn"] = slow
    data = make_pdf(tmp_path / "x.pdf")

    def upload(name):
        r = client.post(
            "/api/documents", files={"file": (name, data, "application/pdf")}
        )
        return r.json()["id"]

    first, second = upload("1.pdf"), upload("2.pdf")
    wait_for(client, first, lambda d: d["status"] == "detecting")
    assert client.delete(f"/api/documents/{first}").status_code == 409
    assert client.delete(f"/api/documents/{second}").status_code == 204
    assert not store.folder(second).exists()
    go.set()
    wait_for(client, first, lambda d: d["status"] == "ready")
    (doc,) = client.get("/api/documents").json()
    assert doc["review"] == {"elements": 2, "checked": 0}

    review = client.get(f"/api/documents/{first}/reviewed").json()
    review["elements"][0]["confirmed"] = True
    client.put(f"/api/documents/{first}/reviewed", json=review)
    assert client.get(f"/api/documents/{first}").json()["review"]["checked"] == 1
    page = client.get("/api/overview.html")
    assert page.headers["content-disposition"].startswith("attachment")
    assert "1 of 2" in page.text


def test_the_overview_says_where_each_document_stands():
    figure = {"type": "Figure", "alt": ""}
    decide = {"type": "P", "review": [{"code": "x", "level": "decide", "message": "?"}]}
    exported = {
        "export_status": "exported",
        "reviewed": {"elements": [], "lang_from": "set"},
    }
    page = build_overview(
        [
            Row("<b>.pdf", "ready", 3, reviewed={"elements": [figure, decide], "lang_from": "text"}),
            Row("done.pdf", "ready", 1, export_result={"machine_checks_passed": True}, **exported),
            Row(
                "font.pdf", "ready", 1,
                export_result={"machine_checks_passed": False, "ua1_failed": {"7.21.4.1-1": "x"}},
                **exported,
            ),
            Row("kept.pdf", "ready", 1, reviewed={"elements": [figure], "tags_choice": "keep"}),
            Row("bad.pdf", "failed", error="detecting: broken"),
            Row("later.pdf", "queued"),
        ],
        1766470000,
        "Tool 1",
    )  # fmt: skip
    assert "<b>" not in page and "&lt;b&gt;.pdf" in page
    assert "<strong>6 documents</strong>" in page
    assert "2 exported, machine checks passed for 1 of them." in page
    assert "2 waiting for review or export." in page
    for text in (
        "<li>1 picture without alternative text</li><li>1 other decision</li>",
        "<li>the language is not confirmed</li>",
        "1 rule failed: 7.21.4.1-1",
        "Existing tags kept",
        "detecting: broken",
        "Waiting to be processed",
        "not a statement that any document conforms",
    ):
        assert text in page
