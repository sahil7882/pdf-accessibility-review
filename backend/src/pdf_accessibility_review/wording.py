"""How messages for people are worded: element numbers and counts."""

from __future__ import annotations


def nr(index: int) -> str:
    """An element as the review screen numbers it: from 1, where `elements` counts from 0."""
    return f"#{index + 1}"


def count(n: int, one: str, many: str | None = None) -> str:
    """ "1 table", "2 tables"; `many` where an "s" is not enough."""
    return f"{n} {one if n == 1 else many or one + 's'}"
