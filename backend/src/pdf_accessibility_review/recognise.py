"""Read the text of scanned pages: pages that are a picture, with no text of their own.

Only pages without a single character are read, so real text (and the hidden text a scanner program
already added) is never replaced. The page is drawn at 200 dpi and read by RapidOCR with the
PP-OCRv6 models that come in its package (Apache-2.0), on this computer. The models cover about 50
languages, most of them in the Latin alphabet, plus Chinese and Japanese.

The result is a list of lines, each with its box in displayed page space. It is a machine's reading:
wrong words come with a high score too, so the score can't tell which lines are right. A person has
to compare them with the page.

RapidOCR wants a separate program library to run its models. OpenCV, which it needs anyway, can run
them as well, so `_Net` does that and nothing has to be installed.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterator
from pathlib import Path

import pypdfium2 as pdfium

from pdf_accessibility_review import logs

log = logs.get("recognise")

DPI = 200
# Below this the marks may not be text at all. Kept in the list, marked `left_out`.
MIN_SCORE = 0.5

_MODELS = {
    "det": "PP-OCRv6_det_small.onnx",
    "rec": "PP-OCRv6_rec_small.onnx",
}


def pages_without_text(pdf: Path) -> list[int]:
    """The pages (from 1) that show something but have no character of text."""
    doc = pdfium.PdfDocument(str(pdf))
    try:
        found = []
        for i, page in enumerate(doc):
            textpage = page.get_textpage()
            text = textpage.get_text_range()
            textpage.close()
            if not text.strip() and next(iter(page.get_objects(max_depth=1)), None):
                found.append(i + 1)
            page.close()
        return found
    finally:
        doc.close()


def recognise(
    pdf: Path,
    pages: list[int],
    read: Callable | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> list[dict]:
    """The lines of text on `pages`: {"page", "bbox", "text", "score"}, and `left_out` for marks
    that are hardly text. `read` (image -> [(corners, text, score)]) stands in for the model in
    tests; `progress` is told (pages done, pages) after each page."""
    if not pages:
        return []
    read = read or _read
    lines = []
    doc = pdfium.PdfDocument(str(pdf))
    try:
        for n, number in enumerate(pages, 1):
            page = doc[number - 1]
            height = page.get_height()
            image = page.render(scale=DPI / 72, rev_byteorder=False).to_numpy()
            page.close()
            for corners, text, score in read(image[:, :, :3].copy()):
                text = " ".join(text.split())
                if not text:
                    continue
                xs = [float(x) * 72 / DPI for x, _ in corners]
                ys = [height - float(y) * 72 / DPI for _, y in corners]
                line = {
                    "page": number,
                    "bbox": [round(v, 2) for v in (min(xs), min(ys), max(xs), max(ys))],
                    "text": text,
                    "score": round(float(score), 3),
                }
                if score < MIN_SCORE:
                    line["left_out"] = True
                lines.append(line)
            if progress:
                progress(n, len(pages))
    finally:
        doc.close()
    return lines


def used(lines: list[dict] | None) -> list[dict]:
    """The lines that go into the PDF."""
    return [x for x in lines or [] if not x.get("left_out")]


def lines_problem(lines: object, pages: int) -> str | None:
    """Why a saved list of recognised lines is malformed, or None."""
    if not isinstance(lines, list):
        return "'recognised' must be a list"
    for i, x in enumerate(lines, 1):
        if not isinstance(x, dict):
            return f"recognised line {i} is not an object"
        page, box = x.get("page"), x.get("bbox")
        if not isinstance(page, int) or not 1 <= page <= pages:
            return f"recognised line {i}: page {page!r} is not in 1..{pages}"
        if not (
            isinstance(box, list)
            and len(box) == 4
            and all(isinstance(v, int | float) for v in box)
            and box[0] <= box[2]
            and box[1] <= box[3]
        ):
            return f"recognised line {i}: bbox must be [x0, y0, x1, y1] with x0<=x1, y0<=y1"
        if not isinstance(x.get("text"), str) or len(x["text"]) > 2000:
            return f"recognised line {i}: text must be text of at most 2000 characters"
        if not isinstance(x.get("checked", False), bool):
            return f"recognised line {i}: checked must be true or false"
    return None


# --- the model -------------------------------------------------------------------------------


class _Net:
    """One of RapidOCR's models, run by OpenCV. Has the methods RapidOCR calls."""

    def __init__(self, config):
        import cv2
        import numpy as np
        import rapidocr

        path = (
            Path(rapidocr.__file__).parent / "models" / _MODELS[config.task_type.value]
        )
        # From memory: OpenCV can't open a path with characters outside the system's code page.
        data = path.read_bytes()
        self._net = cv2.dnn.readNetFromONNX(np.frombuffer(data, np.uint8))
        self._about = dict(_metadata(data))

    def __call__(self, batch):
        import numpy as np

        self._net.setInput(np.ascontiguousarray(batch))
        return self._net.forward()

    def infer_argmax(self, batch):
        scores = self(batch)
        return scores.argmax(axis=-1), scores.max(axis=-1)

    def have_key(self, key: str = "character") -> bool:
        return key in self._about

    def get_character_list(self, key: str = "character") -> list[str]:
        return self._about[key].splitlines()


def _fields(data: memoryview) -> Iterator[tuple[int, int | memoryview]]:
    """(number, value) of each field of a protobuf message."""
    at = 0

    def varint() -> int:
        nonlocal at
        value = shift = 0
        while True:
            byte = data[at]
            at += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                return value

    while at < len(data):
        key = varint()
        kind = key & 7
        if kind == 0:
            yield key >> 3, varint()
            continue
        size = varint() if kind == 2 else 4 if kind == 5 else 8
        yield key >> 3, data[at : at + size]
        at += size


def _metadata(model: bytes) -> Iterator[tuple[str, str]]:
    """The key/value notes in an ONNX file (field 14): the recogniser's alphabet is one of them."""
    for number, value in _fields(memoryview(model)):
        if number == 14:
            entry = dict(_fields(value))
            yield bytes(entry[1]).decode(), bytes(entry[2]).decode()


@functools.lru_cache(maxsize=1)
def _engine():
    """Cached: a long-lived process loads the models once."""
    import rapidocr.ch_ppocr_cls.main
    import rapidocr.ch_ppocr_det.main
    import rapidocr.ch_ppocr_rec.main

    # The parts ask by name for the library that runs them; the pinned version has no setting for
    # another one. Nothing else in this app uses RapidOCR.
    for part in (rapidocr.ch_ppocr_det.main, rapidocr.ch_ppocr_rec.main):
        part.get_engine = lambda _: _Net
    return rapidocr.RapidOCR(
        params={
            "Global.log_level": "error",
            "Global.use_cls": False,  # upside-down lines
            "Global.text_score": 0.0,  # we say ourselves what is left out
        }
    )


def _read(image) -> list[tuple]:
    found = _engine()(image)
    if found.boxes is None or found.txts is None:
        return []
    return list(zip(found.boxes, found.txts, found.scores, strict=True))
