"""Formula recognition: suggest LaTeX for a formula's box, on this computer.

The model is TexTeller (https://github.com/OleehyO/TexTeller, code and weights Apache-2.0,
Copyright OleehyO). We load its weights with our own `transformers`, not its pip package (that
pins an older `transformers` and pulls in a web UI). `_pixels` reproduces its image
preprocessing (texteller/utils/image.py: trim the white border, grayscale, resize to fit
448 px, normalise, pad). Why this model: docs/formula-recognition.md.

What comes out is a *suggestion*: the reviewer compares it with the page and accepts, edits
or rejects it. Nothing here writes into a PDF.

The weights (about 1.2 GB) download once from Hugging Face on first use; after that they load
from the cache without asking the Hub (hub.py). Only the model is downloaded; no document content leaves the computer.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from pdf_accessibility_review.pdfium_guard import one_at_a_time

if TYPE_CHECKING:
    from PIL import Image

MODEL_ID = "OleehyO/TexTeller"
MODEL_REVISION = (
    "7b96df06b9d81cdb129c3bef68b7250bc3e2b0ea"  # pinned: weights we measured
)
MODEL_SIZE = "1.2 GB"

IMAGE_SIZE = 448
IMAGE_MEAN = 0.9545467
IMAGE_STD = 0.15394445
MAX_TOKENS = 1024
RENDER_SCALE = 3  # 216 dpi: what the bake-off used
PAD = 4  # points of margin around the box, so a tight box doesn't clip a glyph


class Recognizer(Protocol):
    def __call__(self, image: Image.Image) -> str: ...


@dataclass
class Suggestion:
    latex: str
    model: str
    image_png: bytes  # the crop the model read, for the side-by-side check


@one_at_a_time
def crop(pdf: Path, page: int, bbox: list[float]) -> Image.Image:
    """The box on a 1-based page, rendered at RENDER_SCALE. bbox in PDF points, origin bottom-left."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    try:
        if not 1 <= page <= len(doc):
            raise ValueError(f"page {page} is not in 1..{len(doc)}")
        p = doc[page - 1]
        w, h = p.get_size()
        x0, y0, x1, y1 = bbox
        if not (x0 < x1 and y0 < y1):
            raise ValueError("the box is empty")
        left, bottom = max(0.0, x0 - PAD), max(0.0, y0 - PAD)
        right, top = max(0.0, w - x1 - PAD), max(0.0, h - y1 - PAD)
        if left + right >= w or bottom + top >= h:
            raise ValueError("the box is outside the page")
        return (
            p.render(scale=RENDER_SCALE, crop=(left, bottom, right, top))
            .to_pil()
            .convert("RGB")
        )
    finally:
        doc.close()


_NUMBER = re.compile(
    r"(?:\s|\\(?:q?quad|hskip\s*[\d.]+\s*(?:pt|em|cm|mm)|hspace\*?\s*\{[^}]*\}|[,:;! ]|eqno)|~)+"
    r"(?:\\left\s*)?\(\s*\d(?:[\d.\s]*\d)?\s*[a-z]?\s*(?:\\right\s*)?\)\s*$"
)
_STYLE = re.compile(r"\\(?:bm|boldsymbol|textit|textbf|mathbf)\s*\{")
_TRAILING_SPACE = re.compile(
    r"(?:\s|\\(?:q?quad|hskip\s*[\d.]+\s*(?:pt|em|cm|mm)|hspace\*?\s*\{[^}]*\}|[,:;! ])|~)+$"
)


def clean(latex: str) -> str:
    """Strip what is not the formula: display delimiters and a trailing equation number."""
    s = latex.strip()
    for start, end in ((r"\[", r"\]"), ("$$", "$$")):
        if len(s) > 4 and s.startswith(start) and s.endswith(end):
            s = s[2:-2].strip()
            break
    s = _unwrap_style(s)
    s = _NUMBER.sub("", s)
    s = _TRAILING_SPACE.sub("", s)
    return s.strip()


def _unwrap_style(s: str) -> str:
    """Drop bold/italic wrappers, keeping their content (TexTeller's own remove_style)."""
    while m := _STYLE.search(s):
        depth, i = 1, m.end()
        while i < len(s) and depth:
            depth += {"{": 1, "}": -1}.get(s[i], 0)
            i += 1
        if depth:  # unbalanced: leave the rest alone
            break
        s = s[: m.start()] + " " + s[m.end() : i - 1] + " " + s[i:]
    return s


def _pixels(image: Image.Image):
    """TexTeller's preprocessing: a 1x448x448 normalised grayscale tensor."""
    import numpy as np
    import torch
    from torchvision.transforms import v2

    rgb = np.array(image.convert("RGB"), dtype=np.uint8)  # writable copy for torch
    rgb = _trim_white_border(rgb)
    pipeline = v2.Compose(
        [
            v2.ToImage(),
            v2.ToDtype(torch.uint8, scale=True),
            v2.Grayscale(),
            v2.Resize(
                size=IMAGE_SIZE - 1,
                interpolation=v2.InterpolationMode.BICUBIC,
                max_size=IMAGE_SIZE,
                antialias=True,
            ),
            v2.ToDtype(torch.float32, scale=True),
            v2.Normalize(mean=[IMAGE_MEAN], std=[IMAGE_STD]),
        ]
    )
    t = pipeline(rgb)
    return v2.functional.pad(
        t, padding=[0, 0, IMAGE_SIZE - t.shape[2], IMAGE_SIZE - t.shape[1]]
    )


def _trim_white_border(rgb):
    import numpy as np

    corners = [
        tuple(rgb[0, 0]),
        tuple(rgb[0, -1]),
        tuple(rgb[-1, 0]),
        tuple(rgb[-1, -1]),
    ]
    bg = np.array(Counter(corners).most_common(1)[0][0], dtype=np.int16)
    diff = np.abs(rgb.astype(np.int16) - bg).astype(np.float32)
    # cv2 BGR2GRAY weights, applied to the RGB diff as TexTeller does
    gray = diff[..., 0] * 0.114 + diff[..., 1] * 0.587 + diff[..., 2] * 0.299
    ys, xs = np.nonzero(gray > 15)
    if len(xs) == 0:
        return rgb
    return rgb[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


class TexTeller:
    """Loads lazily, once; one recognition at a time (the model is not shared across threads)."""

    name = "TexTeller"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model = None
        self._tokenizer = None

    def _load(self) -> None:
        import logging
        import time

        from transformers import RobertaTokenizerFast, VisionEncoderDecoderModel

        from pdf_accessibility_review.hub import cache_first

        log = logging.getLogger(__name__)
        log.info("loading %s (revision %s)", MODEL_ID, MODEL_REVISION[:12])
        began = time.perf_counter()

        def load(local_only: bool):
            # From the cache without asking the Hub; online only to download it the first time.
            model = VisionEncoderDecoderModel.from_pretrained(
                MODEL_ID, revision=MODEL_REVISION, local_files_only=local_only
            )
            tokenizer = RobertaTokenizerFast.from_pretrained(
                MODEL_ID, revision=MODEL_REVISION, local_files_only=local_only
            )
            return model.eval(), tokenizer

        self._model, self._tokenizer = cache_first(load, MODEL_ID)
        log.info("%s loaded in %.1f s", MODEL_ID, time.perf_counter() - began)

    def __call__(self, image: Image.Image) -> str:
        import torch
        from transformers import GenerationConfig

        with self._lock:
            if self._model is None:
                self._load()
            tok = self._tokenizer
            config = GenerationConfig(
                max_new_tokens=MAX_TOKENS,
                num_beams=1,
                do_sample=False,
                pad_token_id=tok.pad_token_id,
                eos_token_id=tok.eos_token_id,
                bos_token_id=tok.bos_token_id,
                # The checkpoint ships use_cache=false; with it on, decoding is ~3x faster
                # and the output is the same.
                use_cache=True,
            )
            with torch.inference_mode():
                out = self._model.generate(
                    _pixels(image).unsqueeze(0), generation_config=config
                )
            return tok.batch_decode(out, skip_special_tokens=True)[0]


def suggest(
    recognizer: Recognizer, pdf: Path, page: int, bbox: list[float]
) -> Suggestion:
    import io

    image = crop(pdf, page, bbox)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return Suggestion(
        latex=clean(recognizer(image)),
        model=getattr(recognizer, "name", type(recognizer).__name__),
        image_png=buf.getvalue(),
    )
