"""Formulas read by the AI provider: each official SDK sends only the crop and the instruction
and its answer is tidied to LaTeX (against a local stand-in server: no network, no real key); a
problem with one image stays with that box, a problem with the provider stops the pass."""

from __future__ import annotations

import base64
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_ai_settings import KEY, MemoryKeyring
from test_server import fake_detect, upload, wait_for

from pdf_accessibility_review.ai.providers import ProviderError
from pdf_accessibility_review.ai.settings import AiSettings, KeyStore
from pdf_accessibility_review.ai.vision import FORMULA_PROMPT, AiReader, ImageError
from pdf_accessibility_review.server import worker as worker_mod
from pdf_accessibility_review.server.app import create_app
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.server.worker import Worker

TOKEN = "test-token"
IMAGE = Image.new("RGB", (40, 20), "white")


def claude_message(text: str, stop: str = "end_turn") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 12},
    }


def chat_completion(text: str, finish: str = "stop") -> dict:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": "m",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": finish,
            }
        ],
    }


def lower(headers: dict) -> dict:
    return {k.lower(): v for k, v in headers.items()}


# -- each provider --------------------------------------------------------------------------


def test_claude_reads_the_crop_with_refusal_fallbacks(standin, monkeypatch):
    s = standin(200, claude_message("```latex\nE = m c^{2}\n```"))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", s.url)
    latex = AiReader("anthropic", "claude-opus-5-5", KEY)(IMAGE)
    assert latex == "E = m c^{2}"
    path, headers, body = s.seen[0]
    assert path.startswith("/v1/messages")
    assert "server-side-fallback-2026-07-01" in lower(headers)["anthropic-beta"]
    assert body["fallbacks"] == "default"
    assert body["model"] == "claude-opus-5-5"
    assert body["output_config"] == {"effort": "low"}
    image, text = body["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/png"
    assert base64.b64decode(image["source"]["data"]).startswith(b"\x89PNG")
    assert text == {"type": "text", "text": FORMULA_PROMPT}


def test_claude_models_without_fallbacks_are_sent_without_them(standin, monkeypatch):
    s = standin(200, claude_message("x"))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", s.url)
    AiReader("anthropic", "claude-haiku-5-5", KEY)(IMAGE)
    _, headers, body = s.seen[0]
    assert "fallbacks" not in body
    assert "server-side-fallback" not in lower(headers).get("anthropic-beta", "")


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (claude_message("", "refusal"), "declined"),
        (claude_message("\\frac{1}{", "max_tokens"), "cut off"),
        (claude_message("NONE"), "no formula"),
    ],
)
def test_one_image_problems_stay_with_that_image(standin, monkeypatch, answer, error):
    s = standin(200, answer)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", s.url)
    with pytest.raises(ImageError, match=error):
        AiReader("anthropic", "claude-opus-5-5", KEY)(IMAGE)


def test_a_refused_key_stops_the_reader(standin, monkeypatch):
    s = standin(
        401,
        {"type": "error", "error": {"type": "authentication_error", "message": "x"}},
    )
    monkeypatch.setenv("ANTHROPIC_BASE_URL", s.url)
    with pytest.raises(ProviderError, match="refused"):
        AiReader("anthropic", "claude-opus-5-5", "bad")(IMAGE)


def test_an_openai_compatible_endpoint_gets_the_crop_as_a_data_url(standin):
    s = standin(200, chat_completion("\\int_0^1 x\\,dx"))
    latex = AiReader("openai_compatible", "qwen2.5vl:7b", None, f"{s.url}/v1")(IMAGE)
    assert latex == "\\int_0^1 x\\,dx"
    path, _, body = s.seen[0]
    assert path == "/v1/chat/completions"
    assert body["model"] == "qwen2.5vl:7b" and body["max_tokens"] == 1024
    image, text = body["messages"][0]["content"]
    assert image["image_url"]["url"].startswith("data:image/png;base64,iVBOR")
    assert text["text"] == FORMULA_PROMPT


def test_openai_gets_max_completion_tokens(standin, monkeypatch):
    s = standin(200, chat_completion("x", finish="length"))
    monkeypatch.setenv("OPENAI_BASE_URL", f"{s.url}/v1")
    with pytest.raises(ImageError, match="cut off"):
        AiReader("openai", "gpt-vision", KEY)(IMAGE)
    body = s.seen[0][2]
    assert body["max_completion_tokens"] == 1024 and "max_tokens" not in body


def test_gemini_reads_the_crop(standin, monkeypatch):
    s = standin(
        200,
        {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": "x^{2}"}]},
                    "finishReason": "STOP",
                }
            ]
        },
    )
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", s.url)
    assert AiReader("gemini", "gemini-test", KEY)(IMAGE) == "x^{2}"
    path, _, body = s.seen[0]
    assert "gemini-test:generateContent" in path
    parts = body["contents"][0]["parts"]
    inline = parts[0].get("inlineData") or parts[0]["inline_data"]
    assert (inline.get("mimeType") or inline["mime_type"]) == "image/png"
    assert parts[1]["text"] == FORMULA_PROMPT


def test_gemini_says_when_the_answer_is_cut_off(standin, monkeypatch):
    content = {"role": "model", "parts": [{"text": r"\frac{a+b}{c+"}]}
    s = standin(
        200, {"candidates": [{"content": content, "finishReason": "MAX_TOKENS"}]}
    )
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", s.url)
    with pytest.raises(ImageError, match="cut off"):
        AiReader("gemini", "gemini-test", KEY)(IMAGE)


# -- through the server ---------------------------------------------------------------------


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker_mod,
        "_original_checks",
        lambda pdf: ({"available": False, "reason": "test"}, None),
    )
    store = Store(tmp_path / "data")
    app = create_app(
        store,
        TOKEN,
        {"testserver"},
        Worker(store, detect=fake_detect),
        ai_settings=AiSettings(store.data_dir, KeyStore(MemoryKeyring())),
    )
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        doc = wait_for(
            client, upload(client, tmp_path)["id"], lambda d: d["status"] == "ready"
        )
        yield client, doc["id"]


def turn_on_endpoint(client, url: str) -> None:
    r = client.put(
        "/api/settings/ai",
        json={
            "enabled": True,
            "provider": "openai_compatible",
            "providers": {"openai_compatible": {"model": "vision", "base_url": url}},
        },
    )
    assert r.status_code == 200, r.text


def finished(client, url: str) -> dict:
    end = time.time() + 30
    while time.time() < end:
        status = client.get(url).json()
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("the pass did not finish")


BOXES = [
    {"page": 1, "bbox": [70, 695, 260, 718]},
    {"page": 1, "bbox": [700, 900, 800, 950]},  # off the page: never sent
    {"page": 1, "bbox": [70, 655, 400, 672]},
    {"page": 1, "bbox": [70, 600, 200, 640]},
    {"page": 1, "bbox": [70, 560, 200, 590]},
    {"page": 1, "bbox": [70, 520, 200, 550]},
]


def test_a_pass_with_the_ai_provider_keeps_box_order_and_per_box_errors(
    server, standin
):
    client, doc_id = server
    url = f"/api/documents/{doc_id}/formulas"
    assert client.post(url, json={"boxes": BOXES, "reader": "ai"}).status_code == 409
    assert client.post(url, json={"boxes": BOXES, "reader": "x"}).status_code == 422

    answers = iter(["a", "NONE", "c", "d", "e"])
    s = standin(
        200, reply=lambda method, path, req: (200, chat_completion(next(answers)))
    )
    turn_on_endpoint(client, f"{s.url}/v1")
    r = client.post(url, json={"boxes": BOXES, "reader": "ai"})
    assert r.status_code == 202, r.text
    assert r.json()["reader"] == "ai" and r.json()["model"] == "vision (endpoint)"
    status = finished(client, url)
    assert (status["state"], status["done"], status["failed"]) == ("done", 6, 2)
    results = status["results"]
    assert [r["bbox"] for r in results] == [b["bbox"] for b in BOXES]
    assert "error" in results[1]  # off the page
    assert len(s.seen) == 5  # the off-page box was never sent
    # Answers come back in the order sent, whatever order the requests finished in.
    got = [
        r.get("latex") or r["error"] for r in results if r["bbox"] != BOXES[1]["bbox"]
    ]
    assert sorted(got) == sorted(
        ["a", "c", "d", "e", "the model found no formula in the box"]
    )


def test_a_provider_problem_stops_the_pass_with_its_reason(server, standin):
    client, doc_id = server
    s = standin(401, {"error": {"message": "bad key", "type": "invalid_request_error"}})
    turn_on_endpoint(client, f"{s.url}/v1")
    url = f"/api/documents/{doc_id}/formulas"
    client.post(url, json={"boxes": BOXES, "reader": "ai"})
    status = finished(client, url)
    assert status["state"] == "failed"
    assert status["error"] == "the key was refused by the endpoint"
    assert len(s.seen) <= 4  # one window, then stopped


def test_one_box_suggestion_with_the_ai_provider(server, standin):
    client, doc_id = server
    url = f"/api/documents/{doc_id}/formula"
    box = {"page": 1, "bbox": [70, 695, 260, 718]}
    assert client.post(url, json={**box, "reader": "ai"}).status_code == 409
    s = standin(200, chat_completion("\\alpha"))
    turn_on_endpoint(client, f"{s.url}/v1")
    r = client.post(url, json={**box, "reader": "ai"})
    assert r.status_code == 200, r.text
    assert r.json()["latex"] == "\\alpha" and r.json()["model"] == "vision (endpoint)"
    assert r.json()["image"].startswith("data:image/png;base64,")

    bad = standin(401, {"error": {"message": "bad key"}})
    turn_on_endpoint(client, f"{bad.url}/v1")
    r = client.post(url, json={**box, "reader": "ai"})
    assert r.status_code == 502 and "refused" in r.json()["detail"]
