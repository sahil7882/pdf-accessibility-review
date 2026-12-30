"""Form fields: their names, where they are read, and what export leaves alone."""

from __future__ import annotations

import json
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String
from test_export import _writer_available

from pdf_accessibility_review.checks import fidelity, structure_tree
from pdf_accessibility_review.export import export
from pdf_accessibility_review.form_fields import (
    XfaOnlyForm,
    drop_shown_values,
    element_fields_problem,
    fields_problem,
    read_fields,
    refuse_xfa_only,
    write_fields,
)

needs_writer = pytest.mark.skipif(
    not _writer_available(), reason="Java writer not built (see gate)"
)
FORM = Path(__file__).parents[2] / "spikes" / "samples" / "registration_form.pdf"


def p(x0, y0, x1, y1, text, kind="P", **more):
    return {
        "type": kind, "page": 1, "bbox": [x0, y0, x1, y1], "text": text, **more,
    }  # fmt: skip


def cell(row, col, box, text, header=None):
    return {
        "row": row, "col": col, "row_span": 1, "col_span": 1, "bbox": box, "text": text,
        "header": header,
    }  # fmt: skip


def form_elements() -> list[dict]:
    return [
        p(72, 726, 242, 744, "Event registration", "H", level=1),
        p(72, 703, 365, 713, "Fill in this form to register."),
        p(72, 643, 131, 653, "First name *"),
        p(340, 643, 399, 653, "Last name *"),
        p(72, 613, 100, 623, "Email"),
        p(72, 583, 125, 593, "Comments"),
        p(72, 507, 103, 520, "Meal", "H", level=2),
        p(92, 485, 145, 497, "Vegetarian"),
        p(232, 485, 264, 497, "Vegan"),
        p(372, 485, 442, 497, "No preference"),
        p(92, 456, 265, 466, "I agree that my photo may be taken"),
        p(72, 423, 111, 433, "Country"),
        p(72, 392, 105, 405, "Days", "H", level=2),
        p(
            72, 290, 440, 366, "", "Table", rows=3, cols=3,
            cells=[
                cell(0, 1, [220, 340, 330, 365], "Morning", "column"),
                cell(0, 2, [330, 340, 440, 365], "Afternoon", "column"),
                cell(1, 0, [72, 315, 220, 340], "Monday"),
                cell(2, 0, [72, 290, 220, 315], "Tuesday"),
            ],
        ),
        p(72, 238, 119, 248, "Signature"),
        p(72, 118, 254, 128, "Send this form to the office by Friday."),
    ]  # fmt: skip


def reviewed(source: Path, elements=None, **more) -> dict:
    return {
        "source": str(source), "title": "Form", "lang": "en-US", "edits": [], "dropped": [],
        "elements": form_elements() if elements is None else elements, "artifacts": [], **more,
    }  # fmt: skip


NAMES = [
    "First name *", "Last name *", "Email", "Comments", "Vegetarian", "Vegan", "No preference",
    "I agree that my photo may be taken", "Country", "Monday, Morning", "Monday, Afternoon",
    "Tuesday, Morning", "Tuesday, Afternoon", "Signature", "Clear form",
]  # fmt: skip


def changed(tmp_path, change, source=FORM) -> Path:
    path = tmp_path / "changed.pdf"
    with pikepdf.open(source) as pdf:
        change(pdf)
        pdf.save(path)
    return path


def test_every_visible_field_gets_a_name_and_a_place():
    report = read_fields(FORM, form_elements())
    assert [f.suggestion[0] for f in report.fields] == NAMES
    assert {f.suggestion[1] for f in report.fields[:-1]} == {"page"}
    assert report.fields[-1].suggestion[1] == "caption"
    kinds = [f.kind for f in report.fields]
    assert kinds[:8] == ["text"] * 4 + ["radio"] * 3 + ["checkbox"]
    assert (kinds[8], kinds[13], kinds[14]) == ("dropdown", "signature", "button")
    assert [f.required for f in report.fields[:3]] == [True, True, False]
    assert {f.question for f in report.fields if f.group} == {"Meal"}
    places = [f.widgets[0].place for f in report.fields]
    assert [x.element for x in places[:9]] == [2, 3, 4, 5, 7, 8, 9, 10, 11]
    assert places[9].cell == (1, 1) and places[12].cell == (2, 2)
    assert (places[14].element, places[14].inside) == (
        14,
        False,
    )  # beside the signature


def test_the_forms_own_names_come_first_unless_they_repeat_the_internal_one(tmp_path):
    def change(pdf):
        fields = {str(f.T): f for f in pdf.Root.AcroForm.Fields}
        fields["Text1"].TU = String("Given name")
        fields["Text3"].TU = String("Text3")
        fields["Group1"].TU = String("What would you like to eat?")

    found = read_fields(changed(tmp_path, change), form_elements())
    assert found.fields[0].suggestion == ("Given name", "pdf")
    assert found.fields[2].suggestion == ("Email", "page")
    assert found.fields[4].suggestion == ("Vegetarian", "page")
    assert found.fields[4].question == "What would you like to eat?"


def test_api_view_flags_what_needs_a_look(tmp_path):
    def change(pdf):
        fields = {str(f.T): f for f in pdf.Root.AcroForm.Fields}
        fields["Text2"].TU = String("first name *")
        del fields["Button1"].MK

    elements = form_elements()[:3]
    view = read_fields(changed(tmp_path, change), elements).as_json()
    flags = [f["flag"] for f in view["fields"]]
    assert flags[:3] == ["same-name", "same-name", None]
    assert view["fields"][4]["group"]["question"] == "Meal"
    assert view["fields"][0]["places"][0]["element"] == 2
    json.dumps(view)


def test_a_table_over_two_pages_takes_its_columns_from_the_first_part():
    elements = form_elements()
    head = {**elements[13], "cells": elements[13]["cells"][:2]}
    body = {**elements[13], "cells": elements[13]["cells"][2:], "continues": True}
    body["cells"] = [
        *body["cells"],
        cell(1, 1, [220, 315, 330, 340], ""),
        cell(1, 2, [330, 315, 440, 340], ""),
    ]
    head["page"] = 9
    elements[13:14] = [head, body]
    names = [f.suggestion[0] for f in read_fields(FORM, elements).fields]
    assert names[9:11] == ["Monday, Morning", "Monday, Afternoon"]


def test_problems_with_saved_names_and_places():
    ok = [
        {"page": 1, "index": 0, "name": "First name"},
        {"page": 1, "index": 4, "question": "Meal"},
    ]
    assert fields_problem(ok, 1) is None
    for bad in (
        "x",
        ["x"],
        [{"page": 2, "index": 0, "name": "a"}],
        [{"page": 1, "index": True, "name": "a"}],
        [{"page": 1, "index": 0}],
        [{"page": 1, "index": 0, "name": " "}],
        [{"page": 1, "index": 0, "name": "x" * 501}],
        [ok[0], ok[0]],
    ):
        assert fields_problem(bad, 1)
    assert element_fields_problem([{"page": 1, "fields": [0, 1]}, {"page": 2, "fields": [0]}]) is None  # fmt: skip
    assert "twice" in element_fields_problem([{"page": 1, "fields": [0]}, {"page": 1, "fields": [0]}])  # fmt: skip
    assert element_fields_problem([{"page": 1, "fields": 3}])


def test_a_dropdowns_chosen_entry_is_not_a_paragraph():
    class Block:
        def __init__(self, bbox, text):
            self.page, self.bbox, self.text, self.cells = 1, bbox, text, None

    shown, real = Block([174, 424, 223, 435], "Germany"), Block([72, 423, 111, 433], "Country")  # fmt: skip
    assert drop_shown_values(FORM, [shown, real]) == [real]


@needs_writer
def test_export_names_the_fields_where_they_are_read(tmp_path):
    elements = form_elements()
    elements[15]["fields"] = [
        14
    ]  # the reviewer puts the button after the last paragraph
    doc = reviewed(
        FORM,
        elements,
        fields=[
            {"page": 1, "index": 2, "name": "Email address"},
            {"page": 1, "index": 5, "name": "Vegan food"},
            {"page": 1, "index": 4, "question": "Which meal?"},
            {"page": 1, "index": 99, "name": "Nothing"},
        ],
    )
    result = export(doc, tmp_path / "out.pdf")
    assert result.finalize.fields == [
        "2 fields named by the reviewer",
        "1 field named by the caption on the button, not checked by a person",
        "12 fields named by the words next to them, not checked by a person",
        "15 fields read where the page has them, not at the end",
    ]
    assert result.finalize.fields_unchecked == 13
    assert result.finalize.fields_skipped == [
        'page 1: no field for the name "Nothing"; it was not written'
    ]
    tree = [x.rstrip() for x in structure_tree(result.output)]
    at = next(i for i, x in enumerate(tree) if "Email" in x)
    assert '  Form  [Alt: "Vegan food"]  | Which meal?' in "\n".join(tree)
    assert "Email address" in tree[at + 1] and tree[at + 1].startswith("    Form")
    assert "        Form  | Monday, Morning" in tree  # in its table cell
    assert tree[-1] == "    Form  | Clear form"
    assert not any("Annotation" in x for x in tree)
    assert fidelity(FORM, result.output).problems == []
    # What the form submits is the same.
    with pikepdf.open(result.output) as pdf:
        group = next(f for f in pdf.Root.AcroForm.Fields if f.T == "Group1")
        states = {k for kid in group.Kids for k in kid.AP.N}
    assert states == {"/Off", "/v0", "/v1", "/v2"}


@needs_writer
def test_fields_in_a_list_item_and_after_a_heading(tmp_path):
    from pdf_accessibility_review.verapdf import VeraPdfNotFound, failed_rules

    elements = form_elements()
    items = [elements[i] for i in (4, 5)]
    elements[4:6] = [
        {
            "type": "L", "page": 1, "bbox": [72, 583, 125, 623],
            "items": [{"bbox": e["bbox"], "text": e["text"]} for e in items],
        }
    ]  # fmt: skip
    elements[2] = {**elements[2], "type": "H", "level": 2}
    result = export(reviewed(FORM, elements), tmp_path / "out.pdf")
    tree = [x.rstrip() for x in structure_tree(result.output)]
    assert "        Form  | Email" in tree, tree  # Document > L > LI > LBody
    heading = next(i for i, x in enumerate(tree) if x.startswith("  H2  | First name"))
    assert tree[heading + 1] == "  Form  | First name *"  # beside it, not in it
    try:
        rules = failed_rules(result.output)
    except VeraPdfNotFound:
        return
    assert set(rules) <= {"7.21.4.1-1"}  # Helvetica in the fields


@needs_writer
def test_a_field_without_a_name_is_reported_and_fails_the_machine_check(tmp_path):
    def change(pdf):
        button = next(f for f in pdf.Root.AcroForm.Fields if f.T == "Button1")
        del button.MK
        button.Rect = Array([500, 160, 560, 180])

    result = export(reviewed(changed(tmp_path, change)), tmp_path / "out.pdf")
    assert result.finalize.fields_skipped == [
        "WARNING 1 field without a name (page 1): a screen reader cannot say what to fill in"
    ]
    assert any("Form  | (no name)" in x for x in structure_tree(result.output))


XFA = """<template xmlns="http://www.xfa.org/schema/xfa-template/3.0/"><subform name="form">
<subform><field name="Text1"><assist><toolTip>tip</toolTip><speak>Your first name</speak></assist></field>
<field name="Text1"><caption><value><text>Again</text></value></caption></field>%s</subform>
</subform></template>"""


def with_xfa(tmp_path, more="") -> Path:
    def change(pdf):
        form = pdf.Root.AcroForm
        fields = {str(f.T): f for f in form.Fields}
        parent = pdf.make_indirect(Dictionary(T=String("form[0]"), Kids=Array()))
        for old, new in (("Text1", "Text1[0]"), ("Text2", "Text1[1]")):
            f = fields[old]
            f.T, f.Parent = String(new), parent
            parent.Kids.append(f)
        form.Fields = Array([parent, *(f for f in form.Fields if "/Parent" not in f)])
        xml = pdf.make_stream((XFA % more).encode())
        form.XFA = Array([String("template"), xml])
        pdf.Root.Perms = Dictionary(UR3=pdf.make_indirect(Dictionary(Type=Name.Sig)))
        form.SigFlags = 2

    return changed(tmp_path, change)


def test_names_from_the_xfa_copy(tmp_path):
    report = read_fields(with_xfa(tmp_path), form_elements())
    assert report.xfa == "copy" and report.usage_rights
    assert report.fields[0].suggestion == ("Your first name", "spoken")
    assert report.fields[1].suggestion == ("Again", "spoken")
    more = with_xfa(
        tmp_path, '<field name="Extra"/><field name="Not" presence="hidden"/>'
    )
    assert read_fields(more).xfa == "partial"


def test_xfa_is_removed_only_when_nothing_is_lost(tmp_path):
    for more, kept in (("", False), ('<field name="Extra"/>', True)):
        path = with_xfa(tmp_path, more)
        report = read_fields(path)
        with pikepdf.open(path) as pdf:
            result = write_fields(pdf, report, None, None)
            assert ("/XFA" in pdf.Root.AcroForm) is kept
            assert "/Perms" not in pdf.Root and "/SigFlags" not in pdf.Root.AcroForm
        assert any("(XFA) was kept" in x for x in result.skipped) is kept
        assert any("(XFA) was removed" in x for x in result.lines) is not kept


def test_a_form_that_is_only_xfa_is_refused(tmp_path):
    def change(pdf):
        pdf.Root.AcroForm.XFA = pdf.make_stream((XFA % "").encode())
        pdf.Root.NeedsRendering = True

    path = changed(tmp_path, change)
    with pytest.raises(XfaOnlyForm, match="XFA"):
        refuse_xfa_only(path)
    with pytest.raises(XfaOnlyForm):
        export(reviewed(path), tmp_path / "out.pdf")
    refuse_xfa_only(FORM)


def test_a_signed_form_is_reported(tmp_path):
    def change(pdf):
        sig = next(f for f in pdf.Root.AcroForm.Fields if f.T == "Sig1")
        sig.V = pdf.make_indirect(Dictionary(Type=Name.Sig))

    path = changed(tmp_path, change)
    report = read_fields(path)
    assert report.signed == 1 and read_fields(FORM).signed == 0
    with pikepdf.open(path) as pdf:
        said = write_fields(pdf, report, None, None).skipped
    assert any("no longer valid" in x for x in said)


@needs_writer
def test_existing_tags_kept_get_names_and_stay_where_they_are(tmp_path):
    tagged = export(reviewed(FORM), tmp_path / "tagged.pdf").output

    def change(pdf):
        for f in pdf.Root.AcroForm.Fields:
            if "/TU" in f:
                del f["/TU"]
        for o in pdf.objects:
            if isinstance(o, Dictionary) and o.get("/S") == Name.Form:
                o.Alt = String("Annotation")
                if o.K[0].Obj.get("/T") == "Text3":
                    o.Alt = String("Where we can write to you")

    source = changed(tmp_path, change, tagged)
    result = export(reviewed(source, tags_choice="keep"), tmp_path / "kept.pdf")
    before = [x.split("  [")[0].split("  |")[0] for x in structure_tree(source)]
    after = structure_tree(result.output)
    assert [x.split("  [")[0].split("  |")[0] for x in after] == before
    assert any(x.strip() == "Form  | Where we can write to you" for x in after)
    assert not any("Annotation" in x for x in after)


def test_a_changed_value_is_a_fidelity_problem(tmp_path):
    def change(pdf):
        next(f for f in pdf.Root.AcroForm.Fields if f.T == "Text3").V = String("x")

    problems = fidelity(FORM, changed(tmp_path, change)).problems
    assert problems[0] == "1 form field changed: Text3"
