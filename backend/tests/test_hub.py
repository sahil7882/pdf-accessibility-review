"""Models load from the cache first and go online only to download a missing one."""

import pytest
from huggingface_hub import constants

from pdf_accessibility_review import hub


def test_a_cached_model_never_goes_online():
    calls = []
    assert hub.cache_first(lambda local: calls.append(local) or "model", "m") == "model"
    assert calls == [True]


def test_a_missing_model_is_downloaded_once(caplog):
    calls = []

    def load(local):
        calls.append(local)
        if local:
            raise FileNotFoundError("not in the cache")
        return "model"

    with caplog.at_level("INFO", logger="pdf_accessibility_review.hub"):
        assert hub.cache_first(load, "Layout") == "model"
    assert calls == [True, False]
    assert "Layout: not fully downloaded yet (FileNotFoundError)" in caplog.text


def test_other_failures_are_not_hidden_by_a_download():
    def load(local):
        raise RuntimeError("out of memory")

    with pytest.raises(RuntimeError, match="out of memory"):
        hub.cache_first(load, "m")


def test_hf_hub_offline_means_never_online(monkeypatch):
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", True)
    calls = []

    def load(local):
        calls.append(local)
        raise FileNotFoundError("not in the cache")

    with pytest.raises(FileNotFoundError):
        hub.cache_first(load, "m")
    assert calls == [True]


def test_offline_block_restores_the_flag(monkeypatch):
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", False)
    with hub.offline():
        assert constants.is_offline_mode()
    assert not constants.is_offline_mode()
    with pytest.raises(ValueError), hub.offline():
        raise ValueError
    assert not constants.is_offline_mode()
