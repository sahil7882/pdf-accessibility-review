"""Fields of a fillable form: what a screen reader calls each one, and where it is read.

The tag writer puts every field in a `Form` tag at the end of the document, described as
"Annotation". Machine checks accept that, but nobody can fill in such a form without seeing it.
Here every field gets a name, and its tag goes to the question it belongs to:

- the name: the reviewer's, else the form's own (/TU) unless it only repeats the field's internal
  name, else the text the author wrote for screen readers in the form's XFA copy, else a button's
  caption, else the words next to the field on the page (in a table: its row and column). All but
  the first two are guesses until a person has checked them, and the export says so;
- radio buttons (one field, several buttons) get a question for the group (/TU) and a name for each
  button (/Alt on its tag). The values the form submits are never changed;
- the place: inside the paragraph, list item or table cell that holds the field's words, else after
  the element nearest above it. The reviewer moves a field with `fields` on an element.

XFA is a second copy of the form that some viewers use instead of the normal one, so names written
here could be ignored. It is removed when the normal form has every field of it. A form that exists
only as XFA cannot be tagged (`refuse_xfa_only`).

Boxes are in the contract's space (displayed page, y up); `index` is the annotation's place in the
page's /Annots, as for links.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
from pikepdf import Array, Dictionary, Name, String

from pdf_accessibility_review.continuations import _is_elem, _kids, pair_parts
from pdf_accessibility_review.from_tags import _display_transform
from pdf_accessibility_review.header_texts import grid_cells
from pdf_accessibility_review.links import _clean, _rect
from pdf_accessibility_review.list_blocks import built_on_pages
from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.wording import count, nr

MAX_FIELD_NAME = 500
# A paragraph longer than this is not the name of the field next to it; its nearest line is.
_LONG = 200

_HIDDEN = 0x02 | 0x20  # annotation flags Hidden and NoView
_READ_ONLY, _REQUIRED = 0x1, 0x2  # field flags
_RADIO, _PUSH = 0x8000, 0x10000
_COMBO = 0x20000

Box = list[float]


class XfaOnlyForm(ValueError):
    """The form exists only as XFA, which nothing but Adobe's programs can show."""


@dataclass
class Place:
    """Where a field's tag goes: `element` is an index in the reviewed elements."""

    element: int
    cell: tuple[int, int] | None = None  # (row, col) in a Table
    item: int | None = None  # in an L
    inside: bool = True  # else right after the element


@dataclass
class Widget:
    page: int
    index: int
    rect: Box  # user space
    bbox: Box  # displayed page
    place: Place | None = None


@dataclass
class Field:
    widgets: list[Widget]  # a field shown in several places has more than one
    kind: str  # text | checkbox | radio | dropdown | list | button | signature
    own: str  # the form's own name for it, "" when it has none or a meaningless one
    described: str = ""  # its tag's /Alt, in a form that is already tagged
    spoken: str = ""  # the XFA copy's text for screen readers
    caption: str = ""  # a button's
    words: str = ""  # from the page
    required: bool = False
    read_only: bool = False
    # Buttons of one group share this: the (page, index) of its first button.
    group: tuple[int, int] | None = None
    question: str = ""  # of the group, on every button
    question_from: str = ""

    @property
    def at(self) -> tuple[int, int]:
        return self.widgets[0].page, self.widgets[0].index

    @property
    def suggestion(self) -> tuple[str, str]:
        """(name, where it comes from) when the reviewer gave nothing."""
        for name, source in (
            (self.own if self.group is None else "", "pdf"),
            (self.described, "pdf"),
            (self.spoken, "spoken"),
            (self.caption, "caption"),
            (self.words, "page"),
        ):
            if name:
                return name[:MAX_FIELD_NAME], source
        return "", ""


@dataclass
class FormReport:
    fields: list[Field] = field(default_factory=list)
    signed: int = 0  # signature fields that hold a signature
    # None (no XFA) | "copy" (every field is in the normal form too) | "partial"
    xfa: str | None = None
    usage_rights: bool = False

    def as_json(self) -> dict:
        names = Counter(f.suggestion[0].lower() for f in self.fields if f.group is None)
        out = []
        for f in self.fields:
            name, source = f.suggestion
            flag = (
                "no-name"
                if not name
                else "same-name"
                if f.group is None and names[name.lower()] > 1
                else None
            )
            out.append(
                {
                    "page": f.at[0],
                    "index": f.at[1],
                    "kind": f.kind,
                    "name": name,
                    "name_from": source,
                    "required": f.required,
                    "read_only": f.read_only,
                    "flag": flag,
                    "group": None
                    if f.group is None
                    else {
                        "page": f.group[0],
                        "index": f.group[1],
                        "question": f.question,
                        "question_from": f.question_from,
                    },
                    "places": [
                        {
                            "page": w.page,
                            "index": w.index,
                            "bbox": w.bbox,
                            "element": w.place.element if w.place else None,
                            "cell": w.place.cell if w.place else None,
                            "item": w.place.item if w.place else None,
                            "inside": bool(w.place and w.place.inside),
                        }
                        for w in f.widgets
                    ],
                }
            )
        return {"fields": out, "signed": self.signed, "xfa": self.xfa}


# --- reading the form ---------------------------------------------------------------------------


def _terminal(widget: Dictionary) -> Dictionary:
    """The field a widget belongs to: itself, or the parent it is one of the widgets of."""
    node = widget
    for _ in range(50):
        parent = node.get("/Parent")
        if "/T" in node or not isinstance(parent, Dictionary):
            break
        node = parent
    return node


def _inherited(node: Dictionary, key: str):
    for _ in range(50):
        if key in node:
            return node[key]
        node = node.get("/Parent")
        if not isinstance(node, Dictionary):
            break
    return None


def _full_name(node: Dictionary) -> str:
    names = []
    for _ in range(50):
        if "/T" in node:
            names.append(str(node.T))
        node = node.get("/Parent")
        if not isinstance(node, Dictionary):
            break
    return ".".join(reversed(names))


def _flags(node: Dictionary, key: str) -> int:
    try:
        return int(_inherited(node, key) or 0)
    except (TypeError, ValueError):
        return 0


def _kind(fld: Dictionary) -> str:
    kind, flags = str(_inherited(fld, "/FT")), _flags(fld, "/Ff")
    if kind == "/Btn":
        return "button" if flags & _PUSH else "radio" if flags & _RADIO else "checkbox"
    if kind == "/Ch":
        return "dropdown" if flags & _COMBO else "list"
    return "signature" if kind == "/Sig" else "text"


def _on_state(widget: Dictionary) -> str | None:
    looks = widget.get("/AP")
    normal = looks.get("/N") if isinstance(looks, Dictionary) else None
    if not isinstance(normal, Dictionary) or isinstance(normal, pikepdf.Stream):
        return None
    return next((k for k in normal if k != "/Off"), None)


def _is_widget(annot) -> bool:
    return isinstance(annot, Dictionary) and annot.get("/Subtype") == Name.Widget


def _own_name(fld: Dictionary) -> str:
    said = _clean(str(fld.get("/TU", "")))
    internal = {_full_name(fld).lower(), str(fld.get("/T", "")).lower()}
    return "" if said.lower() in internal else said


def _acro_form(pdf: pikepdf.Pdf) -> Dictionary | None:
    form = pdf.Root.get("/AcroForm")
    return form if isinstance(form, Dictionary) else None


def _xfa_template(form: Dictionary) -> ET.Element | None:
    xfa = form.get("/XFA")
    data = b""
    if isinstance(xfa, pikepdf.Stream):
        data = xfa.read_bytes()
    elif isinstance(xfa, Array):
        for i in range(0, len(xfa) - 1, 2):
            if str(xfa[i]) == "template" and isinstance(xfa[i + 1], pikepdf.Stream):
                data = xfa[i + 1].read_bytes()
    if not data or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return None  # no form needs a DTD, and one can be made to blow up the parser
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError):
        return None
    if _tag(root) == "template":
        return root
    return next((e for e in root.iter() if _tag(e) == "template"), None)


def _tag(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""


def _xfa_fields(template: ET.Element) -> dict[str, str]:
    """Every field of the XFA copy under the name the normal form gives it, with its text for
    screen readers."""
    out: dict[str, str] = {}

    def said(e: ET.Element) -> str:
        for holder in e:
            if _tag(holder) == "assist":
                for wanted in ("speak", "toolTip"):
                    for a in holder:
                        if _tag(a) == wanted and (
                            text := _clean("".join(a.itertext()))
                        ):
                            return text
        return next(
            (
                text
                for c in e
                if _tag(c) == "caption" and (text := _clean("".join(c.itertext())))
            ),
            "",
        )

    def walk(node: ET.Element, path: str, seen: Counter) -> None:
        for e in node:
            kind = _tag(e)
            if kind not in ("subform", "subformSet", "exclGroup", "area", "field"):
                continue
            if e.get("presence") in ("hidden", "inactive"):
                continue
            name = e.get("name")
            if not name:  # adds nothing to the names of what is in it
                if kind != "field":
                    walk(e, path, seen)
                continue
            full = f"{path}.{name}[{seen[name]}]".lstrip(".")
            seen[name] += 1
            if kind == "field":
                out[full] = said(e)
            else:
                if (
                    kind == "exclGroup"
                ):  # a radio field: the normal form knows it by name
                    out[full] = said(e)
                walk(e, full, Counter())

    walk(template, "", Counter())
    return out


def _widgets_exist(pdf: pikepdf.Pdf) -> bool:
    return any(_is_widget(a) for p in pdf.pages for a in p.obj.get("/Annots") or [])


def refuse_xfa_only(path: Path) -> None:
    """Raise XfaOnlyForm for a form whose pages exist only as XFA: its PDF pages hold nothing but
    a "please wait" note, so tagging them would help nobody."""
    with pikepdf.open(path) as pdf:
        form = _acro_form(pdf)
        if form is None or "/XFA" not in form:
            return
        if pdf.Root.get("/NeedsRendering") is True or not _widgets_exist(pdf):
            raise XfaOnlyForm(
                "This form exists only in Adobe's XFA format, which can't be tagged. Ask its "
                "author for a normal PDF form, or print it to PDF to tag it as a document."
            )


@one_at_a_time
def read_fields(path: Path, elements: list[dict] | None = None) -> FormReport:
    """The visible fields of a form in page order, with a name for each and, given the reviewed
    `elements`, the place of its tag."""
    report = FormReport()
    with pikepdf.open(path) as pdf:
        form = _acro_form(pdf)
        rights = pdf.Root.get("/Perms")
        report.usage_rights = isinstance(rights, Dictionary) and any(
            k in rights for k in ("/UR", "/UR3")
        )
        if form is None:
            return report
        template = _xfa_template(form) if "/XFA" in form else None
        spoken = _xfa_fields(template) if template is not None else {}
        names: set[str] = set()
        doc = pdfium.PdfDocument(str(path))
        try:
            found: dict[tuple, Field] = {}
            groups = _groups(pdf)
            tags = _form_tags(pdf)
            for no, page in enumerate(pdf.pages, 1):
                annots = page.obj.get("/Annots") or []
                if not any(_is_widget(a) for a in annots):
                    continue
                pdfium_page = doc[no - 1]
                display = _display_transform(pdfium_page)
                for i, a in enumerate(annots):
                    if not _is_widget(a):
                        continue
                    fld = _terminal(a)
                    full = _full_name(fld)
                    names.add(full)
                    rect = _rect(a)
                    if (
                        rect is None
                        or int(a.get("/F", 0)) & _HIDDEN
                        or rect[2] - rect[0] < 1
                        or rect[3] - rect[1] < 1
                    ):
                        continue
                    widget = Widget(no, i, rect, _to_box(display, rect))
                    key = fld.objgen if fld.is_indirect else (no, i, "direct")
                    if key in found and key not in groups:
                        found[key].widgets.append(widget)
                        continue
                    f = Field([widget], _kind(fld), _own_name(fld))
                    flags = _flags(fld, "/Ff")
                    f.required, f.read_only = (
                        bool(flags & _REQUIRED),
                        bool(flags & _READ_ONLY),
                    )
                    f.spoken = spoken.get(full, "")
                    alt = _clean(str(tags.get(a.objgen, {}).get("/Alt", "")))
                    f.described = "" if alt == "Annotation" else alt
                    if key in groups:
                        first = found.setdefault(key, f)
                        f.group = first.at
                        # Its text describes the whole group.
                        f.question = f.own or f.spoken
                        f.question_from = (
                            "pdf" if f.own else "spoken" if f.spoken else ""
                        )
                        f.spoken = ""
                    else:
                        found[key] = f
                    look = a.get("/MK")
                    if f.kind == "button" and isinstance(look, Dictionary):
                        f.caption = _clean(str(look.get("/CA", "")))
                    report.fields.append(f)
            lines = {
                no: _lines(doc[no - 1])
                for no in {w.page for f in report.fields for w in f.widgets}
            }
        finally:
            doc.close()
        report.signed = _count_signed(form)
        if "/XFA" in form:
            names |= _all_names(form)
            report.xfa = (
                "copy" if template is not None and set(spoken) <= names else "partial"
            )
    _Page.name_all(report.fields, lines, elements or [])
    return report


def _groups(pdf: pikepdf.Pdf) -> set[tuple]:
    """Fields whose widgets are different answers: radio buttons, and checkboxes built the same
    way."""
    states: dict[tuple, set] = defaultdict(set)
    for page in pdf.pages:
        for a in page.obj.get("/Annots") or []:
            if _is_widget(a):
                fld = _terminal(a)
                if fld.is_indirect and _kind(fld) in ("radio", "checkbox"):
                    states[fld.objgen].add(_on_state(a))
    return {key for key, on in states.items() if len(on) > 1}


def _walk_fields(form: Dictionary):
    stack = [f for f in form.get("/Fields") or [] if isinstance(f, Dictionary)]
    seen: set[tuple] = set()
    while stack:
        node = stack.pop()
        if node.is_indirect:
            if node.objgen in seen:
                continue
            seen.add(node.objgen)
        yield node
        stack += [k for k in node.get("/Kids") or [] if isinstance(k, Dictionary)]


def _all_names(form: Dictionary) -> set[str]:
    return {_full_name(n) for n in _walk_fields(form)}


def _count_signed(form: Dictionary) -> int:
    return sum(1 for n in _walk_fields(form) if n.get("/FT") == Name.Sig and "/V" in n)


def _to_box(display, r: Box) -> Box:
    (ax, ay), (bx, by) = display(r[0], r[1]), display(r[2], r[3])
    return [round(v, 2) for v in (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))]


# --- the words next to a field ------------------------------------------------------------------


@dataclass
class _Line:
    box: Box
    text: str


def _lines(page) -> list[_Line]:
    """The runs of text on a page, joined along a line where they (nearly) touch."""
    textpage = page.get_textpage()
    display = _display_transform(page)
    runs = []
    for i in range(textpage.count_rects()):
        rect = textpage.get_rect(i)
        text = _clean(textpage.get_text_bounded(*rect))
        if text:
            runs.append(_Line(_to_box(display, list(rect)), text))
    runs.sort(key=lambda r: (-round(r.box[1]), r.box[0]))
    lines: list[_Line] = []
    for r in runs:
        last = lines[-1] if lines else None
        if (
            last
            and abs(last.box[1] - r.box[1]) < 3
            and -1 <= r.box[0] - last.box[2] < 8
        ):
            last.box = _union([last.box, r.box])
            last.text += ("" if r.text[0] in ".,;:)" else " ") + r.text
        else:
            lines.append(_Line(list(r.box), r.text))
    return [x for x in lines if any(c.isalnum() for c in x.text)]


def _union(boxes: list[Box]) -> Box:
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def _middle(b: Box) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _holds(b: Box | None, x: float, y: float, slack: float = 1.0) -> bool:
    return (
        b is not None
        and b[0] - slack <= x <= b[2] + slack
        and b[1] - slack <= y <= b[3] + slack
    )


def _shared(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def _tidy(text: str) -> str:
    """Words as a name: without the dots or line that lead to the field, and the colon."""
    text = re.sub(r"(?:\s*[._…]){3,}\s*", " ", text)
    return " ".join(text.split()).strip().rstrip(":").strip()


class _Page:
    """The fields, lines and reviewed elements of one page."""

    def __init__(self, lines: list[_Line], elements: list[tuple[int, dict]], boxes):
        self.elements = elements
        self.boxes: list[Box] = boxes
        # A scan read by us has its words only in the elements.
        self.lines = lines or [
            _Line(p["bbox"], p["text"])
            for _, e in elements
            for p in (e.get("items") or [e])
            if p.get("bbox") and p.get("text")
        ]

    @classmethod
    def name_all(cls, fields, lines, elements) -> None:
        pages: dict[int, _Page] = {}
        for no, on_page in lines.items():
            pages[no] = cls(
                on_page,
                [(i, e) for i, e in enumerate(elements) if e.get("page") == no],
                [w.bbox for f in fields for w in f.widgets if w.page == no],
            )
        chosen = {
            (e["page"], index): i
            for i, e in enumerate(elements)
            for index in e.get("fields") or []
        }
        picked: list[tuple[Field, Widget, _Line | None]] = []
        users: dict[int, set[int]] = defaultdict(set)  # element or item -> its lines
        # Tick boxes first: the words next to one do not name the field below them as well.
        ticks: set[int] = set()
        for f in sorted(fields, key=lambda f: f.kind not in ("checkbox", "radio")):
            tick = f.kind in ("checkbox", "radio")
            for w in f.widgets:
                page = pages[w.page]
                line = page.near(w.bbox, tick, taken=frozenset() if tick else ticks)
                if tick and line is not None:
                    ticks.add(id(line))
                picked.append((f, w, line))
                if line is not None and (home := page.home(line)):
                    users[id(home[1])].add(id(line))
        by_group: dict[tuple, list[tuple[Field, Widget, _Line | None]]] = defaultdict(
            list
        )
        for f, w, line in picked:
            page = pages[w.page]
            table = page.table_at(w.bbox, elements)
            home = page.home(line) if line is not None else None
            words = ""
            if table is not None:
                words = table[1]
            if not words and line is not None:
                words = line.text
                whole = (home[1].get("text") or "") if home else ""
                if whole and len(whole) <= _LONG and len(users[id(home[1])]) == 1:
                    words = whole
            if w is f.widgets[0]:
                f.words = _tidy(words)
            i = chosen.get((w.page, w.index))
            w.place = (
                page.place_in(i, elements[i], w.bbox)
                if i is not None
                else table[0]
                if table is not None
                else home[0]
                if home is not None
                else page.place_near(w.bbox)
            )
            if f.group is not None:
                by_group[f.group].append((f, w, line))
        for members in by_group.values():
            if any(f.question for f, _, _ in members):
                said = next(f for f, _, _ in members if f.question)
                question, source = said.question, said.question_from
            else:
                no = members[0][1].page
                here = [(w, line) for _, w, line in members if w.page == no]
                line = pages[no].near(
                    _union([w.bbox for w, _ in here]),
                    False,
                    above=30,
                    skip={id(x) for _, x in here if x is not None},
                )
                question = _tidy(line.text) if line is not None else ""
                source = "page" if question else ""
            for f, _, _ in members:
                f.question, f.question_from = question[:MAX_FIELD_NAME], source

    def near(
        self,
        box: Box,
        tick: bool,
        above: float = 14,
        skip: set[int] = frozenset(),
        taken: set[int] = frozenset(),
    ) -> _Line | None:
        """The line of text that names the field at `box`. Next to a tick box it stands on the
        right, for other fields on the left or right above."""
        x0, y0, x1, y1 = box

        def blocked(a: Box, b: Box) -> bool:  # another field in between
            xs = sorted((max(a[0], b[0]), min(a[2], b[2])))
            ys = sorted((max(a[1], b[1]), min(a[3], b[3])))
            return any(
                _shared(*xs, o[0], o[2]) > 1 and _shared(*ys, o[1], o[3]) > 1
                for o in self.boxes
            )

        found: dict[str, list[tuple[float, _Line]]] = defaultdict(list)
        for line in self.lines:
            b = line.box
            if id(line) in skip:
                continue
            level = _shared(y0, y1, b[1], b[3]) > 0.4 * min(y1 - y0, b[3] - b[1])
            if level:
                if -3 <= (gap := x0 - b[2]):
                    side = "left"
                elif -3 <= (gap := b[0] - x1):
                    side = "right"
                else:
                    continue
            elif _shared(x0, x1, b[0], b[2]) > 0 and id(line) not in taken:
                if -4 <= (gap := b[1] - y1):
                    side = "above"
                elif -4 <= (gap := y0 - b[3]):
                    side = "below"
                else:
                    continue
            else:
                continue
            if gap <= 200 and not blocked(box, b):
                found[side].append((max(gap, 0.0), line))
        best = {s: min(c, key=lambda c: c[0]) for s, c in found.items()}

        def within(side: str, most: float) -> bool:
            return side in best and best[side][0] <= most

        if tick:
            order = (("right", 20), ("left", 40), ("above", 12))
        elif within("above", 8) and not within("left", 15):
            order = (("above", 8),)
        else:
            order = (
                ("left", 60), ("above", above), ("left", 200), ("right", 15), ("below", 12)
            )  # fmt: skip
        return next((best[s][1] for s, most in order if within(s, most)), None)

    def home(self, line: _Line) -> tuple[Place, dict] | None:
        """The element (or list item) a line of text is part of."""
        x, y = _middle(line.box)
        for i, e in self.elements:
            if e["type"] == "L":
                for k, item in enumerate(e.get("items") or []):
                    if _holds(item.get("bbox"), x, y):
                        return Place(i, item=k), item
            elif e["type"] in ("P", "H") and _holds(e["bbox"], x, y):
                return Place(i, inside=e["type"] == "P"), e
        return None

    def table_at(self, box: Box, elements: list[dict]) -> tuple[Place, str] | None:
        """The table cell a field stands in, and its name from the row and the column."""
        x, y = _middle(box)
        for i, e in self.elements:
            if e["type"] != "Table" or not _holds(e["bbox"], x, y):
                continue
            slot = _slot(e, x, y)
            if slot is None:
                return Place(i, inside=False), ""
            return Place(i, cell=slot), _row_and_column(elements, i, *slot)
        return None

    def place_in(self, i: int, e: dict, box: Box) -> Place:
        """The reviewer's choice; in a table or list, the cell or item nearest to the field."""
        x, y = _middle(box)
        if e["type"] == "Table":
            slot = _slot(e, x, y)
            return Place(i, cell=slot, inside=slot is not None)
        items = e.get("items") or []
        if e["type"] == "L" and items:
            near = min(
                range(len(items)),
                key=lambda k: abs(_middle(items[k].get("bbox") or e["bbox"])[1] - y),
            )
            return Place(i, item=near)
        return Place(i, inside=e["type"] == "P")

    def place_near(self, box: Box) -> Place | None:
        """No words of its own: after the nearest element that is not below it."""
        x, y = _middle(box)
        above = [(i, e) for i, e in self.elements if e["bbox"][3] >= box[1]]
        if not above:
            return None

        def away(e: dict) -> float:
            b = e["bbox"]
            return max(b[1] - y, 0.0) + max(b[0] - x, x - b[2], 0.0) / 20

        return Place(min(above, key=lambda p: away(p[1]))[0], inside=False)


def _slot(table: dict, x: float, y: float) -> tuple[int, int] | None:
    """The (row, col) of a table's grid at a point. Empty cells have no box of their own, so the
    rows and columns are taken from the cells that have one."""

    def bands(at: str, span: str, lo: int, hi: int) -> dict[int, list[float]]:
        out: dict[int, list[float]] = {}
        for c in table.get("cells") or []:
            if c.get("bbox") and c.get(span, 1) == 1:
                a, b = c["bbox"][lo], c["bbox"][hi]
                old = out.setdefault(c[at], [a, b])
                old[0], old[1] = min(old[0], a), max(old[1], b)
        return out

    def pick(found: dict[int, list[float]], v: float) -> int | None:
        return min(
            found,
            key=lambda k: max(found[k][0] - v, v - found[k][1], 0.0),
            default=None,
        )

    for c in table.get("cells") or []:
        if _holds(c.get("bbox"), x, y, 0.0):
            return c["row"], c["col"]
    row = pick(bands("row", "row_span", 1, 3), y)
    col = pick(bands("col", "col_span", 0, 2), x)
    return None if row is None or col is None else (row, col)


def _row_and_column(elements: list[dict], i: int, row: int, col: int) -> str:
    cells = elements[i].get("cells") or []

    def text(c: dict) -> str:
        return _tidy(c.get("text") or c.get("header_text") or "")

    def covers(c: dict, at: str, span: str, v: int) -> bool:
        return c[at] <= v < c[at] + c.get(span, 1)

    if any(
        covers(c, "row", "row_span", row) and covers(c, "col", "col_span", col) and text(c)
        for c in cells
    ):  # fmt: skip
        return ""  # words of its own in the cell: the line next to the field says it better
    left = [
        c
        for c in cells
        if covers(c, "row", "row_span", row) and c["col"] < col and text(c)
    ]
    heads = [c for c in left if c.get("header") == "row"] or left
    names = [text(max(heads, key=lambda c: c["col"]))] if heads else []
    # The header row of a table that runs over pages is in its first part.
    parts = [elements[i]]
    if elements[i].get("continues"):
        for e in reversed(elements[:i]):
            if e["type"] == "Table":
                parts.append(e)
                if not e.get("continues"):
                    break
    for part in parts:
        columns = [
            text(c)
            for c in part.get("cells") or []
            if c.get("header") == "column"
            and covers(c, "col", "col_span", col)
            and (part is not elements[i] or c["row"] < row)
            and text(c)
        ]
        if columns:
            names += columns
            break
    return ", ".join(names)


# --- what the reviewer said ---------------------------------------------------------------------


def fields_problem(fields: object, pages: int) -> str | None:
    """Why a reviewed document's `fields` is not valid, or None."""
    if not isinstance(fields, list):
        return "'fields' must be a list"
    seen = set()
    for i, c in enumerate(fields):
        if not isinstance(c, dict):
            return f"field {nr(i)} is not an object"
        page, index = c.get("page"), c.get("index")
        if type(page) is not int or not 1 <= page <= pages:
            return f"field {nr(i)}: page {page!r} is not in 1..{pages}"
        if type(index) is not int or index < 0:
            return f"field {nr(i)}: index must be 0 or more"
        said = [c[k] for k in ("name", "question") if c.get(k) is not None]
        if not said:
            return f"field {nr(i)}: give a name, a question, or both"
        if any(
            not isinstance(t, str) or not t.strip() or len(t) > MAX_FIELD_NAME
            for t in said
        ):
            return f"field {nr(i)}: name and question must be 1 to {MAX_FIELD_NAME} characters"
        if (page, index) in seen:
            return f"field {nr(i)}: page {page}, index {index} is given twice"
        seen.add((page, index))
    return None


def element_fields_problem(elements: list) -> str | None:
    """Why the `fields` on the elements are not valid, or None: a field is in one place only."""
    seen = set()
    for i, e in enumerate(elements):
        if not isinstance(e, dict) or "fields" not in e:
            continue
        indexes = e["fields"]
        if not isinstance(indexes, list) or any(
            type(k) is not int or k < 0 for k in indexes
        ):
            return f"element {nr(i)}: fields must be a list of numbers (0 or more)"
        if not isinstance(e.get("page"), int):
            continue  # said with the element's other problems
        for k in indexes:
            if (e.get("page"), k) in seen:
                return f"element {nr(i)}: field {k} of page {e.get('page')} is placed twice"
            seen.add((e.get("page"), k))
    return None


# --- writing ------------------------------------------------------------------------------------


@dataclass
class _Host:
    elem: Dictionary
    inside: bool


@dataclass
class FieldTargets:
    hosts: dict[tuple[int, int], _Host] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


@dataclass
class FieldResult:
    lines: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    unchecked: int = 0  # fields with a suggested name


def hosts_of(report: FormReport) -> set[int]:
    """The elements some field goes into, which the writer has to record in its map."""
    return {
        w.place.element for f in report.fields for w in f.widgets if w.place is not None
    }


def find_hosts(
    pdf: pikepdf.Pdf, parts: list[dict], elements: list[dict], report: FormReport
) -> FieldTargets:
    """Pair the place of every field with its structure element. Call before the page parts of
    tables and lists are merged."""
    result = FieldTargets()
    wanted = hosts_of(report)
    if not wanted:
        return result
    single = {
        "P": built_on_pages(pdf, "/P"),
        "Figure": built_on_pages(pdf, "/Figure"),
        "H": built_on_pages(pdf, *(f"/H{n}" for n in range(1, 7))),
    }
    whole: dict[int, Dictionary] = {}
    for kind in ("Table", "L"):
        same = [p for p in parts if p["type"] == kind]
        found, problems = pair_parts(pdf, same) if same else ({}, [])
        if not problems:
            whole.update(found)
    for p in parts:
        if p["index"] in wanted and p["type"] in single:
            built = single[p["type"]].get(p["page"], [])
            if len(built) == p["of"]:
                whole[p["index"]] = built[p["nth"]]
    cells: dict[int, dict] = {}
    for f in report.fields:
        for w in f.widgets:
            if w.place is None:
                continue
            i, elem = w.place.element, whole.get(w.place.element)
            host = None
            if elem is not None and w.place.cell is not None:
                e = elements[i]
                offset = (e.get("repeat_header_rows") or 0) if e.get("continues") else 0
                grid = cells.setdefault(i, grid_cells(elem))
                cell = grid.get((w.place.cell[0] - offset, w.place.cell[1]))
                host = _Host(cell, True) if cell is not None else _Host(elem, False)
            elif elem is not None and w.place.item is not None:
                items = [k for k in _kids(elem) if _is_elem(k) and k.S == Name.LI]
                if len(items) == len(elements[i].get("items") or []):
                    item = items[w.place.item]
                    body = next(
                        (k for k in _kids(item) if _is_elem(k) and k.S == Name.LBody),
                        None,
                    )
                    host = _Host(body, True) if body is not None else None
                host = host or _Host(elem, False)
            elif elem is not None:
                host = _Host(elem, w.place.inside)
            if host is None:
                result.skipped.append(
                    f"page {w.page}: a field is read at the end of the document: element "
                    f"{nr(i)}, where it belongs, was not found in the tagged file"
                )
            else:
                result.hosts[(w.page, w.index)] = host
    return result


# Tags that can hold a field between other content; and those that can hold only certain tags, or
# whose own description is read instead of what is in them.
_HOLDS_FIELD = {"/P", "/LBody", "/TD", "/TH"}
_CLOSED = {
    "/Table", "/TR", "/THead", "/TBody", "/TFoot", "/L", "/LI", "/TOC", "/TOCI", "/Figure",
    "/Formula", "/P", "/Reference", "/Code", "/Caption",
}  # fmt: skip


def _form_tags(pdf: pikepdf.Pdf) -> dict[tuple, Dictionary]:
    """Widget -> its Form element."""
    root = pdf.Root.get("/StructTreeRoot")
    out: dict[tuple, Dictionary] = {}
    stack = [root] if isinstance(root, Dictionary) else []
    seen: set[tuple] = set()
    while stack:
        node = stack.pop()
        if node.is_indirect:
            if node.objgen in seen:
                continue
            seen.add(node.objgen)
        for kid in _kids(node):
            if _is_elem(kid):
                stack.append(kid)
            elif (
                isinstance(kid, Dictionary)
                and kid.get("/Type") == Name.OBJR
                and node.get("/S") == Name.Form
                and "/Obj" in kid
            ):
                out[kid.Obj.objgen] = node
    return out


def _take_out(elem: Dictionary) -> None:
    parent = elem.P
    parent.K = Array(
        [
            k
            for k in _kids(parent)
            if not (_is_elem(k) and k.is_indirect and k.objgen == elem.objgen)
        ]
    )


def _put(elem: Dictionary, host: _Host, last_after: dict[tuple, Dictionary]) -> None:
    _take_out(elem)
    if host.inside and str(host.elem.S) in _HOLDS_FIELD:
        kids = _kids(host.elem)
        # Before a list nested in the same item: the field belongs to the item's own words.
        at = next(
            (i for i, k in enumerate(kids) if _is_elem(k) and k.S == Name.L), len(kids)
        )
        kids.insert(at, elem)
        host.elem.K, elem.P = Array(kids), host.elem
        return
    node = host.elem
    while str(node.P.get("/S")) in _CLOSED:
        node = node.P
    before = last_after.get(node.objgen, node)
    kids = _kids(node.P)
    at = next(
        i for i, k in enumerate(kids) if _is_elem(k) and k.objgen == before.objgen
    )
    kids.insert(at + 1, elem)
    node.P.K, elem.P = Array(kids), node.P
    last_after[node.objgen] = elem


def _reading_order(widgets: list[Widget]) -> list[Widget]:
    """Down the page, and along each row."""
    rows: list[list[Widget]] = []
    for w in sorted(widgets, key=lambda w: (w.page, -_middle(w.bbox)[1])):
        last = rows[-1][0] if rows else None
        if (
            last is not None
            and last.page == w.page
            and _shared(last.bbox[1], last.bbox[3], w.bbox[1], w.bbox[3])
            > 0.5 * min(last.bbox[3] - last.bbox[1], w.bbox[3] - w.bbox[1])
        ):
            rows[-1].append(w)
        else:
            rows.append([w])
    return [w for row in rows for w in sorted(row, key=lambda w: w.bbox[0])]


def write_fields(
    pdf: pikepdf.Pdf,
    report: FormReport,
    chosen: list[dict] | None,
    targets: FieldTargets | None,
) -> FieldResult:
    """Name every field of the tagged `pdf` and move its tag to its place. `report` is
    `read_fields` of the original; `chosen` the reviewer's names. Without `targets` (existing tags
    are kept) only names are written. Call after every other move."""
    result = FieldResult(skipped=list(targets.skipped) if targets else [])
    form = _acro_form(pdf)
    if report.fields and form is not None:
        _write_names(pdf, report, chosen, targets, result)
    if form is not None and "/XFA" in form:
        if report.xfa == "copy":
            del form["/XFA"]
            result.lines.append(
                "the second copy of the form (XFA) was removed: some viewers would use it and "
                "ignore the names"
            )
        else:
            result.skipped.append(
                "the second copy of the form (XFA) was kept, because it has fields the normal "
                "form lacks. Viewers that use it ignore the names given here"
            )
    rights = pdf.Root.get("/Perms")
    if report.usage_rights and isinstance(rights, Dictionary):
        for key in ("/UR", "/UR3"):
            if key in rights:
                del rights[key]
        if not list(rights.keys()):
            del pdf.Root["/Perms"]
            if form is not None and not report.signed and "/SigFlags" in form:
                del form["/SigFlags"]
        result.lines.append(
            "Adobe's signature for extra Reader features was removed: any change makes it invalid"
        )
    if report.signed:
        result.skipped.append(
            f"WARNING the PDF was digitally signed ({count(report.signed, 'signature')}): "
            "tagging changes the file, so a signature is no longer valid in this copy"
        )
    return result


def _write_names(pdf, report, chosen, targets, result) -> None:
    given = {(c["page"], c["index"]): c for c in chosen or []}
    questions = {
        at: " ".join(c["question"].split())
        for at, c in given.items()
        if c.get("question")
    }
    tags = _form_tags(pdf)
    done: Counter[str] = Counter()
    nameless: list[int] = []
    asked: set[tuple[int, int]] = set()
    no_question: list[int] = []
    tag_of: dict[tuple[int, int], Dictionary] = {}
    for f in report.fields:
        reviewed = " ".join((given.pop(f.at, {}).get("name") or "").split())
        name, source = (reviewed, "reviewer") if reviewed else f.suggestion
        annots = []
        for w in f.widgets:
            on_page = pdf.pages[w.page - 1].obj.get("/Annots") or []
            a = on_page[w.index] if w.index < len(on_page) else None
            rect = _rect(a) if _is_widget(a) else None
            same = rect is not None and all(
                abs(p - q) < 0.5 for p, q in zip(rect, w.rect, strict=True)
            )
            annots.append(a if same else None)
        if any(a is None for a in annots):
            result.skipped.append(
                f'page {f.at[0]}: the field "{name}" was not found in the tagged file; its '
                "name was not written"
            )
            continue
        fld = _terminal(annots[0])
        if f.group is not None and f.group not in asked:
            asked.add(f.group)
            question = questions.get(f.group) or f.question
            if question:
                fld.TU = String(question)
            else:
                no_question.append(f.at[0])
        if name and f.group is None:
            fld.TU = String(name)
        for w, a in zip(f.widgets, annots, strict=True):
            if str(a.get("/Contents", "")) == "Annotation":
                del a["/Contents"]  # the writer's
            tag = tags.get(a.objgen)
            if tag is None:
                continue
            tag_of[(w.page, w.index)] = tag
            if name and f.group is not None:
                tag.Alt = String(name)
            elif "/Alt" in tag and (name or str(tag.Alt) == "Annotation"):
                del tag["/Alt"]  # it would be read instead of the name, or says nothing
        if name:
            done[source] += 1
        else:
            nameless.append(f.at[0])
    # What is left names no field, or a widget that is not the first of its field.
    for (page, _), c in given.items():
        result.skipped.append(
            f'page {page}: no field for the name "{c.get("name") or c.get("question")}"; it '
            "was not written"
        )
    result.unchecked = done["spoken"] + done["caption"] + done["page"]
    unchecked = ", not checked by a person"
    for key, line in (
        ("reviewer", "{} named by the reviewer"),
        ("pdf", "{} kept the form's own name"),
        ("spoken", "{} named by the form's text for screen readers" + unchecked),
        ("caption", "{} named by the caption on the button" + unchecked),
        ("page", "{} named by the words next to it" + unchecked),
    ):
        if n := done[key]:
            said = line.format(count(n, "field"))
            result.lines.append(
                said.replace("next to it", "next to them") if n > 1 else said
            )
    for pages, one, many, why in (
        (nameless, "field", None, "a screen reader cannot say what to fill in"),
        (
            no_question,
            "group of buttons",
            "groups of buttons",
            "only the answers are read, not what they answer",
        ),
    ):
        if pages:
            where = ", ".join(str(p) for p in sorted(set(pages)))
            what = "a name" if one == "field" else "a question"
            result.skipped.append(
                f"WARNING {count(len(pages), one, many)} without {what} "
                f"(page {where}): {why}"
            )
    if targets is None:
        return
    placed = 0
    after: dict[tuple, Dictionary] = {}
    for w in _reading_order([w for f in report.fields for w in f.widgets]):
        host, tag = targets.hosts.get((w.page, w.index)), tag_of.get((w.page, w.index))
        if host is not None and tag is not None:
            _put(tag, host, after)
            placed += 1
    if placed:
        result.lines.append(
            f"{count(placed, 'field')} read where the page has "
            f"{'it' if placed == 1 else 'them'}, not at the end"
        )


# --- checks -------------------------------------------------------------------------------------

_STATE = (
    "/FT", "/Ff", "/V", "/DV", "/AS", "/F", "/MaxLen", "/Opt", "/A", "/AA", "/DA", "/Q",
)  # fmt: skip


def _plain(value, depth: int = 0) -> object:
    if isinstance(value, pikepdf.Stream):
        return value.read_bytes()
    if isinstance(value, Dictionary):
        if depth > 4 or value.get("/Type") in (Name.Page, Name.Annot):
            return "..."
        # /P and /Parent lead back into the document.
        return {
            k: _plain(v, depth + 1)
            for k, v in value.items()
            if k not in ("/P", "/Parent", "/Kids")
        }
    if isinstance(value, Array):
        return [_plain(v, depth + 1) for v in value]
    return str(value)


def field_states(path: Path) -> dict[str, list]:
    """What each field holds and does, by its full name: everything export must not change."""
    out: dict[str, list] = defaultdict(list)
    with pikepdf.open(path) as pdf:
        form = _acro_form(pdf)
        for node in _walk_fields(form) if form is not None else ():
            out[_full_name(node)].append(
                {k: _plain(node[k]) for k in _STATE if k in node}
            )
    return dict(out)


@one_at_a_time
def drop_shown_values(path: Path, blocks: list) -> list:
    """The detected blocks without those that are only what a field shows (the chosen entry of a
    dropdown): the field says it itself, and the page has no such text to tag."""
    with pikepdf.open(path) as pdf:
        if _acro_form(pdf) is None or not _widgets_exist(pdf):
            return blocks
        rects = {
            no: [
                r
                for a in p.obj.get("/Annots") or []
                if _is_widget(a) and (r := _rect(a))
            ]
            for no, p in enumerate(pdf.pages, 1)
        }
    doc = pdfium.PdfDocument(str(path))
    try:
        pages = {no: doc[no - 1] for no, r in rects.items() if r}
        lines = {no: _lines(page) for no, page in pages.items()}
        boxes = {
            no: [_to_box(_display_transform(page), r) for r in rects[no]]
            for no, page in pages.items()
        }
    finally:
        doc.close()

    def shown(b) -> bool:
        if b.page not in boxes or not b.text.strip() or b.cells:
            return False
        area = max(1e-6, (b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1]))
        return any(
            max(0.0, _shared(b.bbox[0], b.bbox[2], f[0], f[2]))
            * max(0.0, _shared(b.bbox[1], b.bbox[3], f[1], f[3]))
            >= 0.8 * area
            for f in boxes[b.page]
        ) and not any(_holds(b.bbox, *_middle(x.box)) for x in lines[b.page])

    return [b for b in blocks if not shown(b)]
