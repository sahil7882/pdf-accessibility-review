"""Tag captions, notes, quotes, code and formulas as what they are, not as plain P and Figure.

In the reviewed document such an element is a P with a `role` (Caption, Note, BlockQuote, Code) or
a Figure with the role Formula. The tagging engine has no objects for these, so the writer builds
the P or Figure and records it in its map (`role`, and its place among those built on its page).
Here, after tagging, that structure element gets its tag, in the form PDF 1.7 gives it:

- Caption: of a table, the first or last child of its Table (`table_of_caption`). Any other
  caption stays a sibling of what it describes: a figure's alternative text replaces everything
  inside the Figure, so a caption in there would never be read.
- Note: with an ID of its own, which PDF/UA-1 requires.
- BlockQuote: holds the paragraphs; quoted paragraphs that follow each other are one quote.
- Code: an inline tag, so it goes inside a P.
- TOC: a list whose items are the entries of a table of contents. L becomes TOC, LI TOCI, and the
  item's body the Reference that holds the entry's text and link; a nested list moves out of the
  body, into the TOCI.
- Formula: described by its alternative text, like a figure.

Elements are found before the page parts of tables are merged and changed after the other moves.
One that cannot be identified with certainty stays what it was built as, and the result says why.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.continuations import _is_elem, _kids, pair_parts
from pdf_accessibility_review.list_blocks import built_on_pages
from pdf_accessibility_review.table_headers import Ids
from pdf_accessibility_review.wording import count, nr

TEXT_ROLES = ("Caption", "Note", "BlockQuote", "Code")
FIGURE_ROLES = ("Formula",)
_ROLES = {"P": TEXT_ROLES, "Figure": FIGURE_ROLES, "L": ("TOC",)}
# What the body of an entry may hold besides its text.
_IN_ENTRY = {"/L", "/P", "/Link", "/Span", "/Reference"}
# "Figure 3", "Fig. 3", "Figura 3", "Abb. 3": not the caption of a table, wherever it stands.
_OF_FIGURE = re.compile(r"\s*(fig|abb)", re.IGNORECASE)


def role_problem(e: dict) -> str | None:
    """Why an element's `role` is malformed, or None."""
    role = e.get("role")
    if role is None or role in _ROLES.get(e.get("type"), ()):
        return None
    return f"role {role!r} does not go with type {e.get('type')!r}"


def _gap(a: list[float], b: list[float]) -> float:
    """The distance between two boxes, up or down the page."""
    return max(0.0, a[1] - b[3], b[1] - a[3])


def table_of_caption(elements: list[dict], i: int) -> int | None:
    """The table that caption `i` belongs to: the one right before or after it in reading order,
    on its page and not further away than a figure on the other side. None for the caption of
    something else, or one between the page parts of a table, where it can be neither the first nor
    the last thing in it. (The review screen has the same rule: `tableOfCaption`.)"""
    e = elements[i]
    if _OF_FIGURE.match(e.get("text") or ""):
        return None
    near = [
        j
        for j in (i - 1, i + 1)
        if 0 <= j < len(elements)
        and elements[j]["type"] in ("Table", "Figure")
        and elements[j]["page"] == e["page"]
        and bool(elements[j].get("in_item")) == bool(e.get("in_item"))
    ]
    if not near:
        return None
    j = min(near, key=lambda j: _gap(e["bbox"], elements[j]["bbox"]))
    if elements[j]["type"] != "Table":
        return None
    part = (
        elements[j]
        if j > i
        else next((x for x in elements[i + 1 :] if x["type"] == "Table"), {})
    )
    return None if part.get("continues") else j


@dataclass
class _Target:
    part: dict  # the writer's map entry
    elem: pikepdf.Dictionary
    table: pikepdf.Dictionary | None = None  # a caption's table
    first: bool = False  # the caption comes before its table


@dataclass
class RoleTargets:
    found: list[_Target] = field(default_factory=list)
    # Tables of contents: (index in `elements`, its L, how many entries were built).
    contents: list[tuple[int, pikepdf.Dictionary, int]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


@dataclass
class RoleResult:
    lines: list[str] = field(default_factory=list)  # one per kind of tag written
    skipped: list[str] = field(default_factory=list)


def _whole(
    pdf: pikepdf.Pdf, parts: list[dict], kind: str
) -> dict[int, pikepdf.Dictionary]:
    """For each Table (or L) part, the element its rows (items) are in once the parts are merged."""
    tables = [p for p in parts if p["type"] == kind]
    elem_of, problems = pair_parts(pdf, tables) if tables else ({}, [])
    if problems:
        return {}
    out: dict[int, pikepdf.Dictionary] = {}
    whole = None
    for p in tables:
        if whole is None or not p["continues"]:
            whole = elem_of[p["index"]]
        out[p["index"]] = whole
    return out


def find_roles(
    pdf: pikepdf.Pdf, parts: list[dict], elements: list[dict]
) -> RoleTargets:
    """Pair every element with a role in the writer's map with its structure element. Call before
    the page parts are merged."""
    result = RoleTargets()
    _find_contents(pdf, parts, elements, result)
    wanted = [p for p in parts if p.get("role")]
    if not wanted:
        return result
    on_page = {t: built_on_pages(pdf, f"/{t}") for t in ("P", "Figure")}
    tables = _whole(pdf, parts, "Table")
    captioned: set[tuple[int, int]] = set()
    for p in wanted:
        built = on_page[p["type"]].get(p["page"], [])
        if len(built) != p["of"]:
            result.skipped.append(
                f"{nr(p['index'])} {p['role']} (page {p['page']}): left a {p['type']}: writer "
                f"built {p['of']} on the page, structure tree has {len(built)}"
            )
            continue
        target = _Target(p, built[p["nth"]])
        if p["role"] == "Caption" and p["index"] < len(elements):
            j = table_of_caption(elements, p["index"])
            table = None if j is None else tables.get(j)
            if table is not None and table.objgen not in captioned:  # a table has one
                captioned.add(table.objgen)
                target.table, target.first = table, j > p["index"]
        result.found.append(target)
    return result


def _find_contents(
    pdf: pikepdf.Pdf, parts: list[dict], elements: list[dict], result: RoleTargets
) -> None:
    chains: list[list[dict]] = []
    for p in parts:
        if p["type"] == "L" and p["continues"] and chains:
            chains[-1].append(p)
        elif p["type"] == "L":
            chains.append([p])
    chains = [
        c
        for c in chains
        if c[0]["index"] < len(elements)
        and elements[c[0]["index"]].get("role") == "TOC"
    ]
    lists = _whole(pdf, parts, "L") if chains else {}
    for chain in chains:
        index = chain[0]["index"]
        if index in lists:
            size = sum(p["size"] for p in chain)
            result.contents.append((index, lists[index], size))
        else:
            result.skipped.append(
                f"{nr(index)} TOC (page {chain[0]['page']}): left a list: it was not found with "
                "certainty in the structure tree"
            )


def _entry_bodies(lst: pikepdf.Dictionary) -> list[pikepdf.Dictionary]:
    """The bodies of a list's items, those of the lists nested in it too."""
    out = []
    for li in _kids(lst):
        for body in _kids(li) if _is_elem(li) else []:
            if _is_elem(body) and body.S == pikepdf.Name.LBody:
                out.append(body)
                for kid in _kids(body):
                    if _is_elem(kid) and kid.S == pikepdf.Name.L:
                        out += _entry_bodies(kid)
    return out


def _to_contents(lst: pikepdf.Dictionary) -> None:
    lst.S = pikepdf.Name.TOC
    if "/A" in lst:  # only the list numbering
        del lst["/A"]
    for li in _kids(lst):
        if not (_is_elem(li) and li.S == pikepdf.Name.LI):
            continue
        li.S = pikepdf.Name.TOCI
        kids = []
        for kid in _kids(li):
            if not (_is_elem(kid) and kid.S == pikepdf.Name.LBody):
                kids.append(kid)
                continue
            own, out = [], []
            for k in _kids(kid):
                block = _is_elem(k) and str(k.S) in ("/L", "/P")
                (out if block else own).append(k)
            if own:
                kid.S = pikepdf.Name.Reference
                kid.K = pikepdf.Array(own)
                kids.append(kid)
            for k in out:
                k.P = li
                if k.S == pikepdf.Name.L:
                    _to_contents(k)
            kids += out
        li.K = pikepdf.Array(kids)


def _place(parent: pikepdf.Dictionary, elem: pikepdf.Dictionary) -> int:
    return next(
        i
        for i, k in enumerate(_kids(parent))
        if _is_elem(k) and k.objgen == elem.objgen
    )


def _wrap(pdf: pikepdf.Pdf, elem: pikepdf.Dictionary, tag: str) -> pikepdf.Dictionary:
    """Put `elem` inside a new `tag` element that takes its place."""
    parent = elem.P
    kids = _kids(parent)
    outer = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.StructElem,
            S=pikepdf.Name(tag),
            P=parent,
            K=pikepdf.Array([elem]),
        )
    )
    kids[_place(parent, elem)] = outer
    parent.K = pikepdf.Array(kids)
    elem.P = outer
    return outer


def _detach(elem: pikepdf.Dictionary) -> None:
    kids = _kids(elem.P)
    del kids[_place(elem.P, elem)]
    elem.P.K = pikepdf.Array(kids)


def apply_roles(pdf: pikepdf.Pdf, targets: RoleTargets) -> RoleResult:
    """Give each element found its tag. Call after the merge and the moves into list items.
    Mutates pdf."""
    result = RoleResult(skipped=list(targets.skipped))
    done: Counter = Counter()
    in_table = 0
    notes = None
    quote: tuple[int, pikepdf.Dictionary, pikepdf.Dictionary] | None = None
    for t in targets.found:
        role, elem = t.part["role"], t.elem
        done[role] += 1
        if role == "BlockQuote":
            index = t.part["index"]
            if (
                quote is not None
                and quote[0] == index - 1
                and quote[2].objgen == elem.P.objgen
                and _place(elem.P, elem) == _place(elem.P, quote[1]) + 1
            ):
                outer, parent = quote[1:]
                _detach(elem)
                outer.K = pikepdf.Array([*_kids(outer), elem])
                elem.P = outer
            else:
                parent = elem.P
                outer = _wrap(pdf, elem, "/BlockQuote")
            quote = (index, outer, parent)
            continue
        elem.S = pikepdf.Name(f"/{role}")
        if role == "Code":
            _wrap(pdf, elem, "/P")
        elif role == "Note":
            notes = notes or Ids(pdf, pdf.Root.StructTreeRoot, "note")
            notes.of(elem)
        elif role == "Caption" and t.table is not None:
            in_table += 1
            _detach(elem)
            kids = _kids(t.table)
            kids.insert(0 if t.first else len(kids), elem)
            t.table.K = pikepdf.Array(kids)
            elem.P = t.table
    for index, lst, size in targets.contents:
        odd = {
            str(k.S)
            for body in _entry_bodies(lst)
            for k in _kids(body)
            if _is_elem(k) and str(k.S) not in _IN_ENTRY
        }
        if odd:
            result.skipped.append(
                f"{nr(index)} TOC: left a list: an entry holds a {', '.join(sorted(odd))[1:]}, "
                "which a table of contents cannot"
            )
            continue
        _to_contents(lst)
        result.lines.append(
            f"{nr(index)}: table of contents with {count(size, 'entry', 'entries')} tagged as TOC"
        )
    for role, one, many in (
        ("Caption", "caption", None),
        ("Note", "note", None),
        ("BlockQuote", "quoted paragraph", None),
        ("Code", "block of code", "blocks of code"),
        ("Formula", "formula", None),
    ):
        if n := done[role]:
            line = f"{count(n, one, many)} tagged as {role}"
            if role == "Caption" and in_table:
                line += f", {in_table} of them inside the table"
            result.lines.append(line)
    return result
