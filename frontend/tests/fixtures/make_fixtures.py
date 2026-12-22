"""Build the UI test fixture: a synthetic three-page PDF and the reviewed document the pipeline
proposes for it.

Page 1 is an ordinary Letter page. Page 2 is stored portrait with /Rotate 90 and reads as landscape.
Page 3 has a MediaBox that does not start at the origin. Those last two are where coordinate
conventions go wrong, so the pdf.js cross-check (coords.pdfjs.test.ts) runs on all three.

Run from backend/ (it needs the package and Docling):
    uv run python ../frontend/tests/fixtures/make_fixtures.py
"""

import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pikepdf
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
PDF = HERE / "layout.pdf"
REVIEWED = HERE / "layout.reviewed.json"

BODY = (
    "This paragraph is long enough to wrap over several lines, so that the layout model sees a "
    "block of running text rather than a single label. It describes nothing in particular and "
    "exists only to give the reviewer interface something to draw a box around."
)


def page(size: tuple[float, float], heading: str, paragraphs: int) -> bytes:
    """One page of simple content: a heading and wrapped paragraphs."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size)
    width, height = size
    y = height - 72
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, y, heading)
    y -= 36
    c.setFont("Helvetica", 11)
    for n in range(paragraphs):
        words = f"Paragraph {n + 1}. {BODY}".split()
        line = ""
        for word in words:
            if c.stringWidth(f"{line} {word}", "Helvetica", 11) > width - 144:
                c.drawString(72, y, line)
                y -= 15
                line = word
            else:
                line = f"{line} {word}".strip()
        c.drawString(72, y, line)
        y -= 30
    c.showPage()
    c.save()
    return buf.getvalue()


def wrap(pdf: pikepdf.Pdf, p: pikepdf.Page, matrix: str) -> None:
    """Prefix the page content with a transformation, leaving the content itself untouched."""
    p.contents_coalesce()
    body = p.obj.Contents.read_bytes()
    p.obj.Contents = pdf.make_stream(
        b"q " + matrix.encode() + b" cm\n" + body + b"\nQ\n"
    )


def build() -> None:
    out = pikepdf.new()
    sources = [
        page(letter, "An ordinary page", 3),
        page((792, 612), "A rotated page", 2),  # drawn landscape, stored portrait below
        page(letter, "An offset page", 2),
    ]
    for data in sources:
        out.pages.extend(pikepdf.open(io.BytesIO(data)).pages)

    rotated = out.pages[1]
    rotated.obj.MediaBox = [0, 0, 612, 792]
    rotated.obj.Rotate = 90
    # Displayed (X, Y) with /Rotate 90 is (y, 612 - x), so landscape content goes to x = 612 - Y,
    # y = X.
    wrap(out, rotated, "0 1 -1 0 612 0")

    offset = out.pages[2]
    offset.obj.MediaBox = [100, 200, 712, 992]
    wrap(out, offset, "1 0 0 1 100 200")

    out.docinfo["/Title"] = "Coordinate fixture"
    out.save(PDF, deterministic_id=True)


def propose() -> None:
    cli = [sys.executable, "-m", "pdf_accessibility_review"]
    with tempfile.TemporaryDirectory() as tmp:
        blocks = Path(tmp) / "blocks.json"
        subprocess.run([*cli, "detect", str(PDF), "-o", str(blocks)], check=True)
        subprocess.run(
            [*cli, "propose", str(blocks), str(PDF), "-o", str(REVIEWED)], check=True
        )
    reviewed = json.loads(REVIEWED.read_text(encoding="utf-8"))
    reviewed["source"] = PDF.name  # no local paths in a committed fixture
    REVIEWED.write_text(json.dumps(reviewed, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
    propose()
    print(f"wrote {PDF.name} and {REVIEWED.name}")
