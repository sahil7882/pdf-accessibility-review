"""Ask the configured provider about one image: a formula crop, read as LaTeX.

`AiReader` has the same shape as the local formula model (`image -> LaTeX`), so the background
pass and the one-box suggestion use either. Only the cropped image is sent, with a fixed
instruction: never the PDF, the page or its text.

Errors are split in two. A problem with this one image (the model declined, said there is no
formula, answered nothing) raises `ImageError`, a ValueError, so a pass records it for that box
and goes on. A problem with the provider itself (key refused, model unknown, no network) raises
`ProviderError`, which stops a pass: every later box would fail the same way.
"""

from __future__ import annotations

import base64
import io
import re
import threading

from PIL import Image

from pdfua_remediator.ai.providers import PROVIDERS, ProviderError

MAX_OUTPUT = 1024  # tokens: a long display formula is a few hundred
REQUEST_TIMEOUT = 90.0
PARALLEL = 4  # requests in flight during a pass

FORMULA_PROMPT = (
    "The image is a crop of a page from a PDF. Transcribe the mathematical content in it as "
    "LaTeX. Reply with the LaTeX only: no explanation, no Markdown code fence, no $ or \\[ "
    "delimiters, and leave out any equation number at the right such as (1.2). Keep the "
    "symbols exactly as printed; don't simplify or correct them. If there is no mathematical "
    "content in the image, reply with exactly NONE."
)

# Claude models that accept server-side refusal fallbacks (beta). Others are sent without them.
_FALLBACK_MODELS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n?(.*?)\n?```$", re.DOTALL)


class ImageError(ValueError):
    """This image could not be read; the next one may be fine."""


def _png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _tidy(reply: str) -> str:
    text = reply.strip()
    m = _FENCE.match(text)
    if m:
        text = m.group(1).strip()
    if text.upper() in ("NONE", "NONE."):
        raise ImageError("the model found no formula in the box")
    if not text:
        raise ImageError("the model answered nothing")
    return text


class AiReader:
    """Reads a formula crop as LaTeX with the provider and model chosen in settings."""

    parallel = PARALLEL

    def __init__(
        self, provider_id: str, model: str, key: str | None, base_url: str = ""
    ):
        if provider_id not in PROVIDERS:
            raise ProviderError("unknown provider")
        self.provider_id = provider_id
        self.model = model
        self.key = key or ""
        self.base_url = base_url
        self.name = f"{model} ({PROVIDERS[provider_id].destination})"
        if provider_id == "openai_compatible":
            self.name = f"{model} (endpoint)"
        self._client = None
        self._client_lock = threading.Lock()  # a pass calls from several threads

    def __call__(self, image: Image.Image) -> str:
        png = _png(image)
        ask = {
            "anthropic": self._anthropic,
            "openai": self._openai,
            "openai_compatible": self._openai,
            "gemini": self._gemini,
        }[self.provider_id]
        with self._client_lock:
            if self._client is None:
                self._client = self._make_client()
        return _tidy(ask(png, FORMULA_PROMPT))

    def _make_client(self):
        if self.provider_id == "anthropic":
            import anthropic

            return anthropic.Anthropic(
                api_key=self.key, timeout=REQUEST_TIMEOUT, max_retries=3
            )
        if self.provider_id == "gemini":
            from google import genai
            from google.genai import types

            return genai.Client(
                api_key=self.key,
                http_options=types.HttpOptions(timeout=int(REQUEST_TIMEOUT * 1000)),
            )
        import openai

        return openai.OpenAI(
            api_key=self.key or "no-key",  # local servers take any key
            base_url=self.base_url or None,
            timeout=REQUEST_TIMEOUT,
            max_retries=3,
        )

    # -- Claude ---------------------------------------------------------------------------------

    def _anthropic(self, png: bytes, prompt: str) -> str:
        import anthropic

        request = {
            "model": self.model,
            "max_tokens": MAX_OUTPUT,
            # A transcription, not a reasoning task: little thinking needed.
            "output_config": {"effort": "low"},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": base64.standard_b64encode(png).decode("ascii"),
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }
        try:
            if self.model in _FALLBACK_MODELS:
                # If a safety classifier declines, the API retries on its recommended model.
                msg = self._client.beta.messages.create(
                    **request, betas=[_FALLBACK_BETA], fallbacks="default"
                )
            else:
                msg = self._client.messages.create(**request)
        except anthropic.AuthenticationError as e:
            raise ProviderError("the key was refused (check it in Settings)") from e
        except anthropic.PermissionDeniedError as e:
            raise ProviderError("this key may not use that model") from e
        except anthropic.NotFoundError as e:
            raise ProviderError(f"Anthropic has no model {self.model!r}") from e
        except anthropic.APIConnectionError as e:
            raise ProviderError("could not reach Anthropic (network or proxy)") from e
        except anthropic.RateLimitError as e:
            raise ImageError("rate limited by Anthropic") from e
        except anthropic.APIStatusError as e:
            raise ImageError(f"Anthropic answered {e.status_code}") from e
        if msg.stop_reason == "refusal":
            raise ImageError("the model declined to read this image")
        if msg.stop_reason == "max_tokens":
            raise ImageError("the answer was cut off (too long)")
        return "".join(b.text for b in msg.content if b.type == "text")

    # -- OpenAI and OpenAI-compatible -------------------------------------------------------------

    def _openai(self, png: bytes, prompt: str) -> str:
        import openai

        url = "data:image/png;base64," + base64.standard_b64encode(png).decode("ascii")
        limit = (
            # OpenAI's newer models take only max_completion_tokens; many local servers only
            # know max_tokens.
            {"max_completion_tokens": MAX_OUTPUT}
            if self.provider_id == "openai"
            else {"max_tokens": MAX_OUTPUT}
        )
        where = "the endpoint" if self.base_url else "OpenAI"
        try:
            r = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": url}},
                            {"type": "text", "text": prompt},
                        ],
                    }
                ],
                **limit,
            )
        except openai.AuthenticationError as e:
            raise ProviderError(f"the key was refused by {where}") from e
        except openai.PermissionDeniedError as e:
            raise ProviderError("this key may not use that model") from e
        except openai.NotFoundError as e:
            raise ProviderError(f"{where} has no model {self.model!r}") from e
        except openai.APIConnectionError as e:
            raise ProviderError(
                f"could not reach {where} (address, network or proxy)"
            ) from e
        except openai.RateLimitError as e:
            raise ImageError(f"rate limited by {where}") from e
        except openai.BadRequestError as e:
            raise ImageError(
                f"{where} refused the request (does the model read images?)"
            ) from e
        except openai.APIStatusError as e:
            raise ImageError(f"{where} answered {e.status_code}") from e
        if not r.choices:
            raise ImageError(f"{where} answered nothing")
        choice = r.choices[0]
        if choice.finish_reason == "length":
            raise ImageError("the answer was cut off (too long)")
        if getattr(choice.message, "refusal", None):
            raise ImageError("the model declined to read this image")
        return choice.message.content or ""

    # -- Gemini -------------------------------------------------------------------------------------

    def _gemini(self, png: bytes, prompt: str) -> str:
        from google.genai import errors, types

        try:
            r = self._client.models.generate_content(
                model=self.model,
                contents=[
                    types.Part.from_bytes(data=png, mime_type="image/png"),
                    prompt,
                ],
                config=types.GenerateContentConfig(max_output_tokens=MAX_OUTPUT),
            )
        except errors.ClientError as e:
            if e.code in (401, 403) or (e.code == 400 and "API key" in str(e)):
                raise ProviderError("the key was refused by Google") from e
            if e.code == 404:
                raise ProviderError(f"Google has no model {self.model!r}") from e
            if e.code == 429:
                raise ImageError("rate limited by Google") from e
            raise ImageError(f"Google answered {e.code}") from e
        except errors.APIError as e:
            raise ImageError(f"Google answered {e.code}") from e
        except Exception as e:
            if _is_transport(e):
                raise ProviderError("could not reach Google (network or proxy)") from e
            raise
        text = r.text
        if text is None:
            raise ImageError("the model declined or answered nothing")
        return text


def _is_transport(e: Exception) -> bool:
    from pdfua_remediator.ai.providers import _transport_errors

    return isinstance(e, (OSError, *_transport_errors()))
