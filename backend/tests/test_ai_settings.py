"""AI provider settings: keys in a keychain (an in-memory one here), never sent back; turning AI
on needs a model and a key; listing models goes through each official SDK (against a local
stand-in server, so no network and no real key)."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import keyring.backend
import keyring.errors
import pytest
from fastapi.testclient import TestClient

from pdfua_remediator import logs
from pdfua_remediator.ai import providers
from pdfua_remediator.ai.providers import ModelChoice, ProviderError
from pdfua_remediator.ai.settings import AiSettings, KeyStore
from pdfua_remediator.server.app import create_app
from pdfua_remediator.server.store import Store
from pdfua_remediator.server.worker import Worker

TOKEN = "t" * 43
HOST = "testserver"
KEY = "sk-test-0123456789abcdef"


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self.items[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.items:
            raise keyring.errors.PasswordDeleteError("not stored")
        del self.items[(service, username)]


class NoKeyring(keyring.backend.KeyringBackend):
    priority = 0

    def get_password(self, service, username):
        raise keyring.errors.NoKeyringError("no backend")

    def set_password(self, service, username, password):
        raise keyring.errors.NoKeyringError("no backend")

    def delete_password(self, service, username):
        raise keyring.errors.NoKeyringError("no backend")


@pytest.fixture
def api(tmp_path):
    store = Store(tmp_path / "data")
    ring = MemoryKeyring()
    calls = []

    def lister(provider, key, base_url):
        calls.append((provider, key, base_url))
        if key == "bad":
            raise ProviderError("the key was refused")
        return [ModelChoice("m-2", "Model 2", True), ModelChoice("m-1", "Model 1")]

    app = create_app(
        store,
        TOKEN,
        {HOST},
        Worker(store, detect=lambda p: {}),
        ai_settings=AiSettings(store.data_dir, KeyStore(ring)),
        model_lister=lister,
    )
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        yield client, ring, calls, store.data_dir


def provider(settings: dict, pid: str) -> dict:
    return next(p for p in settings["providers"] if p["id"] == pid)


def test_defaults_are_off_and_local(api):
    client, *_ = api
    s = client.get("/api/settings/ai").json()
    assert s["enabled"] is False and s["leaves_machine"] is False
    assert s["provider"] is None
    assert s["keychain"]["available"] is True
    assert [p["id"] for p in s["providers"]] == [
        "anthropic",
        "openai",
        "gemini",
        "openai_compatible",
    ]
    claude = provider(s, "anthropic")
    assert claude["model"] == "claude-opus-5-5" and claude["has_key"] is False


def test_a_saved_key_is_kept_in_the_keychain_and_never_sent_back(api):
    client, ring, _, data_dir = api
    r = client.put("/api/settings/ai/anthropic/key", json={"key": f"  {KEY}\n"})
    assert r.status_code == 200
    assert provider(r.json(), "anthropic")["has_key"] is True
    assert ring.items[("pdfua-remediator", "ai-key:anthropic")] == KEY
    assert KEY not in r.text
    assert KEY not in client.get("/api/settings/ai").text
    client.put("/api/settings/ai", json={"provider": "anthropic"})
    assert KEY not in (data_dir / "settings.json").read_text(encoding="utf-8")


def test_bad_keys_are_refused(api):
    client, *_ = api
    for body in ({}, {"key": ""}, {"key": "a b"}, {"key": 5}, {"key": "x\x00y"}):
        r = client.put("/api/settings/ai/openai/key", json=body)
        assert r.status_code == 422, body
    assert client.put("/api/settings/ai/nope/key", json={"key": KEY}).status_code == 404


def test_turning_ai_on_needs_a_model_and_a_key(api):
    client, *_ = api
    r = client.put("/api/settings/ai", json={"enabled": True})
    assert r.status_code == 422
    assert "choose a provider" in r.json()["detail"]["problems"][0]

    r = client.put("/api/settings/ai", json={"enabled": True, "provider": "openai"})
    problems = r.json()["detail"]["problems"]
    assert any("model" in p for p in problems) and any("key" in p for p in problems)
    assert client.get("/api/settings/ai").json()["enabled"] is False

    client.put("/api/settings/ai/openai/key", json={"key": KEY})
    r = client.put(
        "/api/settings/ai",
        json={
            "enabled": True,
            "provider": "openai",
            "providers": {"openai": {"model": "m-1"}},
        },
    )
    assert r.status_code == 200
    s = r.json()
    assert s["enabled"] is True and s["provider"] == "openai"
    assert s["leaves_machine"] is True and s["enabled_at"] > 0

    off = client.put("/api/settings/ai", json={"enabled": False}).json()
    assert off["enabled"] is False and off["enabled_at"] is None
    assert provider(off, "openai")["model"] == "m-1"  # choices kept


def test_removing_the_active_key_turns_ai_off(api):
    client, ring, *_ = api
    client.put("/api/settings/ai/anthropic/key", json={"key": KEY})
    assert client.put(
        "/api/settings/ai", json={"enabled": True, "provider": "anthropic"}
    ).json()["enabled"]
    s = client.delete("/api/settings/ai/anthropic/key").json()
    assert s["enabled"] is False
    assert provider(s, "anthropic")["has_key"] is False
    assert not ring.items
    # removing a key that isn't there is fine
    assert client.delete("/api/settings/ai/gemini/key").status_code == 200


def test_a_local_endpoint_needs_no_key_and_stays_on_this_computer(api):
    client, *_ = api
    r = client.put(
        "/api/settings/ai",
        json={
            "enabled": True,
            "provider": "openai_compatible",
            "providers": {
                "openai_compatible": {
                    "model": "qwen2.5vl",
                    "base_url": "http://localhost:11434/v1/",
                }
            },
        },
    )
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["enabled"] is True and s["leaves_machine"] is False
    local = provider(s, "openai_compatible")
    assert local["base_url"] == "http://localhost:11434/v1"
    assert local["unencrypted"] is False

    s = client.put(
        "/api/settings/ai",
        json={
            "providers": {"openai_compatible": {"base_url": "http://10.0.0.5:8000/v1"}}
        },
    ).json()
    assert s["leaves_machine"] is True
    assert provider(s, "openai_compatible")["unencrypted"] is True


@pytest.mark.parametrize(
    "url",
    [
        "ftp://host/v1",
        "localhost:11434",
        "http://user:pw@host/v1",
        "http://host/v1?x=1",
        "http://host/v1#a",
        "http://" + "a" * 600,
    ],
)
def test_bad_endpoint_addresses_are_refused(api, url):
    client, *_ = api
    r = client.put(
        "/api/settings/ai", json={"providers": {"openai_compatible": {"base_url": url}}}
    )
    assert r.status_code == 422


def test_bad_settings_bodies_are_refused(api):
    client, *_ = api
    for body in (
        [],
        {"enabled": "yes"},
        {"provider": "nope"},
        {"other": 1},
        {"providers": {"nope": {}}},
        {"providers": {"openai": {"key": KEY}}},
        {"providers": {"openai": {"model": 5}}},
        {"providers": []},
    ):
        assert client.put("/api/settings/ai", json=body).status_code == 422, body
    assert (
        client.put(
            "/api/settings/ai",
            content=b"{",
            headers={"Content-Type": "application/json"},
        ).status_code
        == 400
    )


def test_listing_models_uses_the_stored_key_and_address(api):
    client, _, calls, _ = api
    client.put("/api/settings/ai/openai/key", json={"key": KEY})
    r = client.post("/api/settings/ai/openai/models").json()
    assert r == {
        "ok": True,
        "models": [
            {"id": "m-2", "label": "Model 2", "images": True},
            {"id": "m-1", "label": "Model 1", "images": None},
        ],
    }
    assert calls[-1] == ("openai", KEY, "")

    client.put("/api/settings/ai/gemini/key", json={"key": "bad"})
    r = client.post("/api/settings/ai/gemini/models").json()
    assert r == {"ok": False, "message": "the key was refused"}
    assert client.post("/api/settings/ai/nope/models").status_code == 404


def test_without_a_keychain_keys_cannot_be_saved(tmp_path):
    store = Store(tmp_path / "data")
    app = create_app(
        store,
        TOKEN,
        {HOST},
        Worker(store, detect=lambda p: {}),
        ai_settings=AiSettings(store.data_dir, KeyStore(NoKeyring())),
    )
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        s = client.get("/api/settings/ai").json()
        assert s["keychain"]["available"] is False
        r = client.put("/api/settings/ai/openai/key", json={"key": KEY})
        assert r.status_code == 503


def test_a_damaged_settings_file_falls_back_to_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    s = AiSettings(tmp_path, KeyStore(MemoryKeyring())).public()
    assert s["enabled"] is False and s["provider"] is None
    (tmp_path / "settings.json").write_text(
        json.dumps({"ai": {"enabled": True, "provider": None}}), encoding="utf-8"
    )
    assert AiSettings(tmp_path, KeyStore(MemoryKeyring())).public()["enabled"] is False


def test_keys_are_redacted_from_logs(tmp_path):
    path = logs.setup(tmp_path, "test")
    try:
        KeyStore(MemoryKeyring()).set("openai", KEY)
        logging.getLogger("openai").warning("Authorization: Bearer %s", KEY)
        logs.flush()
        text = path.read_text(encoding="utf-8")
        assert "Bearer ***" in text and KEY not in text
    finally:
        for h in [
            h for h in logging.getLogger().handlers if getattr(h, "_pdfua", False)
        ]:
            logging.getLogger().removeHandler(h)
            h.close()


# -- the real SDKs, against a local stand-in server ---------------------------------------


class Standin:
    """Answers GET with a fixed JSON body and status, and records the headers it got."""

    def __init__(self, status: int, body: dict):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, dict(self.headers)))
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def standin():
    made = []

    def make(status, body):
        s = Standin(status, body)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()


def test_openai_compatible_models_through_the_openai_sdk(standin):
    s = standin(
        200,
        {
            "object": "list",
            "data": [
                {
                    "id": "qwen2.5vl:7b",
                    "object": "model",
                    "created": 0,
                    "owned_by": "me",
                },
                {"id": "gemma3:4b", "object": "model", "created": 0, "owned_by": "me"},
            ],
        },
    )
    models = providers.list_models("openai_compatible", None, f"{s.url}/v1")
    assert [m.id for m in models] == ["gemma3:4b", "qwen2.5vl:7b"]
    assert s.seen[0][0] == "/v1/models"


def test_a_refused_key_is_said_in_plain_words(standin):
    s = standin(401, {"error": {"message": "bad key", "type": "invalid_request_error"}})
    with pytest.raises(ProviderError, match="refused"):
        providers.list_models("openai_compatible", "bad", f"{s.url}/v1")


def test_an_unreachable_endpoint_is_said_in_plain_words():
    with pytest.raises(ProviderError, match="could not reach"):
        providers.list_models(
            "openai_compatible", None, "http://127.0.0.1:9/v1", timeout=3
        )


def test_claude_models_through_the_anthropic_sdk(standin, monkeypatch):
    s = standin(
        200,
        {
            "data": [
                {
                    "type": "model",
                    "id": "claude-opus-5-5",
                    "display_name": "Claude Opus 5.5",
                    "created_at": "2026-01-01T00:00:00Z",
                    "capabilities": {"image_input": {"supported": True}},
                }
            ],
            "has_more": False,
            "first_id": "claude-opus-5-5",
            "last_id": "claude-opus-5-5",
        },
    )
    monkeypatch.setenv("ANTHROPIC_BASE_URL", s.url)
    models = providers.list_models("anthropic", KEY, "")
    assert models == [ModelChoice("claude-opus-5-5", "Claude Opus 5.5", True)]
    path, headers = s.seen[0]
    assert path.startswith("/v1/models")
    sent = {k.lower(): v for k, v in headers.items()}
    assert KEY in (
        sent.get("x-api-key"),
        sent.get("authorization", "").removeprefix("Bearer "),
    )


def test_gemini_models_through_the_google_genai_sdk(standin, monkeypatch):
    s = standin(
        200,
        {
            "models": [
                {
                    "name": "models/gemini-test",
                    "displayName": "Gemini Test",
                    "supportedGenerationMethods": ["generateContent", "countTokens"],
                },
                {
                    "name": "models/text-embedding-test",
                    "displayName": "Embedding",
                    "supportedGenerationMethods": ["embedContent"],
                },
            ]
        },
    )
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", s.url)
    models = providers.list_models("gemini", KEY, "")
    assert models == [ModelChoice("gemini-test", "Gemini Test")]


def test_a_provider_needing_a_key_is_not_called_without_one():
    with pytest.raises(ProviderError, match="key"):
        providers.list_models("anthropic", None, "")
    with pytest.raises(ProviderError, match="address"):
        providers.list_models("openai_compatible", None, "")
