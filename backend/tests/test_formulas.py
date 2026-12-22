"""Formula suggestions: cleaning the model's LaTeX, cropping the box, and (when the model is
already downloaded) one real recognition. The model is never downloaded by the tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from pdf_accessibility_review.formulas import (
    MODEL_ID,
    MODEL_REVISION,
    TexTeller,
    clean,
    crop,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (r"\[E_{l}=\frac{l(l+1)\hbar^{2}}{2\mu r^{2}}.\hskip 113.811024pt(5.220)\]",
         r"E_{l}=\frac{l(l+1)\hbar^{2}}{2\mu r^{2}}."),
        (r"\[[\hat{H},\,\hat{P}_{ij}] = 0.\qquad\qquad(8.40)\]", r"[\hat{H},\,\hat{P}_{ij}] = 0."),
        (r"\[\psi_{1}(x)=Ae^{k_{1}x}, \left( 4.93 \right)\]", r"\psi_{1}(x)=Ae^{k_{1}x},"),
        (r"t = \tau \sqrt{2} , \eqno ( 1 . 2 2 6 )", r"t = \tau \sqrt{2} ,"),
        (r"x^{2}\hspace{2cm}(9.354)", r"x^{2}"),
        (r"$$a+b$$", "a+b"),
        # not an equation number: part of the formula
        (r"f(1)", "f(1)"),
        (r"x_{(2)}", "x_{(2)}"),
        # TexTeller's style removal keeps the content
        (r"\boldsymbol{\xi}_{1} + \mathbf{v}", r"\xi _{1} +  v"),
        (r"\textbf{unbalanced", r"\textbf{unbalanced"),
    ],
)  # fmt: skip
def test_clean_strips_delimiters_numbers_and_style(raw, expected):
    assert " ".join(clean(raw).split()) == " ".join(expected.split())


def _formula_pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    c.drawString(72, 740, "Some prose above the formula.")
    # a^2 + b^2 = c^2, drawn with raised small exponents
    x, y = 250, 600
    for part, raised in (
        ("a", 0),
        ("2", 1),
        (" + b", 0),
        ("2", 1),
        (" = c", 0),
        ("2", 1),
    ):
        size = 13 if raised else 20
        c.setFont(
            "Times-Italic"
            if not raised and part.strip()[-1].isalpha()
            else "Times-Roman",
            size,
        )
        c.drawString(x, y + (9 if raised else 0), part)
        x += c.stringWidth(part, c._fontname, size)
    c.showPage()
    c.save()
    return path


def test_crop_is_the_box_with_a_margin(tmp_path):
    import numpy as np

    pdf = _formula_pdf(tmp_path / "f.pdf")
    image = crop(pdf, 1, [245, 592, 345, 625])
    assert image.size == ((345 - 245 + 8) * 3, (625 - 592 + 8) * 3)
    ink = np.asarray(image.convert("L")) < 128
    assert ink.any()  # the formula is inside
    with pytest.raises(ValueError):
        crop(pdf, 2, [245, 592, 345, 625])
    with pytest.raises(ValueError):
        crop(pdf, 1, [345, 592, 245, 625])


def _model_cached() -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    hit = try_to_load_from_cache(MODEL_ID, "model.safetensors", revision=MODEL_REVISION)
    return isinstance(hit, str)


@pytest.mark.skipif(not _model_cached(), reason="TexTeller weights not downloaded")
def test_texteller_reads_a_formula(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    pdf = _formula_pdf(tmp_path / "f.pdf")
    latex = clean(TexTeller()(crop(pdf, 1, [245, 592, 345, 625])))
    assert "".join(latex.split()) == "a^{2}+b^{2}=c^{2}"
