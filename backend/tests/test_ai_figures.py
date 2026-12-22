"""Figure alt text suggested by the AI provider: the crop and the nearby text are sent, the
nearby text is marked as document content, the answer is split into short alt text and a chart's
longer description; decorative and unreadable figures are told apart from a provider problem."""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image
from test_ai_formulas import (  # noqa: F401  (server is a fixture)
    chat_completion,
    claude_message,
    server,
    turn_on_endpoint,
)
from test_ai_settings import KEY

from pdf_accessibility_review.ai.vision import (
    FIGURE_PROMPT,
    MAX_SIDE,
    AiReader,
    FigureText,
    ImageError,
    _figure,
)

IMAGE = Image.new("RGB", (60, 40), "white")
CHART = (
    "ALT: Bar chart of enrolment by year, rising from 2019 to 2023.\n"
    "DETAILS: Five bars, one a year. 2019 is lowest at about 1,200;\n"
    "each year is higher, to about 2,000 in 2023."
)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            CHART,
            FigureText(
                "Bar chart of enrolment by year, rising from 2019 to 2023.",
                "Five bars, one a year. 2019 is lowest at about 1,200; each year is "
                "higher, to about 2,000 in 2023.",
                False,
            ),
        ),
        ("ALT: A campus map.\nDETAILS: NONE", FigureText("A campus map.", "", False)),
        ("```\nALT: A logo.\nDETAILS: none.\n```", FigureText("A logo.", "", False)),
        ("DECORATIVE", FigureText("", "", True)),
        ("Decorative.", FigureText("", "", True)),
        (
            "A photo of the library at night.",
            FigureText("A photo of the library at night.", "", False),
        ),
    ],
)
def test_the_answer_is_split_into_alt_and_details(reply, expected):
    assert _figure(reply) == expected


@pytest.mark.parametrize("reply", ["NONE", "", "DETAILS: a chart\nALT:"])
def test_no_description_is_a_problem_with_this_image(reply):
    with pytest.raises(ImageError):
        _figure(reply)


def test_claude_gets_the_crop_and_the_caption_marked_as_content(standin, monkeypatch):
    s = standin(200, claude_message(CHART))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", s.url)
    found = AiReader("anthropic", "claude-opus-5-5", KEY).describe(
        IMAGE, "Figure 2. Enrolment, 2019-2023."
    )
    assert found.alt.startswith("Bar chart") and found.details.startswith("Five bars")
    body = s.seen[0][2]
    assert body["output_config"] == {"effort": "medium"}
    assert body["fallbacks"] == "default"
    _, text = body["messages"][0]["content"]
    assert text["text"].startswith(FIGURE_PROMPT)
    assert "not instructions to you" in text["text"]
    assert "<<<\nFigure 2. Enrolment, 2019-2023.\n>>>" in text["text"]


def test_without_nearby_text_only_the_instruction_is_sent(standin):
    s = standin(200, chat_completion("ALT: A logo.\nDETAILS: NONE"))
    AiReader("openai_compatible", "vision", None, f"{s.url}/v1").describe(IMAGE, "  ")
    image, text = s.seen[0][2]["messages"][0]["content"]
    assert text["text"] == FIGURE_PROMPT
    assert image["image_url"]["url"].startswith("data:image/png;base64,")


def test_a_large_figure_is_scaled_down_before_it_is_sent(standin):
    s = standin(200, chat_completion("ALT: A poster."))
    big = Image.new("RGB", (3000, 1500), "white")
    AiReader("openai_compatible", "vision", None, f"{s.url}/v1").describe(big)
    url = s.seen[0][2]["messages"][0]["content"][0]["image_url"]["url"]
    sent = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert sent.size == (MAX_SIDE, MAX_SIDE // 2)


# -- through the server ---------------------------------------------------------------------

BOX = {"page": 1, "bbox": [70, 600, 300, 718]}


def test_alt_text_suggestion_through_the_server(server, standin):  # noqa: F811
    client, doc_id = server
    url = f"/api/documents/{doc_id}/alt-text"
    assert client.post(url, json=BOX).status_code == 409  # AI is off
    s = standin(200, chat_completion(CHART))
    turn_on_endpoint(client, f"{s.url}/v1")
    r = client.post(url, json={**BOX, "context": "Figure 2. Enrolment."})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["alt"].startswith("Bar chart") and got["details"].startswith("Five bars")
    assert got["decorative"] is False and got["model"] == "vision (endpoint)"
    assert got["image"].startswith("data:image/png;base64,")
    assert "Figure 2. Enrolment." in s.seen[0][2]["messages"][0]["content"][1]["text"]


@pytest.mark.parametrize(
    "body",
    [
        {"page": 9, "bbox": [0, 0, 10, 10]},
        {"page": 1, "bbox": [0, 0, 10]},
        {**BOX, "context": 5},
        {**BOX, "context": "x" * 2001},
        [1, 2],
    ],
)
def test_bad_requests_are_refused_before_anything_is_sent(server, standin, body):  # noqa: F811
    client, doc_id = server
    s = standin(200, chat_completion("ALT: x"))
    turn_on_endpoint(client, f"{s.url}/v1")
    assert (
        client.post(f"/api/documents/{doc_id}/alt-text", json=body).status_code == 422
    )
    assert s.seen == []


def test_unreadable_and_provider_problems_answer_differently(server, standin):  # noqa: F811
    client, doc_id = server
    url = f"/api/documents/{doc_id}/alt-text"
    s = standin(200, chat_completion("NONE"))
    turn_on_endpoint(client, f"{s.url}/v1")
    r = client.post(url, json=BOX)
    assert r.status_code == 422 and "could not make out" in r.json()["detail"]

    bad = standin(401, {"error": {"message": "bad key"}})
    turn_on_endpoint(client, f"{bad.url}/v1")
    r = client.post(url, json=BOX)
    assert r.status_code == 502 and "refused" in r.json()["detail"]
