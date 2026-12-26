"""Nested lists: item levels in the contract, and sub-lists in the structure tree.

In the contract a list (L) is a flat sequence of items; each item may carry a `level` (0 when
absent): 0 is the outer list, 1 a list inside the item before it, and so on. The first item of a
list that does not continue another is at level 0, and an item is at most one level deeper than
the item before it.

Proposals: Docling reads a nested list as one flat group, so levels come from the items' left
edges (the indent ladder). Lists read from an existing tag tree keep the depth of their L tags.

Export: the writer builds one flat list per page part, with one LI per item, and records the
level and label of each item it built in OUT.pdf.map.json. After the page parts are merged
(`continuations`), `nest_lists` moves every deeper item into a new L inside the LBody of the item
before it, which is how PDF expresses a nested list. Only structure elements move; every leaf
keeps its marked content, so the ParentTree and the page are untouched. Each list then gets a
ListNumbering attribute from its own labels (the writer derives one for the whole flat list).
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.wording import nr

MAX_LEVEL = (
    7  # eight levels; deeper nesting in a document is almost always a detection error
)
INDENT_TOL = 3.0  # points: left edges this close are the same indent
# points: how much further right an item must start to be one level deeper. Nested lists step in
# by 18 pt or more; items of one list often start a few points apart (a wider label, a box
# taken from the text after the label), which must not read as nesting.
MIN_STEP = 10.0


def level_of(item: dict) -> int:
    v = item.get("level")
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _set_level(item: dict, level: int) -> None:
    if level > 0:
        item["level"] = level
    else:
        item.pop("level", None)


def ladder_of(items: list[dict]) -> list[float]:
    """The left edge of each level, from the first item at that level."""
    ladder: list[float] = []
    for it in items:
        lv = level_of(it)
        if lv == len(ladder):
            ladder.append(it["bbox"][0])
    return ladder


def infer_levels(items: list[dict], ladder: list[float] | None = None) -> list[float]:
    """Set each item's level from its left edge: an item at least MIN_STEP further right than the
    item before it is one level deeper; one back at an earlier indent returns to that level. An
    item that starts higher on the page than the one before is in the next column: it keeps the
    level, and the indents move with the column. `ladder` carries the indents over from the part
    of the list on the page before. Returns the ladder."""
    ladder = list(ladder or [])
    level = len(ladder) - 1
    prev_top: float | None = None
    for it in items:
        x, top = it["bbox"][0], it["bbox"][3]
        new_column = prev_top is not None and top > prev_top + INDENT_TOL
        prev_top = top
        if ladder and new_column:
            shift = x - ladder[level]
            ladder = [lx + shift for lx in ladder[: level + 1]]
        elif not ladder:
            ladder, level = [x], 0
        else:
            match = next(
                (k for k, lx in enumerate(ladder) if abs(lx - x) <= INDENT_TOL), None
            )
            if match is not None:
                level = match
                del ladder[match + 1 :]
            elif x >= ladder[level] + MIN_STEP and level < MAX_LEVEL:
                level += 1
                del ladder[level:]
                ladder.append(x)
            elif x < ladder[0]:
                # Further left than the outer list so far (a part that started inside a nested
                # list): the outer list starts here, and later items are measured from it.
                ladder, level = [x], 0
            else:  # between two indents: the nearest one to its left
                level = max(k for k, lx in enumerate(ladder) if lx < x)
                del ladder[level + 1 :]
        _set_level(it, level)
    return ladder


# A bullet or enumerator alone: "•", "·", "o", "-", "1.", "a)", "(iv)", or a private-use bullet.
_BARE_MARKER = re.compile(
    r"\s*(?:[\u2022\u2023\u25CF\u25CB\u25E6\u25AA\u25A0\u2043\u00B7o*\u2013\u2014\u2212-]"
    r"|[\uF000-\uF0FF]|\(?(?:\d{1,3}|[A-Za-z]|[ivxlcIVXLC]{1,6})[.)])\s*"
)


def join_bare_markers(items: list[dict]) -> list[dict]:
    """Join an item that is only its bullet or number to the item after it: the detector read
    the label and its text as two items (and the text, further right, as nested)."""
    out: list[dict] = []
    pending: dict | None = None
    for it in items:
        if pending is not None:
            b, nb = pending["bbox"], it["bbox"]
            it = {
                **it,
                "bbox": [
                    min(b[0], nb[0]),
                    min(b[1], nb[1]),
                    max(b[2], nb[2]),
                    max(b[3], nb[3]),
                ],
                "text": f"{pending['text'].strip()} {it['text'].strip()}",
            }
            pending = None
        if _BARE_MARKER.fullmatch(it["text"]):
            pending = it
            continue
        out.append(it)
    if pending is not None:
        out.append(pending)  # nothing after it to join
    return out


def matching_level(items: list[dict], x: float) -> int | None:
    """The level of the list whose indent is `x`, if any (for joining a list across pages)."""
    for k, lx in enumerate(ladder_of(items)):
        if abs(lx - x) <= INDENT_TOL:
            return k
    return None


def level_problem(items: list[dict], continues: bool = False) -> str | None:
    """Why the items' levels are not a valid nesting, or None."""
    prev = None
    for k, it in enumerate(items):
        v = it.get("level", 0)
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= MAX_LEVEL:
            return f"item {k + 1}: level must be a whole number from 0 to {MAX_LEVEL}"
        if prev is None and v and not continues:
            return "the first item must be at level 0"
        if prev is not None and v > prev + 1:
            return f"item {k + 1} is more than one level deeper than the item before it"
        prev = v
    return None


def normalized(levels: list[int]) -> list[int]:
    """First at 0, each at most one deeper than the one before: what a tree can express."""
    out: list[int] = []
    for v in levels:
        out.append(max(0, min(v, out[-1] + 1 if out else 0)))
    return out


# --- labels -> ListNumbering ------------------------------------------------------------------

_ROMAN = re.compile(
    r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$"
)
_BULLETS = {
    "•": "Disc",
    "●": "Disc",
    "◦": "Circle",
    "○": "Circle",
    "▪": "Square",
    "■": "Square",
}


def list_numbering(labels: list[str]) -> str | None:
    """The ListNumbering value the labels show, or None when they don't show one."""
    cores = [re.sub(r"^[(\[]|[.)\]:]+$", "", lb.strip()) for lb in labels if lb.strip()]
    if not cores:
        return None
    if all(c.isdigit() for c in cores):
        return "Decimal"
    if all(c in _BULLETS for c in cores) and len({_BULLETS[c] for c in cores}) == 1:
        return _BULLETS[cores[0]]
    for case, low in (("Lower", str.islower), ("Upper", str.isupper)):
        if not all(c.isalpha() and low(c) for c in cores):
            continue
        letters = all(len(c) == 1 for c in cores)
        consecutive = letters and all(
            ord(b) - ord(a) == 1 for a, b in itertools.pairwise(cores)
        )
        roman = all(_ROMAN.match(c.lower()) for c in cores)
        if roman and not (consecutive and cores[0].lower() != "i"):
            return f"{case}Roman"
        if letters:
            return f"{case}Alpha"
    return None


# --- the structure tree -----------------------------------------------------------------------


@dataclass
class NestResult:
    nested: list[str] = field(
        default_factory=list
    )  # one line per list that got sub-lists
    skipped: list[str] = field(default_factory=list)


def _kids(elem: pikepdf.Dictionary) -> list:
    k = elem.get("/K")
    if k is None:
        return []
    return list(k) if isinstance(k, pikepdf.Array) else [k]


def _is(o, s: str) -> bool:
    return isinstance(o, pikepdf.Dictionary) and o.get("/S") == pikepdf.Name(s)


def _set_numbering(lst: pikepdf.Dictionary, numbering: str | None) -> None:
    attrs = lst.get("/A")
    found = False
    for a in attrs if isinstance(attrs, pikepdf.Array) else [attrs]:
        if isinstance(a, pikepdf.Dictionary) and a.get("/O") == pikepdf.Name.List:
            found = True
            if numbering:
                a.ListNumbering = pikepdf.Name("/" + numbering)
            elif "/ListNumbering" in a:
                del a["/ListNumbering"]
    if not found and numbering:
        lst.A = pikepdf.Dictionary(
            O=pikepdf.Name.List, ListNumbering=pikepdf.Name("/" + numbering)
        )


def nest_lists(
    pdf: pikepdf.Pdf, struct_of: dict[int, pikepdf.Dictionary], parts: list[dict]
) -> NestResult:
    """Turn the flat lists whose items have levels into nested ones. `struct_of` pairs each
    built L part (by reviewed-element index) with its structure element, taken before the page
    parts were merged; `parts` is the writer's map. Mutates pdf."""
    result = NestResult()
    chains: list[list[dict]] = []
    for p in parts:
        if p["type"] != "L":
            continue
        if p["continues"] and chains:
            chains[-1].append(p)
        else:
            chains.append([p])
    for chain in chains:
        levels = [lv for p in chain for lv in p.get("levels") or [0] * p["size"]]
        if not any(levels):
            continue
        first = chain[0]
        where = f"{nr(first['index'])} L"
        lst = struct_of.get(first["index"])
        if lst is None:
            result.skipped.append(
                f"{where}: not found in the structure tree, left flat"
            )
            continue
        lis = [k for k in _kids(lst) if _is(k, "/LI")]
        if len(lis) != len(levels):
            result.skipped.append(
                f"{where}: {len(lis)} items in the structure tree but {len(levels)} levels "
                "recorded, left flat"
            )
            continue
        labels = [lb for p in chain for lb in p.get("labels") or [""] * p["size"]]
        _nest(pdf, lst, lis, normalized(levels), labels)
        depth = max(levels)
        result.nested.append(
            f"{where}: {sum(1 for v in levels if v)} of {len(levels)} items in "
            f"{'a nested list' if depth == 1 else f'nested lists, {depth + 1} levels deep'}"
        )
    return result


def _nest(
    pdf: pikepdf.Pdf,
    root: pikepdf.Dictionary,
    lis: list[pikepdf.Dictionary],
    levels: list[int],
    labels: list[str],
) -> None:
    # Each open list: its structure element, its new kids, the labels of its items.
    stack: list[tuple[pikepdf.Dictionary, list, list[str]]] = []
    li_set = {li.objgen for li in lis}
    stack.append((root, [], []))
    opened: list[tuple[pikepdf.Dictionary, list, list[str]]] = [stack[0]]
    last_li: list[pikepdf.Dictionary | None] = [None]
    for li, level, label in zip(lis, levels, labels, strict=True):
        while len(stack) - 1 > level:
            stack.pop()
            last_li.pop()
        if level == len(stack):  # one deeper: a new list inside the previous item
            host_li = last_li[-1]
            body = next((k for k in _kids(host_li) if _is(k, "/LBody")), host_li)
            sub = pdf.make_indirect(
                pikepdf.Dictionary(
                    Type=pikepdf.Name.StructElem, S=pikepdf.Name.L, P=body
                )
            )
            if "/Pg" in body:
                sub.Pg = body.Pg
            body_kids = _kids(body)
            body_kids.append(sub)
            body.K = pikepdf.Array(body_kids)
            entry = (sub, [], [])
            stack.append(entry)
            opened.append(entry)
            last_li.append(None)
        lst, kids, labs = stack[-1]
        li.P = lst
        kids.append(li)
        labs.append(label)
        last_li[-1] = li
    for lst, kids, labs in opened:
        if lst is root:  # keep anything else the list holds where it was
            outer = {li.objgen for li in kids}
            lst.K = pikepdf.Array(
                [
                    k
                    for k in _kids(root)
                    if not (_is(k, "/LI") and k.objgen in li_set) or k.objgen in outer
                ]
            )
            numbering = list_numbering(labs)
            if numbering:  # else keep the writer's
                _set_numbering(lst, numbering)
        else:
            lst.K = pikepdf.Array(kids)
            _set_numbering(lst, list_numbering(labs))
