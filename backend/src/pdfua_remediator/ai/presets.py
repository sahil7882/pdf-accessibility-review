"""What the tool knows about open vision models people run themselves.

A preset is found from the model id an OpenAI-compatible server reports (`qwen3.5:9b`,
`Qwen/Qwen3.5-9B`, `PaddlePaddle/PaddleOCR-VL` ...). It carries the licence of the model's
weights, a warning where the licence restricts use, and how to ask the model: specialist OCR
models only follow their own fixed prompt and can't describe figures; Qwen3.5 thinks aloud unless
told not to. Licences were checked against each model's licence file in December 2026; a model
without a preset is used as is, with no claim about its licence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Preset:
    family: str
    pattern: str  # regex on the normalised id (lower case, only letters and digits)
    licence: str
    warning: str = ""  # a licence restriction the person should know before using it
    formula_prompt: str = ""  # the fixed prompt a specialist needs instead of ours
    figures: bool = True  # False: it transcribes, it can't describe a picture
    extra: dict = field(default_factory=dict)  # extra request fields for the server
    temperature: float | None = 0.0  # transcription and description: no sampling

    def to_dict(self) -> dict:
        return {
            "family": self.family,
            "licence": self.licence,
            "warning": self.warning or None,
            "figures": self.figures,
        }


_NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}

# Most specific first: the first match wins.
PRESETS: tuple[Preset, ...] = (
    Preset(
        "PaddleOCR-VL",
        r"paddleocrvl",
        "Apache-2.0",
        formula_prompt="Formula Recognition:",
        figures=False,
    ),
    Preset(
        "dots.ocr",
        r"dotsocr",
        "MIT plus the dots.ocr licence agreement",
        warning="Its licence agreement forbids unauthorized digitization of publications "
        "and document scanning, which is what this tool does.",
        figures=False,
    ),
    Preset(
        "MinerU2.5 (2509)",
        r"mineru252509",
        "AGPL-3.0",
        warning="The weights are AGPL-3.0, a copyleft licence.",
        figures=False,
    ),
    Preset(
        "Nougat",
        r"nougat",
        "CC-BY-NC-4.0",
        warning="Non-commercial use only.",
        figures=False,
    ),
    Preset("Qwen3.5", r"qwen35", "Apache-2.0", extra=_NO_THINKING),
    Preset("Qwen3-VL", r"qwen3vl", "Apache-2.0"),
    Preset(
        "Qwen2.5-VL 3B",
        r"qwen25vl3b",
        "Qwen Research License",
        warning="Non-commercial use only.",
    ),
    Preset(
        "Qwen2.5-VL 72B",
        r"qwen25vl72b",
        "Qwen License",
        warning="Commercial use is allowed, but over 100 million monthly users needs a "
        "licence from Alibaba, and a notice is required.",
    ),
    Preset("Qwen2.5-VL", r"qwen25vl", "Apache-2.0"),
    Preset("Gemma 4", r"gemma4", "Apache-2.0"),
    Preset(
        "Gemma 3",
        r"gemma3",
        "Gemma Terms of Use",
        warning="Use is bound by Google's Gemma Terms and Prohibited Use Policy, which "
        "Google may update; Gemma 4 is Apache-2.0.",
    ),
    Preset(
        "Llama vision",
        r"llama32.*vision|llama4",
        "Llama Community License",
        warning="The image rights are not granted to people or companies based in the "
        "European Union, and over 700 million monthly users needs a licence from Meta.",
    ),
    Preset("Granite Vision", r"granite.*(vision|docling)", "Apache-2.0"),
    Preset("MiniCPM-V", r"minicpm", "Apache-2.0 (4.5 and later; check older versions)"),
    Preset("Mistral", r"mistralsmall|pixtral|ministral", "Apache-2.0"),
    Preset(
        "InternVL 78B",
        r"internvl.*78b",
        "Qwen License",
        warning="Built on Qwen2.5-72B: over 100 million monthly users needs a licence "
        "from Alibaba.",
    ),
    Preset("InternVL", r"internvl", "MIT"),
    Preset("SmolVLM", r"smolvlm", "Apache-2.0"),
    Preset("Phi-4 multimodal", r"phi4.*multimodal", "MIT"),
)


def _normalise(model_id: str) -> str:
    return re.sub(r"[^a-z0-9]", "", model_id.lower())


def preset_for(model_id: str) -> Preset | None:
    key = _normalise(model_id)
    for preset in PRESETS:
        if re.search(preset.pattern, key):
            return preset
    return None
