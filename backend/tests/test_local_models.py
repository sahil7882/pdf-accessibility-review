"""Open models people serve themselves: presets found from the model id (licence, warnings, the
fixed prompt a specialist needs, thinking off for Qwen3.5), whether each model reads images as
llama.cpp, LM Studio and Ollama report it, the requests-at-a-time setting, and lenient reading
of what small models answer."""

from __future__ import annotations

import pytest
from PIL import Image
from test_ai_formulas import chat_completion
from test_ai_settings import MemoryKeyring

from pdf_accessibility_review.ai.presets import preset_for
from pdf_accessibility_review.ai.providers import list_models
from pdf_accessibility_review.ai.settings import AiSettings, KeyStore, SettingsError
from pdf_accessibility_review.ai.vision import (
    FIGURE_PROMPT,
    FORMULA_PROMPT,
    AiReader,
    ImageError,
    _figure,
    _tidy,
)

IMAGE = Image.new("RGB", (40, 20), "white")


@pytest.mark.parametrize(
    ("model_id", "family", "warned"),
    [
        ("qwen3.5:9b", "Qwen3.5", False),
        ("Qwen/Qwen3.5-4B", "Qwen3.5", False),
        ("qwen3-vl:8b", "Qwen3-VL", False),
        ("qwen2.5vl:3b", "Qwen2.5-VL 3B", True),
        ("Qwen/Qwen2.5-VL-3B-Instruct", "Qwen2.5-VL 3B", True),
        ("Qwen/Qwen2.5-VL-32B-Instruct", "Qwen2.5-VL", False),
        ("qwen2.5vl:72b", "Qwen2.5-VL 72B", True),
        ("gemma4:e4b", "Gemma 4", False),
        ("google/gemma-4-31b-it", "Gemma 4", False),
        ("gemma3:12b", "Gemma 3", True),
        ("llama3.2-vision:11b", "Llama vision", True),
        ("meta-llama/Llama-4-Scout-17B-16E-Instruct", "Llama vision", True),
        ("PaddlePaddle/PaddleOCR-VL", "PaddleOCR-VL", False),
        ("rednote-hilab/dots.ocr", "dots.ocr", True),
        ("opendatalab/MinerU2.5-2509-1.2B", "MinerU2.5 (2509)", True),
        ("granite3.2-vision:2b", "Granite Vision", False),
        ("OpenGVLab/InternVL3-78B", "InternVL 78B", True),
        ("OpenGVLab/InternVL3-8B", "InternVL", False),
    ],
)
def test_presets_are_found_from_the_ids_servers_report(model_id, family, warned):
    preset = preset_for(model_id)
    assert preset is not None and preset.family == family
    assert bool(preset.warning) is warned


def test_an_unknown_model_has_no_preset_and_no_licence_claim():
    assert preset_for("my-finetune:latest") is None


# -- what is sent ---------------------------------------------------------------------------


def test_a_formula_specialist_gets_its_fixed_prompt_and_cannot_describe_figures(
    standin,
):
    s = standin(200, chat_completion("$$\\frac{a}{b}$$"))
    reader = AiReader("openai_compatible", "PaddleOCR-VL", None, f"{s.url}/v1")
    assert reader(IMAGE) == "\\frac{a}{b}"
    body = s.seen[0][2]
    assert body["messages"][0]["content"][1]["text"] == "Formula Recognition:"
    assert body["temperature"] == 0.0 and body["max_tokens"] == 1024
    with pytest.raises(ImageError, match="only transcribes"):
        reader.describe(IMAGE)
    assert len(s.seen) == 1  # nothing sent for the figure


def test_qwen35_is_asked_not_to_think_and_its_thinking_is_dropped(standin):
    s = standin(
        200,
        chat_completion("<think>a chart…</think>\nALT: A pie chart.\nDETAILS: NONE"),
    )
    found = AiReader("openai_compatible", "qwen3.5:9b", None, f"{s.url}/v1").describe(
        IMAGE
    )
    assert found.alt == "A pie chart."
    body = s.seen[0][2]
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["messages"][0]["content"][1]["text"] == FIGURE_PROMPT


def test_a_model_without_a_preset_gets_the_usual_request(standin):
    s = standin(200, chat_completion("x"))
    AiReader("openai_compatible", "my-model", None, f"{s.url}/v1")(IMAGE)
    body = s.seen[0][2]
    assert body["messages"][0]["content"][1]["text"] == FORMULA_PROMPT
    assert "temperature" not in body and "chat_template_kwargs" not in body


def test_cloud_providers_never_use_presets(standin, monkeypatch):
    s = standin(200, chat_completion("x"))
    monkeypatch.setenv("OPENAI_BASE_URL", f"{s.url}/v1")
    reader = AiReader("openai", "qwen3.5-9b", "sk-test")
    assert reader.preset is None
    reader(IMAGE)
    assert "temperature" not in s.seen[0][2]


# -- whether a model reads images -------------------------------------------------------------


def _models(*ids, **extra):
    return {
        "object": "list",
        "data": [{"id": i, "object": "model", **extra} for i in ids],
    }


def test_llama_cpp_says_in_its_model_list(standin):
    s = standin(
        200,
        _models("gemma-4-e4b", architecture={"input_modalities": ["text", "image"]}),
    )
    [m] = list_models("openai_compatible", None, f"{s.url}/v1")
    assert m.images is True
    assert m.preset["family"] == "Gemma 4" and m.preset["licence"] == "Apache-2.0"
    assert [p for p, _, _ in s.seen] == ["/v1/models"]  # nothing else asked


def test_lm_studio_says_through_its_own_api(standin):
    def reply(method, path, req):
        if path == "/v1/models":
            return 200, _models("qwen3.5-9b", "llama-3.1-8b", "nomic-embed")
        if path == "/api/v0/models":
            return 200, {
                "data": [
                    {"id": "qwen3.5-9b", "type": "vlm"},
                    {"id": "llama-3.1-8b", "type": "llm"},
                    {"id": "nomic-embed", "type": "embeddings"},
                ]
            }
        return 404, {}

    s = standin(200, reply=reply)
    got = {
        m.id: m.images for m in list_models("openai_compatible", None, f"{s.url}/v1")
    }
    assert got == {"llama-3.1-8b": False, "nomic-embed": None, "qwen3.5-9b": True}


def test_ollama_says_through_its_own_api(standin):
    def reply(method, path, req):
        if path == "/v1/models":
            return 200, _models("qwen3.5:9b", "llama3.1:8b")
        if path == "/api/tags":
            return 200, {"models": []}
        if path == "/api/show":
            vision = req["model"] == "qwen3.5:9b"
            return 200, {
                "capabilities": ["completion", *(["vision"] if vision else [])]
            }
        return 404, {}

    s = standin(200, reply=reply)
    got = {
        m.id: m.images for m in list_models("openai_compatible", None, f"{s.url}/v1")
    }
    assert got == {"llama3.1:8b": False, "qwen3.5:9b": True}
    shown = [req["model"] for p, _, req in s.seen if p == "/api/show"]
    assert sorted(shown) == ["llama3.1:8b", "qwen3.5:9b"]


def test_a_server_that_doesnt_say_leaves_it_unknown(standin):
    s = standin(
        200,
        reply=lambda m, p, r: (
            (200, _models("vision")) if p == "/v1/models" else (404, {})
        ),
    )
    [m] = list_models("openai_compatible", None, f"{s.url}/v1")
    assert m.images is None and m.preset is None


# -- requests at a time ----------------------------------------------------------------------


def test_requests_at_a_time_default_to_one_for_an_endpoint(tmp_path):
    ai = AiSettings(tmp_path, KeyStore(MemoryKeyring()))
    by_id = {p["id"]: p for p in ai.public()["providers"]}
    assert by_id["openai_compatible"]["parallel"] == 1
    assert by_id["anthropic"]["parallel"] == 4

    ai.update(
        {
            "enabled": True,
            "provider": "openai_compatible",
            "providers": {
                "openai_compatible": {
                    "model": "qwen3.5:9b",
                    "base_url": "http://localhost:11434/v1",
                    "parallel": 3,
                }
            },
        }
    )
    reader = ai.reader()
    assert reader.parallel == 3 and reader.preset.family == "Qwen3.5"
    # Kept across a restart.
    assert AiSettings(tmp_path, KeyStore(MemoryKeyring())).reader().parallel == 3


@pytest.mark.parametrize(
    "change",
    [
        {"openai_compatible": {"parallel": 0}},
        {"openai_compatible": {"parallel": 17}},
        {"openai_compatible": {"parallel": True}},
        {"openai_compatible": {"parallel": "2"}},
        {"anthropic": {"parallel": 2}},
    ],
)
def test_bad_requests_at_a_time_are_refused(tmp_path, change):
    ai = AiSettings(tmp_path, KeyStore(MemoryKeyring()))
    with pytest.raises(SettingsError):
        ai.update({"providers": change})


# -- reading what small models answer ---------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "latex"),
    [
        ("$$x^2$$", "x^2"),
        ("\\[ a+b \\]", "a+b"),
        ("$x$", "x"),
        ("$a$ and $b$", "$a$ and $b$"),  # not one wrapped formula
        ("<think>hmm</think>\nE = mc^2", "E = mc^2"),
        (" & ".join(["0"] * 40), " & ".join(["0"] * 40)),  # repetition is fine in LaTeX
    ],
)
def test_formula_answers_are_read_leniently(reply, latex):
    assert _tidy(reply) == latex


def test_figure_answers_are_read_leniently_and_loops_are_refused():
    assert _figure("**Alt:** A map.\ndetails: none").alt == "A map."
    with pytest.raises(ImageError, match="repeated itself"):
        _figure("ALT: " + "the chart shows " * 40)
