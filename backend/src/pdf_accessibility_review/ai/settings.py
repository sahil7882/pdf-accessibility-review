"""AI settings: which provider, which model, whether it is turned on. Keys go to the keychain.

    DATA/settings.json   {"ai": {"enabled", "enabled_at", "provider", "providers": {id: {"model",
                         "base_url", "parallel"}}}}; no secrets
    keychain             service "pdf-accessibility-review", one entry per provider ("ai-key:<id>")

The browser only ever learns whether a key is stored (`has_key`), never the key.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import keyring
import keyring.errors

from pdf_accessibility_review import logs
from pdf_accessibility_review.ai.providers import (
    MAX_KEY,
    MAX_MODEL,
    PROVIDERS,
    base_url_problem,
    leaves_machine,
    unencrypted,
)

SERVICE = "pdf-accessibility-review"
MAX_PARALLEL = 16  # requests at a time to a self-hosted endpoint
CLOUD_PARALLEL = 4
FILE = "settings.json"

log = logs.get("ai")

# Friendly names for the keychains keyring picks on each system.
_KEYCHAIN_NAMES = {
    "keyring.backends.Windows": "Windows Credential Manager",
    "keyring.backends.macOS": "macOS Keychain",
    "keyring.backends.SecretService": "Secret Service (GNOME Keyring, KeePassXC)",
    "keyring.backends.libsecret": "Secret Service (libsecret)",
    "keyring.backends.kwallet": "KWallet",
}


class SettingsError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


class NoKeychain(Exception):
    """This computer has no keychain keyring can use (a headless Linux server, say)."""


class KeyStore:
    """API keys in the operating system's keychain. `backend` is for tests."""

    def __init__(self, backend: keyring.backend.KeyringBackend | None = None):
        self._backend = backend

    def _keyring(self) -> keyring.backend.KeyringBackend:
        return self._backend or keyring.get_keyring()

    def available(self) -> bool:
        try:
            self._keyring().get_password(SERVICE, "ai-probe")
            return True
        except keyring.errors.KeyringError:
            return False

    def name(self) -> str:
        kr = self._keyring()
        module = type(kr).__module__
        return _KEYCHAIN_NAMES.get(module, type(kr).__name__)

    def get(self, provider_id: str) -> str | None:
        try:
            key = self._keyring().get_password(SERVICE, _user(provider_id))
        except keyring.errors.KeyringError:
            return None
        if key:
            logs.add_secret(key)  # never in a log line, whichever library writes it
        return key

    def set(self, provider_id: str, key: str) -> None:
        try:
            self._keyring().set_password(SERVICE, _user(provider_id), key)
        except keyring.errors.KeyringError as e:
            raise NoKeychain(str(e)) from e
        logs.add_secret(key)

    def delete(self, provider_id: str) -> None:
        try:
            self._keyring().delete_password(SERVICE, _user(provider_id))
        except keyring.errors.PasswordDeleteError:
            pass  # nothing stored
        except keyring.errors.KeyringError as e:
            raise NoKeychain(str(e)) from e


def _user(provider_id: str) -> str:
    return f"ai-key:{provider_id}"


def _defaults() -> dict:
    return {
        "enabled": False,
        "enabled_at": None,
        "provider": None,
        "providers": {
            p.id: {
                "model": p.default_model,
                "base_url": "",
                # A model on one machine answers one image at a time; a cloud API takes more.
                "parallel": 1 if p.needs_base_url else CLOUD_PARALLEL,
            }
            for p in PROVIDERS.values()
        },
    }


def _text_problem(value: object, what: str, limit: int) -> str | None:
    if not isinstance(value, str):
        return f"{what} must be text"
    if len(value) > limit:
        return f"{what} is too long"
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return f"{what} has control characters"
    return None


def _parallel_ok(n: object) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= MAX_PARALLEL


class AiSettings:
    def __init__(self, data_dir: Path, keys: KeyStore | None = None):
        self.path = Path(data_dir) / FILE
        self.keys = keys or KeyStore()
        self._lock = threading.Lock()

    # -- stored state -------------------------------------------------------------------------

    def _load(self) -> dict:
        data = _defaults()
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8")).get("ai", {})
        except FileNotFoundError:
            return data
        except (OSError, ValueError, AttributeError):
            log.warning("settings file unreadable; using defaults")
            return data
        if isinstance(stored.get("enabled"), bool):
            data["enabled"] = stored["enabled"]
        if isinstance(stored.get("enabled_at"), (int, float)):
            data["enabled_at"] = stored["enabled_at"]
        if stored.get("provider") in PROVIDERS:
            data["provider"] = stored["provider"]
        for pid, conf in (stored.get("providers") or {}).items():
            if pid in PROVIDERS and isinstance(conf, dict):
                for field in ("model", "base_url"):
                    if isinstance(conf.get(field), str):
                        data["providers"][pid][field] = conf[field]
                n = conf.get("parallel")
                if PROVIDERS[pid].needs_base_url and _parallel_ok(n):
                    data["providers"][pid]["parallel"] = n
        if data["enabled"] and data["provider"] is None:
            data["enabled"] = False
        return data

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ai": data}, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # -- what the browser sees ----------------------------------------------------------------

    def public(self) -> dict:
        with self._lock:
            data = self._load()
        return self._public(data)

    def _public(self, data: dict) -> dict:
        available = self.keys.available()
        providers = []
        for p in PROVIDERS.values():
            conf = data["providers"][p.id]
            providers.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "model": conf["model"],
                    "default_model": p.default_model,
                    "base_url": conf["base_url"],
                    "parallel": conf["parallel"],
                    "needs_base_url": p.needs_base_url,
                    "key_optional": p.key_optional,
                    "has_key": available and bool(self.keys.get(p.id)),
                    "destination": p.destination,
                    "leaves_machine": leaves_machine(p.id, conf["base_url"]),
                    "unencrypted": unencrypted(p.id, conf["base_url"]),
                }
            )
        active = data["provider"]
        on = data["enabled"] and active is not None
        return {
            "enabled": on,
            "enabled_at": data["enabled_at"] if on else None,
            "provider": active,
            "leaves_machine": on
            and leaves_machine(active, data["providers"][active]["base_url"]),
            "keychain": {"available": available, "name": self.keys.name()},
            "providers": providers,
        }

    # -- changes ------------------------------------------------------------------------------

    def update(self, body: object) -> dict:
        """Apply {enabled?, provider?, providers?: {id: {model?, base_url?, parallel?}}};
        returns public(). `parallel` is for the OpenAI-compatible endpoint only."""
        if not isinstance(body, dict):
            raise SettingsError(["send a JSON object"])
        problems: list[str] = []
        unknown = set(body) - {"enabled", "provider", "providers"}
        if unknown:
            problems.append(f"unknown fields: {', '.join(sorted(unknown))}")
        with self._lock:
            data = self._load()
            was_on, was_provider = data["enabled"], data["provider"]
            if "provider" in body:
                if body["provider"] is not None and body["provider"] not in PROVIDERS:
                    problems.append("unknown provider")
                else:
                    data["provider"] = body["provider"]
            if "enabled" in body:
                if not isinstance(body["enabled"], bool):
                    problems.append("enabled must be true or false")
                else:
                    data["enabled"] = body["enabled"]
            confs = body.get("providers", {})
            if not isinstance(confs, dict):
                problems.append("providers must be an object")
                confs = {}
            for pid, conf in confs.items():
                if pid not in PROVIDERS:
                    problems.append(f"unknown provider {pid!r}")
                    continue
                if not isinstance(conf, dict) or set(conf) - {
                    "model",
                    "base_url",
                    "parallel",
                }:
                    problems.append(
                        f"{pid}: only model, base_url and parallel can be set"
                    )
                    continue
                if "parallel" in conf:
                    if not PROVIDERS[pid].needs_base_url:
                        problems.append(f"{pid}: parallel is set for an endpoint only")
                    elif not _parallel_ok(conf["parallel"]):
                        problems.append(
                            f"{pid}: parallel must be a whole number from 1 to {MAX_PARALLEL}"
                        )
                    else:
                        data["providers"][pid]["parallel"] = conf["parallel"]
                if "model" in conf:
                    p = _text_problem(conf["model"], f"{pid} model", MAX_MODEL)
                    if p:
                        problems.append(p)
                    else:
                        data["providers"][pid]["model"] = conf["model"].strip()
                if "base_url" in conf:
                    url = conf["base_url"]
                    p = _text_problem(url, f"{pid} address", 500) or (
                        base_url_problem(url.strip()) if url.strip() else None
                    )
                    if p:
                        problems.append(f"{pid}: {p}")
                    else:
                        data["providers"][pid]["base_url"] = url.strip().rstrip("/")
            if data["enabled"] and not problems:
                problems += self._ready_problems(data)
            if problems:
                raise SettingsError(problems)
            if not data["enabled"]:
                data["enabled_at"] = None
            elif not was_on or was_provider != data["provider"]:
                data["enabled_at"] = time.time()
            self._save(data)
            if data["enabled"] != was_on or data["provider"] != was_provider:
                log.info(
                    "AI provider %s: %s",
                    data["provider"],
                    "on" if data["enabled"] else "off",
                )
        return self._public(data)

    def _ready_problems(self, data: dict) -> list[str]:
        pid = data["provider"]
        if pid is None:
            return ["choose a provider before turning AI on"]
        provider = PROVIDERS[pid]
        conf = data["providers"][pid]
        problems = []
        if not conf["model"]:
            problems.append(f"choose a {provider.name} model before turning AI on")
        if provider.needs_base_url and not conf["base_url"]:
            problems.append("enter the endpoint's address before turning AI on")
        if not provider.key_optional and not self.keys.get(pid):
            problems.append(f"save a {provider.name} key before turning AI on")
        return problems

    def set_key(self, provider_id: str, key: object) -> dict:
        if provider_id not in PROVIDERS:
            raise SettingsError(["unknown provider"])
        if not isinstance(key, str) or not key.strip():
            raise SettingsError(["paste the key"])
        key = key.strip()
        problem = _text_problem(key, "the key", MAX_KEY)
        if problem or any(c.isspace() for c in key):
            raise SettingsError([problem or "the key has spaces in it"])
        self.keys.set(provider_id, key)
        log.info("AI key saved for %s", provider_id)
        return self.public()

    def delete_key(self, provider_id: str) -> dict:
        if provider_id not in PROVIDERS:
            raise SettingsError(["unknown provider"])
        self.keys.delete(provider_id)
        log.info("AI key removed for %s", provider_id)
        with self._lock:
            data = self._load()
            # Without its key the active provider can't run: turn AI off rather than fail later.
            if (
                data["enabled"]
                and data["provider"] == provider_id
                and not PROVIDERS[provider_id].key_optional
            ):
                data["enabled"], data["enabled_at"] = False, None
                self._save(data)
                log.info("AI provider %s: off (key removed)", provider_id)
        return self.public()

    def reader(self):
        """An AiReader for the provider that is on, or None while AI is off."""
        from pdf_accessibility_review.ai.vision import AiReader

        with self._lock:
            data = self._load()
        pid = data["provider"]
        if not data["enabled"] or pid is None:
            return None
        conf = data["providers"][pid]
        if not conf["model"]:
            return None
        return AiReader(
            pid, conf["model"], self.keys.get(pid), conf["base_url"], conf["parallel"]
        )

    def connection(self, provider_id: str) -> tuple[str | None, str]:
        """(key, base_url) for a request to this provider. Server side only."""
        if provider_id not in PROVIDERS:
            raise SettingsError(["unknown provider"])
        with self._lock:
            data = self._load()
        return self.keys.get(provider_id), data["providers"][provider_id]["base_url"]
