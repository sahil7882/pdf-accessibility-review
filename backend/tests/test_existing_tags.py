"""Already-tagged originals: what is tagged, by what, and keeping the tags at export."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest

from pdf_accessibility_review.existing_tags import existing_tags
from pdf_accessibility_review.export import export

CONTENT = b"""
/H1 <</MCID 0>> BDC BT /F1 18 Tf 72 720 Td (Annual report) Tj ET EMC
/P <</MCID 1>> BDC BT /F1 11 Tf 72 690 Td (Tagged text here) Tj ET EMC
/Artifact BMC BT /F1 9 Tf 72 40 Td (Page 1) Tj ET EMC
BT /F1 11 Tf 72 660 Td (Loose words) Tj ET
"""


def tagged_pdf(path: Path, *, connected: bool = True, producer: str = "Word") -> Path:
    """One page: a heading and a paragraph in tags, a page number as an Artifact, and a line in
    neither. `connected=False` gives a tree whose MCIDs match nothing in the content (as some
    exporters write)."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name.Helvetica,
        )
    )
    content = (
        CONTENT
        if connected
        else CONTENT.replace(b"<</MCID 0>>", b"<<>>").replace(b"<</MCID 1>>", b"<<>>")
    )
    page = pdf.add_blank_page(page_size=(612, 792))
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.obj.Contents = pdf.make_stream(content)
    page.obj.StructParents = 0
    root = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot))
    doc = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.StructElem, S=pikepdf.Name.Document, P=root
        )
    )
    heading = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.StructElem,
            S=pikepdf.Name("/MyHeading"),
            P=doc,
            Pg=page.obj,
            K=0,
        )
    )
    para = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.StructElem, S=pikepdf.Name.P, P=doc, Pg=page.obj, K=1
        )
    )
    figure = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name.Figure, P=doc)
    )
    doc.K = pikepdf.Array([heading, para, figure])
    root.K = doc
    root.RoleMap = pikepdf.Dictionary(MyHeading=pikepdf.Name.H1)
    root.ParentTree = pikepdf.Dictionary(
        Nums=pikepdf.Array([0, pikepdf.Array([heading, para])])
    )
    root.ParentTreeNextKey = 1
    pdf.Root.StructTreeRoot = root
    pdf.Root.MarkInfo = pikepdf.Dictionary(Marked=True)
    pdf.docinfo["/Creator"] = "Microsoft Word"
    pdf.docinfo["/Producer"] = producer
    pdf.save(path)
    return path


def test_a_tagged_pdf_reports_coverage_structure_and_source(tmp_path):
    r = existing_tags(tagged_pdf(tmp_path / "t.pdf"))
    assert r.tagged and r.marked and r.pages == 1
    # Non-space characters: "Annualreport" + "Taggedtexthere" = 26 tagged, "Page1" = 5 decoration,
    # "Loosewords" = 10 in neither.
    c = r.coverage
    assert (c.tagged, c.artifact, c.untagged) == (26, 5, 10)
    assert c.percent(c.tagged) == 63.4
    assert (r.elements, r.headings, r.figures, r.figures_without_alt) == (4, 1, 1, 1)
    assert r.types["H1"] == 1 and r.custom_types == ["MyHeading"]
    assert (r.creator, r.producer) == ("Microsoft Word", "Word")
    d = r.to_dict()
    assert d["coverage"]["untagged_percent"] == 24.4
    assert "Made with: Microsoft Word" in r.to_text()


def test_tags_that_point_at_nothing_are_reported_as_such(tmp_path):
    r = existing_tags(tagged_pdf(tmp_path / "t.pdf", connected=False))
    assert r.tagged and r.coverage.tagged == 0
    assert "not connected to any text" in r.to_text()


def test_an_untagged_pdf(tmp_path):
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.save(tmp_path / "u.pdf")
    r = existing_tags(tmp_path / "u.pdf")
    assert not r.tagged and r.coverage.total == 0
    assert r.to_text() == "Not tagged: no structure tree."


def test_keeping_the_tags_finalizes_the_original_structure_unchanged(tmp_path):
    src = tagged_pdf(tmp_path / "t.pdf")
    del_mark = pikepdf.open(src, allow_overwriting_input=True)
    del del_mark.Root["/MarkInfo"]  # finalize must say the file is tagged
    del_mark.save(src)
    del_mark.close()
    reviewed = {
        "source": str(src),
        "title": "Annual report",
        "lang": "en-GB",
        "tags_choice": "keep",
        "edits": ["existing tags kept"],
        "elements": [
            {"type": "P", "page": 1, "bbox": [0, 0, 10, 10], "text": "unused"}
        ],
        "artifacts": [],
    }
    result = export(reviewed, tmp_path / "out.pdf")
    assert result.writer.lines == [
        "existing tags kept: the original's structure tree is unchanged"
    ]
    assert result.review == {} and not result.finalize.attestation_written
    with pikepdf.open(tmp_path / "out.pdf") as out:
        assert str(out.Root.Lang) == "en-GB" and out.Root.MarkInfo.Marked
        assert str(out.docinfo["/Title"]) == "Annual report"
        assert [str(k.S) for k in out.Root.StructTreeRoot.K.K] == [
            "/MyHeading",
            "/P",
            "/Figure",
        ]
    assert existing_tags(tmp_path / "out.pdf").coverage.tagged == 26


def test_keeping_the_tags_keeps_the_header_links_of_their_author(tmp_path):
    """A table that we would link differently: the author names one header per cell, and one
    table without links would get some."""
    src = tagged_pdf(tmp_path / "t.pdf")
    N, D, A = pikepdf.Name, pikepdf.Dictionary, pikepdf.Array

    def table(pdf, parent, *, links: bool):
        made = []

        def elem(kind, up, **more):
            made.append(pdf.make_indirect(D(Type=N.StructElem, S=kind, P=up, **more)))
            return made[-1]

        def attrs(**more):
            return D(O=N.Table, **more)

        t = elem(N.Table, parent)
        rows = [elem(N.TR, t) for _ in range(3)]
        t.K = A(rows)
        wide = elem(N.TH, rows[0], A=attrs(ColSpan=2, Scope=N.Column))
        years = [elem(N.TH, rows[1], A=attrs(Scope=N.Column)) for _ in range(2)]
        cells = [elem(N.TD, rows[2]) for _ in range(2)]
        if links:
            for year, cell, name in zip(years, cells, ("y26", "y27"), strict=True):
                year.ID = pikepdf.String(name)
                cell.A = attrs(Headers=A([pikepdf.String(name)]))
        rows[0].K, rows[1].K, rows[2].K = A([wide]), A(years), A(cells)
        return t

    def tree(path) -> list[str]:
        """Every tag with all its entries, in order."""
        out = []

        def walk(node):
            if isinstance(node, pikepdf.Array):
                for kid in node:
                    walk(kid)
            elif isinstance(node, pikepdf.Dictionary):
                own = {k: v for k, v in node.items() if k not in ("/K", "/P", "/Pg")}
                out.append(
                    str(
                        {
                            k: (v.unparse() if isinstance(v, pikepdf.Object) else v)
                            for k, v in sorted(own.items())
                        }
                    )
                )
                walk(node.get("/K"))

        with pikepdf.open(path) as pdf:
            walk(pdf.Root.StructTreeRoot.K)
            assert "/IDTree" not in pdf.Root.StructTreeRoot
        return out

    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        doc = pdf.Root.StructTreeRoot.K
        doc.K.append(table(pdf, doc, links=True))
        doc.K.append(table(pdf, doc, links=False))
        pdf.save(src)
    before = tree(src)
    assert sum("y26" in line for line in before) == 2
    reviewed = {"source": str(src), "title": "T", "lang": "en", "tags_choice": "keep"}
    export(reviewed | {"elements": [], "artifacts": []}, tmp_path / "out.pdf")
    assert tree(tmp_path / "out.pdf") == before


def test_keeping_the_tags_passes_the_fidelity_check(tmp_path):
    from pdf_accessibility_review.checks import fidelity

    src = tagged_pdf(tmp_path / "t.pdf")
    reviewed = {
        "source": str(src),
        "title": "T",
        "lang": "en",
        "tags_choice": "keep",
        "elements": [],
        "artifacts": [],
    }
    export(reviewed, tmp_path / "out.pdf")
    assert fidelity(src, tmp_path / "out.pdf").problems == []


@pytest.mark.parametrize("choice", [None, "retag", "repair", "keep"])
def test_tags_choice_is_validated_on_save(choice):
    from pdf_accessibility_review.server.app import validate_reviewed

    ok = {
        "title": "t",
        "lang": "en",
        "artifacts": [],
        "elements": [],
        "tags_choice": choice,
    }
    assert validate_reviewed(ok, 1) == []
    assert validate_reviewed(dict(ok, tags_choice="repaint"), 1) == [
        "'tags_choice' must be one of retag, repair, keep, or null"
    ]
    assert validate_reviewed(dict(ok, elements_from="tags"), 1) == []
    assert validate_reviewed(dict(ok, elements_from="guess"), 1) == [
        "'elements_from' must be one of detected, tags"
    ]


def test_an_already_tagged_upload_asks_the_reviewer_to_choose(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from test_server import HOST, TOKEN, fake_detect, wait_for

    from pdf_accessibility_review.server import worker as worker_mod
    from pdf_accessibility_review.server.app import create_app
    from pdf_accessibility_review.server.store import Store
    from pdf_accessibility_review.server.worker import Worker

    monkeypatch.setattr(
        worker_mod,
        "_original_checks",
        lambda pdf: (
            {"available": True, "problems": []},
            {"7.1-3": "content is neither tagged nor artifact"},
        ),
    )
    store = Store(tmp_path / "data")
    app = create_app(store, TOKEN, {HOST}, Worker(store, detect=fake_detect))
    data = tagged_pdf(tmp_path / "t.pdf").read_bytes()
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        doc = client.post(
            "/api/documents", files={"file": ("t.pdf", data, "application/pdf")}
        ).json()
        wait_for(client, doc["id"], lambda d: d["status"] == "ready")
        url = f"/api/documents/{doc['id']}"
        reviewed = client.get(f"{url}/reviewed").json()
        tags = client.get(f"{url}/existing-tags").json()
        assert reviewed["tags_choice"] is None
        assert tags["tagged"] and tags["coverage"]["tagged_percent"] == 63.4
        assert tags["ua1_failed"] == {"7.1-3": "content is neither tagged nor artifact"}
        assert reviewed["elements_from"] == "detected"
        detected = client.get(f"{url}/proposal/detected").json()
        assert detected["elements"] == reviewed["elements"]
        # Repair: the tags' heading and paragraph, and the line they leave out, from the
        # layout model's proposal and marked to decide.
        repair = client.get(f"{url}/proposal/tags").json()
        assert [(e["type"], e["text"]) for e in repair["elements"]] == [
            ("H", "Annual report"),
            ("P", "Tagged text here"),
            ("P", "This paragraph explains the purpose of the report."),
        ]
        assert repair["elements"][2]["review"][-1]["code"] == "not-in-original-tags"
        assert "1 passage the tags leave out was added" in " ".join(repair["notes"])
        assert client.get(f"{url}/proposal/guess").status_code == 422
        reviewed["tags_choice"] = "keep"
        assert client.put(f"{url}/reviewed", json=reviewed).status_code == 200
