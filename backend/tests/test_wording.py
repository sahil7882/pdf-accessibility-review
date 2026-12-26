from pdf_accessibility_review.wording import count, nr


def test_elements_are_numbered_as_on_the_screen():
    assert nr(0) == "#1"


def test_counts_read_as_words():
    assert count(1, "table") == "1 table"
    assert count(0, "table") == "0 tables"
    assert count(2, "cell was", "cells were") == "2 cells were"
