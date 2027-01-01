"""Model workers for `test_worker.py`. Each runs in a process of its own that imports this module,
so it imports little: the processes start faster."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def one_block(pdf: Path) -> dict:
    if b"fatal" in pdf.read_bytes():
        os._exit(9)  # as when the system ends a process that has no memory left
    block = {"order": 0, "type": "title", "page": 1, "bbox": [70, 695, 260, 718]}
    block |= {"text": "Annual Report", "level": 1, "artifact": False}
    return {"pages": [{"page": 1, "width": 612, "height": 792}], "blocks": [block]}


def fragile_worker(data_dir, jobs, verbose=False, default_lang=None) -> None:
    from pdf_accessibility_review.server import worker

    worker._original_checks = lambda pdf: ({"available": False}, None)
    worker._process_loop(data_dir, jobs, one_block, default_lang)


def broken_worker(*args) -> None:
    sys.exit(1)
