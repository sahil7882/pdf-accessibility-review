"""The providers and what each one can tell us before any document is sent: which models the
key can use. Listing models checks the key and the address without spending tokens, so it is
also the connection test.

Each provider goes through its own official SDK: `anthropic` for Claude, `openai` for OpenAI
and OpenAI-compatible endpoints, `google-genai` for Gemini.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from pdf_accessibility_review.ai.presets import preset_for

TIMEOUT = 20.0  # seconds for one settings request (list models)
MAX_BASE_URL = 500
MAX_MODEL = 200
MAX_KEY = 4096


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    default_model: str
    # Where the requests go, in plain words, for the settings notice.
    destination: str
    needs_base_url: bool = False
    key_optional: bool = False


PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        Provider("anthropic", "Claude (Anthropic)", "claude-opus-5-5", "Anthropic"),
        Provider("openai", "OpenAI", "", "OpenAI"),
        Provider("gemini", "Google Gemini", "", "Google"),
        Provider(
            "openai_compatible",
            "OpenAI-compatible endpoint",
            "",
            "the endpoint you enter",
            needs_base_url=True,
            key_optional=True,
        ),
    )
}


@dataclass(frozen=True)
class ModelChoice:
    id: str
    label: str
    # True/False when the provider says whether the model reads images; None when it doesn't say.
    images: bool | None = None
    # For a self-hosted endpoint: what the tool knows about this open model (licence, limits).
    preset: dict | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "images": self.images,
            "preset": self.preset,
        }


class ProviderError(Exception):
    """A provider request failed; the message is for the person, in plain words."""


def base_url_problem(url: str) -> str | None:
    """Why this endpoint address can't be used, or None. http is allowed (a model on your own
    network often has no certificate); the settings page warns when a key would go over it."""
    if len(url) > MAX_BASE_URL:
        return "the address is too long"
    try:
        parts = urlsplit(url)
    except ValueError:
        return "not a web address"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "enter an http:// or https:// address, like http://localhost:11434/v1"
    if parts.username or parts.password:
        return "put the key in the key field, not in the address"
    if parts.query or parts.fragment:
        return "the address can't have ? or # parts"
    return None


def is_loopback(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def leaves_machine(provider_id: str, base_url: str = "") -> bool:
    """Whether requests to this provider leave this computer. An OpenAI-compatible endpoint on
    localhost (Ollama, LM Studio, llama.cpp, vLLM on this machine) keeps everything here."""
    if provider_id == "openai_compatible":
        return not (base_url and is_loopback(base_url))
    return True


def unencrypted(provider_id: str, base_url: str = "") -> bool:
    """A key and page crops would cross the network without TLS."""
    return (
        provider_id == "openai_compatible"
        and urlsplit(base_url).scheme == "http"
        and not is_loopback(base_url)
    )


def list_models(
    provider_id: str, key: str | None, base_url: str = "", timeout: float = TIMEOUT
) -> list[ModelChoice]:
    """The models this key can use, sorted by name. Raises ProviderError in plain words."""
    lister = _LISTERS.get(provider_id)
    if lister is None:
        raise ProviderError("unknown provider")
    provider = PROVIDERS[provider_id]
    if not key and not provider.key_optional:
        raise ProviderError("add a key first")
    if provider.needs_base_url:
        if not base_url:
            raise ProviderError("enter the endpoint's address first")
        problem = base_url_problem(base_url)
        if problem:
            raise ProviderError(problem)
    models = lister(key or "", base_url, timeout)
    return sorted(models, key=lambda m: m.id)


def _anthropic(key: str, base_url: str, timeout: float) -> list[ModelChoice]:
    import anthropic

    client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=1)
    try:
        page = client.models.list(limit=100)
        out = []
        for m in page:
            caps = m.capabilities
            images = caps.image_input.supported if caps and caps.image_input else None
            out.append(ModelChoice(m.id, m.display_name or m.id, images))
        return out
    except anthropic.AuthenticationError as e:
        raise ProviderError(
            "the key was refused (check it in the Claude Console)"
        ) from e
    except anthropic.PermissionDeniedError as e:
        raise ProviderError("this key may not list models") from e
    except anthropic.RateLimitError as e:
        raise ProviderError("rate limited: try again in a minute") from e
    except anthropic.APIConnectionError as e:
        raise ProviderError("could not reach Anthropic (network or proxy)") from e
    except anthropic.APIStatusError as e:
        raise ProviderError(f"Anthropic answered {e.status_code}") from e
    finally:
        client.close()


def _openai(key: str, base_url: str, timeout: float) -> list[ModelChoice]:
    import openai

    # Local servers (Ollama, LM Studio, llama.cpp) take any key; the SDK insists on one.
    client = openai.OpenAI(
        api_key=key or "no-key",
        base_url=base_url or None,
        timeout=timeout,
        max_retries=1,
    )
    where = "the endpoint" if base_url else "OpenAI"
    try:
        return [ModelChoice(m.id, m.id) for m in client.models.list()]
    except openai.AuthenticationError as e:
        raise ProviderError(f"the key was refused by {where}") from e
    except openai.PermissionDeniedError as e:
        raise ProviderError("this key may not list models") from e
    except openai.NotFoundError as e:
        raise ProviderError(
            "no model list at that address (OpenAI-compatible servers usually end in /v1)"
        ) from e
    except openai.RateLimitError as e:
        raise ProviderError("rate limited: try again in a minute") from e
    except openai.APIConnectionError as e:
        raise ProviderError(
            f"could not reach {where} (address, network or proxy)"
        ) from e
    except openai.APIStatusError as e:
        raise ProviderError(f"{where} answered {e.status_code}") from e
    finally:
        client.close()


MAX_PROBED = 40  # models asked about one by one (Ollama); more is a slow settings page


def _endpoint(key: str, base_url: str, timeout: float) -> list[ModelChoice]:
    """An OpenAI-compatible server's models, with whether each reads images where the server
    says (llama.cpp in its model list, LM Studio and Ollama through their own API) and the
    preset the tool has for it. Only model names are asked about, never a document."""
    import openai

    client = openai.OpenAI(
        api_key=key or "no-key", base_url=base_url, timeout=timeout, max_retries=1
    )
    try:
        listed = list(client.models.list())
    except openai.AuthenticationError as e:
        raise ProviderError("the key was refused by the endpoint") from e
    except openai.PermissionDeniedError as e:
        raise ProviderError("this key may not list models") from e
    except openai.NotFoundError as e:
        raise ProviderError(
            "no model list at that address (OpenAI-compatible servers usually end in /v1)"
        ) from e
    except openai.APIConnectionError as e:
        raise ProviderError(
            "could not reach the endpoint (address, network or proxy)"
        ) from e
    except openai.APIStatusError as e:
        raise ProviderError(f"the endpoint answered {e.status_code}") from e
    finally:
        client.close()
    images: dict[str, bool] = {}
    for (
        m
    ) in listed:  # llama.cpp: "architecture": {"input_modalities": ["text", "image"]}
        arch = (m.model_extra or {}).get("architecture")
        if isinstance(arch, dict) and isinstance(arch.get("input_modalities"), list):
            images[m.id] = "image" in arch["input_modalities"]
    missing = [m.id for m in listed if m.id not in images]
    if missing:
        images |= _server_says(base_url, key, min(timeout, 5.0), missing)
    out = []
    for m in listed:
        preset = preset_for(m.id)
        out.append(
            ModelChoice(
                m.id, m.id, images.get(m.id), preset.to_dict() if preset else None
            )
        )
    return out


def _server_says(
    base_url: str, key: str, timeout: float, ids: list[str]
) -> dict[str, bool]:
    """Ask LM Studio or Ollama, at the server's root, which models read images. Any failure
    means "the server doesn't say"."""
    import httpx

    parts = urlsplit(base_url)
    root = f"{parts.scheme}://{parts.netloc}"
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    found: dict[str, bool] = {}
    try:
        with httpx.Client(timeout=timeout, headers=headers) as http:
            # LM Studio: GET /api/v0/models -> {"data": [{"id", "type": "vlm" | "llm" ...}]}
            r = http.get(f"{root}/api/v0/models")
            if r.status_code == 200 and isinstance(r.json().get("data"), list):
                for m in r.json()["data"]:
                    if m.get("type") in ("vlm", "llm"):
                        found[m.get("id")] = m["type"] == "vlm"
                return found
            # Ollama: POST /api/show {"model"} -> {"capabilities": ["completion", "vision"]}
            if http.get(f"{root}/api/tags").status_code != 200:
                return found
            for mid in ids[:MAX_PROBED]:
                r = http.post(f"{root}/api/show", json={"model": mid})
                caps = r.json().get("capabilities") if r.status_code == 200 else None
                if isinstance(caps, list):
                    found[mid] = "vision" in caps
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    return found


def _gemini(key: str, base_url: str, timeout: float) -> list[ModelChoice]:
    from google import genai
    from google.genai import errors, types

    client = genai.Client(
        api_key=key, http_options=types.HttpOptions(timeout=int(timeout * 1000))
    )
    try:
        out = []
        for m in client.models.list():
            if m.supported_actions and "generateContent" not in m.supported_actions:
                continue  # embedding and other non-chat models
            mid = (m.name or "").removeprefix("models/")
            if mid:
                out.append(ModelChoice(mid, m.display_name or mid))
        return out
    except errors.ClientError as e:
        if e.code in (400, 401, 403):
            raise ProviderError("the key was refused by Google") from e
        if e.code == 429:
            raise ProviderError("rate limited: try again in a minute") from e
        raise ProviderError(f"Google answered {e.code}") from e
    except errors.APIError as e:
        raise ProviderError(f"Google answered {e.code}") from e
    except (OSError, *_transport_errors()) as e:
        raise ProviderError("could not reach Google (network or proxy)") from e
    finally:
        client.close()


def _transport_errors() -> tuple[type[Exception], ...]:
    """google-genai lets the HTTP library's network errors through (httpx2, or httpx)."""
    found: list[type[Exception]] = []
    for name in ("httpx2", "httpx"):
        try:
            found.append(__import__(name).TransportError)
        except ImportError:
            pass
    return tuple(found)


_LISTERS: dict[str, Callable[[str, str, float], list[ModelChoice]]] = {
    "anthropic": _anthropic,
    "openai": _openai,
    "gemini": _gemini,
    "openai_compatible": _endpoint,
}
