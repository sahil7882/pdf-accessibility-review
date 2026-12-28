"""Put the paragraphs and tables a reviewer marked as part of a list item into that item.

A list item can hold more than its first line: a second paragraph, a small table. In the reviewed
document such a block is a P or Table of its own, marked `in_item`, right after the list (or after
another such block); it belongs to the item before it in reading order. The tagging engine builds
it beside the list, so after tagging it moves into that item's LBody, after the item's own text.

The writer's map gives, for each such block, the list before it (`item_of`) and, for a P, its place
among the paragraphs built on its page (`nth` of `of`): the structure tree has no other way to say
which /P is which. The item is the last one the writer built in that list part, found before the
page parts are merged; the move is done after the merge (the item stays the same object) and
before nesting, so a sub-list that opens in the same item comes after the block, as on the page.
A block that cannot be identified with certainty stays where it is, and the result says why.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.continuations import pair_parts
from pdf_accessibility_review.lists import (
    MIN_STEP,
    infer_levels,
    ladder_of,
    level_of,
    matching_level,
)
from pdf_accessibility_review.wording import nr

IN_ITEM_TYPES = ("P", "Table")


def list_before(elements: list[dict], i: int) -> int | None:
    """The index of the list element `i` would belong to as an in-item block: the L before it,
    past other in-item blocks; None if something else comes first."""
    for j in range(i - 1, -1, -1):
        e = elements[j]
        if not isinstance(e, dict):
            return None
        if e.get("type") == "L":
            return j
        if not (e.get("in_item") is True and e.get("type") in IN_ITEM_TYPES):
            return None
    return None


def in_item_problem(elements: list[dict], i: int) -> str | None:
    """Why element `i`'s `in_item` is malformed, or None. A block with no list right before it
    (say, after a reorder) is not malformed: the writer leaves it where it is and says so, and
    the review notes ask the reviewer to look."""
    e = elements[i]
    if "in_item" not in e:
        return None
    if not isinstance(e["in_item"], bool):
        return "in_item must be true or false"
    if not e["in_item"]:
        return None
    if e.get("type") not in IN_ITEM_TYPES:
        return "only a P or Table can be in a list item"
    return None


# How far right of where its item starts a block can begin and still be under that item (an
# item's box starts at its label; the item's text, and so its paragraphs, start a little right).
MAX_BLOCK_INDENT = 60.0


def _gap_ok(above: list[float], block: list[float]) -> bool:
    """`block` starts below `above`, within about two lines (an item's next paragraph)."""
    line = min(above[3] - above[1], 14.0)
    gap = above[1] - block[3]
    return -2.0 <= gap <= 2.5 * line + 2.0


def propose_in_item(elements: list[dict]) -> None:
    """Propose `in_item` for paragraphs and tables indented under the last item of the list
    right before them on the page, and join a list that goes on after them to that list.
    Each proposal carries a flag for the reviewer to confirm. Mutates elements."""
    for i, e in enumerate(elements):
        j = list_before(elements, i) if i else None
        prev = elements[i - 1] if i else None
        if j is None or prev is None or prev["page"] != e["page"]:
            continue
        lst = elements[j]
        if e.get("role") in ("Caption", "Note"):
            continue  # of a table, a figure or the page, not of the item
        if e["type"] in IN_ITEM_TYPES and "in_item" not in e and lst.get("items"):
            last = lst["items"][-1]["bbox"]
            x = e["bbox"][0]
            if prev is lst:
                # right of the item's own left edge (else it is the next item, missed)
                under = (
                    max(lst["bbox"][0], last[0]) + MIN_STEP
                    <= x
                    <= last[0] + MAX_BLOCK_INDENT
                )
            else:
                # After another block in the same item: still under the item, and lined up
                # with that block or indented from it (a vote line under a motion), but not
                # so far right that it is another column.
                under = (
                    max(lst["bbox"][0], last[0]) + MIN_STEP
                    <= x
                    <= prev["bbox"][0] + MAX_BLOCK_INDENT
                )
            if under and _gap_ok(prev["bbox"] if prev is not lst else last, e["bbox"]):
                if e["type"] == "P" and not (e.get("text") or "").strip():
                    continue
                e["in_item"] = True
                e.setdefault("review", []).append(
                    {
                        "code": "list-item-block",
                        "level": "confirm",
                        "message": f"Indented under item {len(lst['items'])} of the list above, "
                        "so it is read as part of that item. Check it; take it out of the item "
                        "if it is not.",
                    }
                )
        elif (
            e["type"] == "L"
            and prev is not lst
            and not e.get("continues")
            and e.get("items")
            and lst["page"] == e["page"]
            and matching_level(lst["items"], e["items"][0]["bbox"][0]) is not None
        ):
            # The list goes on after the blocks in its item: one list, not two.
            e["continues"] = True
            ladder = ladder_of(lst["items"])
            infer_levels(e["items"], ladder[: level_of(lst["items"][-1]) + 1])
            e.setdefault("review", []).append(
                {
                    "code": "list-continues",
                    "level": "confirm",
                    "message": f"Joined to the list above (element {j}, same indent): the text "
                    "between is part of its last item. Undo if this is a new list.",
                }
            )


@dataclass
class BlockTargets:
    """Where each block goes, found before the merge."""

    moves: list[tuple[dict, pikepdf.Dictionary, pikepdf.Dictionary, int]] = field(
        default_factory=list
    )  # (map entry, block element, target LI, item number in its list)
    skipped: list[str] = field(default_factory=list)


@dataclass
class AttachResult:
    attached: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _kids(elem: pikepdf.Dictionary) -> list:
    k = elem.get("/K")
    if k is None:
        return []
    return list(k) if isinstance(k, pikepdf.Array) else [k]


def _is(o, s: str) -> bool:
    return isinstance(o, pikepdf.Dictionary) and o.get("/S") == pikepdf.Name(s)


def _top_level(pdf: pikepdf.Pdf) -> list:
    """The elements the writer built, in order: the kids of Document (or of the root)."""
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        return []
    kids = [k for k in _kids(root) if isinstance(k, pikepdf.Dictionary)]
    if len(kids) == 1 and _is(kids[0], "/Document"):
        kids = [k for k in _kids(kids[0]) if isinstance(k, pikepdf.Dictionary)]
    return kids


def built_on_pages(pdf: pikepdf.Pdf, *tags: str) -> dict[int | None, list]:
    """The elements the writer built with one of `tags` ("/P", "/Figure"), in order, by page number."""
    numbers = {page.obj.objgen: i + 1 for i, page in enumerate(pdf.pages)}
    out: dict[int | None, list] = {}
    for e in _top_level(pdf):
        if str(e.get("/S")) in tags and "/Pg" in e:
            out.setdefault(numbers.get(e.Pg.objgen), []).append(e)
    return out


def _item_numbers(parts: list[dict]) -> dict[int, int]:
    """For each L part: the number, in its whole list, of the last item it built."""
    out: dict[int, int] = {}
    count = 0
    for p in parts:
        if p["type"] != "L":
            continue
        count = (count if p["continues"] else 0) + p["size"]
        out[p["index"]] = count
    return out


def find_targets(pdf: pikepdf.Pdf, parts: list[dict]) -> BlockTargets:
    """Pair every in-item block in the writer's map with its element and the item it goes into.
    Call before the page parts are merged."""
    result = BlockTargets()
    blocks = [p for p in parts if "item_of" in p]
    if not blocks:
        return result
    lists = [p for p in parts if p["type"] == "L"]
    tables = [p for p in parts if p["type"] == "Table"]
    lists_of, list_problems = pair_parts(pdf, lists)
    tables_of, table_problems = (
        pair_parts(pdf, tables)
        if any(b["type"] == "Table" for b in blocks)
        else ({}, [])
    )
    paragraphs = built_on_pages(pdf, "/P")
    numbers = _item_numbers(parts)

    for b in blocks:
        where = f"{nr(b['index'])} {b['type']} (page {b['page']})"
        lst = lists_of.get(b["item_of"])
        if list_problems or lst is None:
            why = "; ".join(list_problems) or "the list was not found"
            result.skipped.append(f"{where}: left after the list: {why}")
            continue
        items = [k for k in _kids(lst) if _is(k, "/LI")]
        if not items:
            result.skipped.append(
                f"{where}: left after the list: the list has no items"
            )
            continue
        if b["type"] == "P":
            on_page = paragraphs.get(b["page"], [])
            if len(on_page) != b["of"]:
                result.skipped.append(
                    f"{where}: left after the list: writer built {b['of']} paragraphs on the "
                    f"page, structure tree has {len(on_page)}"
                )
                continue
            block = on_page[b["nth"]]
        else:
            block = tables_of.get(b["index"])
            if table_problems or block is None:
                why = "; ".join(table_problems) or "the table was not found"
                result.skipped.append(f"{where}: left after the list: {why}")
                continue
        result.moves.append((b, block, items[-1], numbers[b["item_of"]]))
    return result


def attach_blocks(targets: BlockTargets) -> AttachResult:
    """Move each block into its item's LBody (or the item itself if it has none), after what the
    item holds. Call after the merge and before nesting. Mutates the blocks' pdf."""
    result = AttachResult(skipped=list(targets.skipped))
    for b, block, item, number in targets.moves:
        body = next((k for k in _kids(item) if _is(k, "/LBody")), item)
        parent = block.get("/P")
        if parent is not None:
            parent.K = pikepdf.Array(
                [
                    k
                    for k in _kids(parent)
                    if not (
                        isinstance(k, pikepdf.Dictionary) and k.objgen == block.objgen
                    )
                ]
            )
        kids = _kids(body)
        kids.append(block)
        body.K = pikepdf.Array(kids)
        block.P = body
        result.attached.append(
            f"{nr(b['index'])} {b['type']} (page {b['page']}): put into item {number} of the "
            f"list before it ({nr(b['item_of'])})"
        )
    return result
