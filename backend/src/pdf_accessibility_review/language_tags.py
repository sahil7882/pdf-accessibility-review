"""Tell screen readers the language of the parts that are not in the document's language.

An element of the reviewed document can have a `lang` of its own. After tagging, its structure
element gets a /Lang, which also covers everything inside it (and a figure's alternative text).

Elements are found by their place in the writer's map before the page parts are merged. A table or
list whose page parts have different languages gets the language on its rows or items. An element
without a `lang` that ends up inside one with another language (a paragraph in a list item, a
caption in its table) says that it is in the document's language. One that cannot be identified
with certainty is left without a language, and the result says why.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.continuations import _is_elem, _kids, pair_parts
from pdf_accessibility_review.languages import name_of, same_language, valid_lang
from pdf_accessibility_review.list_blocks import built_on_pages
from pdf_accessibility_review.wording import count, nr

HEADINGS = tuple(f"/H{n}" for n in range(1, 7))


def lang_problem(e: dict) -> str | None:
    """Why an element's `lang` is malformed, or None."""
    if "lang" not in e or valid_lang(e["lang"]):
        return None
    return f"lang must be a language tag such as fr or de-DE, not {e['lang']!r}"


@dataclass
class LanguageTargets:
    # (language, the structure elements that get it), one per element with a language
    found: list[tuple[str, list[pikepdf.Dictionary]]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


@dataclass
class LanguageResult:
    lines: list[str] = field(default_factory=list)  # one per language
    skipped: list[str] = field(default_factory=list)


def find_languages(
    pdf: pikepdf.Pdf, parts: list[dict], elements: list[dict], doc_lang: str
) -> LanguageTargets:
    """Pair every element in another language than the document with its structure elements. Call
    before the page parts are merged."""
    result = LanguageTargets()
    wanted = {
        i: e["lang"]
        for i, e in enumerate(elements)
        if e.get("lang") and not same_language(e["lang"], doc_lang)
    }
    if not wanted:
        return result
    on_page = {
        "P": built_on_pages(pdf, "/P"),
        "Figure": built_on_pages(pdf, "/Figure"),
        "H": built_on_pages(pdf, *HEADINGS),
    }

    def skip(p: dict, why: str) -> None:
        result.skipped.append(
            f"{nr(p['index'])} {p['type']} (page {p['page']}): "
            f"{name_of(wanted[p['index']])} not written: {why}"
        )

    for p in parts:
        if p["index"] not in wanted or p["type"] not in on_page:
            continue
        built = on_page[p["type"]].get(p["page"], [])
        if len(built) == p["of"]:
            result.found.append((wanted[p["index"]], [built[p["nth"]]]))
        else:
            skip(
                p,
                f"writer built {p['of']} on the page, structure tree has {len(built)}",
            )

    for kind in ("Table", "L"):
        same_kind = [p for p in parts if p["type"] == kind]
        if not any(p["index"] in wanted for p in same_kind):
            continue
        elem_of, problems = pair_parts(pdf, same_kind)
        chains: list[list[dict]] = []
        for p in same_kind:
            if p["continues"] and chains:
                chains[-1].append(p)
            else:
                chains.append([p])
        for chain in chains:
            langs = [wanted.get(p["index"]) for p in chain]
            one = langs[0] if len(set(langs)) == 1 else None
            for k, (p, lang) in enumerate(zip(chain, langs, strict=True)):
                if lang is None:
                    continue
                if problems:
                    skip(p, "; ".join(problems))
                    continue
                elem = elem_of[p["index"]]
                if one:  # the first part is what the others are merged into
                    if k == 0:
                        result.found.append((lang, [elem]))
                else:
                    inner = [kid for kid in _kids(elem) if _is_elem(kid)]
                    result.found.append((lang, inner))
    return result


def apply_languages(
    targets: LanguageTargets, moved: list[pikepdf.Dictionary], doc_lang: str
) -> LanguageResult:
    """Write the languages. Call after every move; `moved` are the elements that were put inside
    another one."""
    result = LanguageResult(skipped=list(targets.skipped))
    done: Counter[str] = Counter()
    for lang, elems in targets.found:
        for elem in elems:
            elem.Lang = pikepdf.String(lang)
        done[lang] += 1
    if targets.found:
        for elem in moved:
            if "/Lang" not in elem and (_inherited(elem) or doc_lang) != doc_lang:
                elem.Lang = pikepdf.String(doc_lang)
    for lang, n in sorted(done.items()):
        result.lines.append(f"{count(n, 'element')} marked as {name_of(lang)}")
    return result


def _inherited(elem: pikepdf.Dictionary) -> str | None:
    """The language of the nearest element around this one that states it."""
    parent = elem.get("/P")
    for _ in range(
        100
    ):  # a tree of tags is never that deep; a broken one could be a loop
        if not _is_elem(parent):
            return None
        if "/Lang" in parent:
            return str(parent.Lang)
        parent = parent.get("/P")
    return None
