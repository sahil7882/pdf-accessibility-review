"""pdfium must never be used by two threads at once: that ends the process without an error."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

SOURCES = Path(__file__).parents[1] / "src" / "pdf_accessibility_review"
FORM = Path(__file__).parents[2] / "spikes" / "samples" / "registration_form.pdf"


def test_every_function_that_opens_a_document_is_guarded():
    opens = 0
    for path in SOURCES.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for f in tree.body:
            here = [
                n
                for n in ast.walk(f)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "PdfDocument"
            ]
            if not here:
                continue
            opens += len(here)
            name = f"{path.name}: {getattr(f, 'name', '?')}"
            assert isinstance(f, ast.FunctionDef), f"{name}: open it in a function"
            marks = [d.id for d in f.decorator_list if isinstance(d, ast.Name)]
            assert "one_at_a_time" in marks, f"{name} is not one_at_a_time"
            # A generator would run after the guard is gone.
            assert not any(isinstance(n, ast.Yield | ast.YieldFrom) for n in ast.walk(f)), name  # fmt: skip
    assert opens > 10


def test_links_and_fields_are_read_at_the_same_time():
    """What opening a document asks for. In a process of its own: without the guard it crashes."""
    code = f"""
import threading
from pathlib import Path
from pdf_accessibility_review.form_fields import read_fields
from pdf_accessibility_review.links import read_links
path = Path({str(FORM)!r})
found = []
def go(read):
    for _ in range(150):
        found.append(read(path))
threads = [threading.Thread(target=go, args=(f,)) for f in (read_links, read_fields) * 2]
for t in threads: t.start()
for t in threads: t.join()
print(len(found))
"""
    p = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert (p.returncode, p.stdout.strip()) == (0, "600"), p.stderr[-500:]
