"""Merge tables and lists broken across pages into one structure element each.

The tagging engine tags one page at a time (its content references carry no page), so the writer
builds a table or list that continues on the next page as one part per page and records them in
OUT.pdf.map.json. Here, after tagging, each continuation part's rows (TR) or items (LI) move into
the first part, and the now-empty part is removed. A screen reader then meets one table, with one
set of column headers, or one list with the right item count. That is valid PDF/UA-1: structure
elements are not tied to pages; every leaf keeps its own /Pg and marked content.

We do not use the engine's PDF 2.0 ContinuedList/ContinuedFrom attributes: they are not part of
PDF 1.7 and assistive technology announces two lists either way.

Parts are found by order: on each page, the n-th Table (or L) in the structure tree is the n-th one
the writer built there. That is checked (part count per page and row/item count of every part)
before anything changes; on any mismatch nothing is merged and the caller is told why.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from pdf_accessibility_review.wording import nr

ROWS = {"/TR"}
ROW_GROUPS = {"/THead", "/TBody", "/TFoot"}


@dataclass
class MergeResult:
    merged: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _kids(elem: pikepdf.Dictionary) -> list:
    k = elem.get("/K")
    if k is None:
        return []
    return list(k) if isinstance(k, pikepdf.Array) else [k]


def _is_elem(o) -> bool:
    return isinstance(o, pikepdf.Dictionary) and "/S" in o


def _walk(elem, out: list) -> None:
    for kid in _kids(elem):
        if _is_elem(kid):
            out.append(kid)
            _walk(kid, out)


def _size(elem: pikepdf.Dictionary, kind: str) -> int:
    if kind == "Table":
        n = 0
        for kid in _kids(elem):
            if not _is_elem(kid):
                continue
            if kid.S in ROWS:
                n += 1
            elif kid.S in ROW_GROUPS:
                n += sum(1 for k in _kids(kid) if _is_elem(k) and k.S in ROWS)
        return n
    return sum(1 for kid in _kids(elem) if _is_elem(kid) and kid.S == "/LI")


def _page_of(elem: pikepdf.Dictionary, page_numbers: dict) -> int | None:
    pg = elem.get("/Pg")
    return page_numbers.get(pg.objgen) if pg is not None else None


def pair_parts(
    pdf: pikepdf.Pdf, parts: list[dict]
) -> tuple[dict[int, pikepdf.Dictionary], list[str]]:
    """Each built Table/L part (by reviewed-element index) with its structure element, and the
    problems that make the pairing uncertain (then nothing should be changed)."""
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        return {}, ["no structure tree"]
    problems: list[str] = []
    page_numbers = {page.obj.objgen: i + 1 for i, page in enumerate(pdf.pages)}
    elems: list = []
    _walk(root, elems)

    # Pair every built part with its structure element: per type and page, in order.
    found: dict[tuple[str, int], list] = {}
    for e in elems:
        kind = {"/Table": "Table", "/L": "L"}.get(str(e.S))
        if kind:
            found.setdefault((kind, _page_of(e, page_numbers)), []).append(e)
    expected: dict[tuple[str, int], list[dict]] = {}
    for p in parts:
        expected.setdefault((p["type"], p["page"]), []).append(p)
    struct_of: dict[int, pikepdf.Dictionary] = {}
    for key, ps in expected.items():
        es = found.get(key, [])
        if len(es) != len(ps):
            problems.append(
                f"page {key[1]}: writer built {len(ps)} {key[0]}, structure tree has {len(es)}"
            )
            continue
        for p, e in zip(ps, es, strict=True):
            if _size(e, p["type"]) != p["size"]:
                problems.append(
                    f"{nr(p['index'])} {p['type']}: writer built {p['size']} rows/items, "
                    f"structure element has {_size(e, p['type'])}"
                )
            struct_of[p["index"]] = e
    return struct_of, problems


def merge_continuations(pdf: pikepdf.Pdf, parts: list[dict]) -> MergeResult:
    """Merge the parts marked `continues` into the part before them. Mutates pdf."""
    result = MergeResult()
    if not any(p["continues"] for p in parts):
        return result
    struct_of, result.problems = pair_parts(pdf, parts)
    if result.problems:
        return result  # never move structure we could not identify with certainty
    root = pdf.Root.StructTreeRoot

    parent_tree_fixes: dict[tuple[int, int], pikepdf.Dictionary] = {}
    root_of: dict[int, int] = {}  # part index -> index of the first part of its chain
    last_of_type: dict[str, int] = {}
    for p in parts:
        i = p["index"]
        if p["continues"]:
            prev = last_of_type[p["type"]]
            first = root_of.get(prev, prev)
            root_of[i] = first
            target, part = struct_of[first], struct_of[i]
            moved = 0
            target_kids = _kids(target)
            for kid in _kids(part):
                if _is_elem(kid):
                    kid.P = target
                elif isinstance(kid, int):  # bare MCID: make it say which page it is on
                    kid = pikepdf.Dictionary(
                        Type=pikepdf.Name.MCR, MCID=kid, Pg=part.Pg
                    )
                target_kids.append(kid)
                moved += 1
            target.K = pikepdf.Array(target_kids)
            parent = part.P
            parent.K = pikepdf.Array(
                [
                    k
                    for k in _kids(parent)
                    if not (_is_elem(k) and k.objgen == part.objgen)
                ]
            )
            parent_tree_fixes[part.objgen] = target
            result.merged.append(
                f"{nr(i)} {p['type']} (page {p['page']}): {moved} "
                f"{'rows' if p['type'] == 'Table' else 'items'} merged into {nr(first)}"
            )
        last_of_type[p["type"]] = i

    # Marked content that pointed straight at a removed part now belongs to its target.
    if parent_tree_fixes and "/ParentTree" in root:
        _fix_parent_tree(root.ParentTree, parent_tree_fixes)
    return result


def _fix_parent_tree(node, fixes: dict) -> None:
    for kid in node.get("/Kids", []):
        _fix_parent_tree(kid, fixes)
    nums = node.get("/Nums")
    if nums is None:
        return
    for j in range(1, len(nums), 2):
        v = nums[j]
        if isinstance(v, pikepdf.Array):
            for k in range(len(v)):
                if isinstance(v[k], pikepdf.Dictionary) and v[k].objgen in fixes:
                    v[k] = fixes[v[k].objgen]
        elif isinstance(v, pikepdf.Dictionary) and v.objgen in fixes:
            nums[j] = fixes[v.objgen]


def merge_file(src: Path, map_path: Path, dst: Path) -> MergeResult:
    parts = json.loads(map_path.read_text(encoding="utf-8"))
    with pikepdf.open(src) as pdf:
        result = merge_continuations(pdf, parts)
        pdf.save(dst)
    return result
