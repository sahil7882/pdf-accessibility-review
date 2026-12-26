"""Put back the original's replacement text (ActualText) that re-tagging drops.

Authoring tools mark some drawn text with the text it stands for: Word, for example, draws a
non-breaking hyphen with a glyph that maps to U+2011 and wraps it in
`/Span <</ActualText (-)>> BDC ... EMC`, so readers get "-". The writer rewrites each page's
marked content to add its own tags and drops these spans, so the exported text would change.

The writer keeps every text-showing operator (Tj, TJ, ', ") with the same operands, in the same
order. So for each page: list the ActualText spans of the original by the text-showing operators
they enclose, check that the tagged page shows exactly the same text operators, and wrap the same
run of operators again, inside the writer's tags. A span is put back only where it nests
properly (it opens and closes within the same marked-content sequence and text object);
anything else is skipped and reported, never forced.

Only page content streams are handled; form XObjects are left as the writer wrote them (the
fidelity check reports any text they lose).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from pdf_accessibility_review.wording import count

_SHOW = {"Tj", "TJ", "'", '"'}
_OPEN = {"BDC", "BMC"}


@dataclass
class ActualTextResult:
    restored: int = 0  # spans put back
    skipped: list[str] = field(
        default_factory=list
    )  # one line per page with spans not put back


@dataclass
class _Span:
    first: int  # ordinal of the first text-showing operator inside
    last: int
    text: object  # the ActualText value (a pikepdf String)
    lang: object = None  # the span's own /Lang, if it had one


def _properties(instr, resources) -> pikepdf.Dictionary | None:
    """The property list of a BDC, inline or named in the resources' /Properties."""
    props = instr.operands[1] if len(instr.operands) > 1 else None
    if isinstance(props, pikepdf.Name) and isinstance(resources, pikepdf.Dictionary):
        props = (resources.get("/Properties") or {}).get(str(props))
    return props if isinstance(props, pikepdf.Dictionary) else None


def _spans(instrs, resources) -> tuple[list[_Span], int]:
    """Outermost ActualText spans that enclose text, and how many enclose none."""
    spans: list[_Span] = []
    empty = 0
    stack: list[
        tuple[object, object, int] | None
    ] = []  # (text, lang, first show) per span
    shows = 0
    for instr in instrs:
        op = str(instr.operator)
        if op in _OPEN:
            props = _properties(instr, resources) if op == "BDC" else None
            outer = any(s is not None for s in stack)
            if props is not None and "/ActualText" in props and not outer:
                stack.append((props.ActualText, props.get("/Lang"), shows))
            else:
                stack.append(None)
        elif op == "EMC" and stack:
            top = stack.pop()
            if top is not None:
                text, lang, first = top
                if shows > first:
                    spans.append(_Span(first, shows - 1, text, lang))
                else:
                    empty += 1
        elif op in _SHOW:
            shows += 1
    return spans, empty


def _show_positions(instrs) -> list[int]:
    return [i for i, ins in enumerate(instrs) if str(ins.operator) in _SHOW]


def _nests(instrs, start: int, end: int) -> bool:
    """True if instrs[start..end] opens and closes as many marked-content sequences and text
    objects as it closes and opens, never closing one opened before it."""
    marked = text = 0
    for ins in instrs[start : end + 1]:
        op = str(ins.operator)
        marked += (op in _OPEN) - (op == "EMC")
        text += (op == "BT") - (op == "ET")
        if marked < 0 or text < 0:
            return False
    return marked == 0 and text == 0


def _unparse_show(ins) -> bytes:
    return pikepdf.unparse_content_stream([ins])


def restore_actual_text(original: Path, pdf: pikepdf.Pdf) -> ActualTextResult:
    """Put the original's page-level ActualText spans back into `pdf` (the tagged file, open)."""
    result = ActualTextResult()
    with pikepdf.open(original) as src:
        if len(src.pages) != len(pdf.pages):
            return result
        for n, (a, b) in enumerate(zip(src.pages, pdf.pages), start=1):
            if "/Contents" not in a.obj:
                continue
            orig = pikepdf.parse_content_stream(a)
            spans, _ = _spans(orig, a.obj.get("/Resources"))
            if not spans:
                continue
            tagged = pikepdf.parse_content_stream(b)
            pos_a, pos_b = _show_positions(orig), _show_positions(tagged)
            if len(pos_a) != len(pos_b) or any(
                _unparse_show(orig[i]) != _unparse_show(tagged[j])
                for i, j in zip(pos_a, pos_b)
            ):
                result.skipped.append(
                    f"page {n}: {count(len(spans), 'replacement text')} not put back: the tagged "
                    "page draws its text differently"
                )
                continue
            out = list(tagged)
            put = 0
            # From the end, so earlier positions stay valid.
            for span in sorted(spans, key=lambda s: s.first, reverse=True):
                start, end = pos_b[span.first], pos_b[span.last]
                if not _nests(tagged, start, end):
                    continue
                props = pikepdf.Dictionary(ActualText=span.text)
                if span.lang is not None:
                    props.Lang = span.lang
                bdc = pikepdf.ContentStreamInstruction(
                    [pikepdf.Name.Span, props],
                    pikepdf.Operator("BDC"),
                )
                emc = pikepdf.ContentStreamInstruction([], pikepdf.Operator("EMC"))
                out[end + 1 : end + 1] = [emc]
                out[start:start] = [bdc]
                put += 1
            if put:
                b.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(out))
                result.restored += put
            if put < len(spans):
                result.skipped.append(
                    f"page {n}: {count(len(spans) - put, 'replacement text')} not put back: they "
                    "would cross the new tags"
                )
    return result
