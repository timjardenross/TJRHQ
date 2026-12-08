"""8 Dec 2026 E2/E3: local execution is established from the daemon's own metadata over loopback, never from a model
name or a private address."""

from __future__ import annotations

import pytest

from core.security import local_inference as li
from core.security import personal_data_policy as pdp

LOCAL = {"name": "qwen3:8b", "model": "qwen3:8b", "size": 5_225_388_164}
CLOUD_ALIAS = {"name": "mymodel:latest", "model": "mymodel:latest", "size": 306, "remote_host": "https://ollama.com"}


def fetcher(tags, show=None):
    def fetch(url, body=None):
        if url.endswith("/api/tags"):
            return {"models": tags}
        return show if show is not None else {"details": {"format": "gguf"}}
    return fetch


@pytest.fixture(autouse=True)
def _clear_cache():
    li._cache.clear()


def test_verified_local_model_on_loopback():
    assert li.verified_local("http://127.0.0.1:11434", "qwen3:8b", fetch=fetcher([LOCAL]))


@pytest.mark.parametrize("url", ["http://10.0.0.5:11434", "http://192.168.1.2:11434", "http://box.local:11434",
                                 "http://svc.internal:11434", "https://127.0.0.1:11434", "http://127.0.0.1:11434/proxy",
                                 "http://user:pw@127.0.0.1:11434", "https://ollama.com", "not a url", ""])
def test_private_or_odd_addresses_are_not_local(url):
    assert not li.verified_local(url, "qwen3:8b", fetch=fetcher([LOCAL]))


def test_cloud_alias_with_innocent_name_is_refused_by_metadata():
    assert not li.verified_local("http://localhost:11434", "mymodel:latest", fetch=fetcher([CLOUD_ALIAS]))


@pytest.mark.parametrize("show", [{"remote_host": "x", "details": {"format": "gguf"}}, {"error": "nope"}, {"details": {"format": "safetensors"}}])
def test_show_metadata_must_confirm_local_gguf(show):
    assert not li.verified_local("http://localhost:11434", "qwen3:8b", fetch=fetcher([LOCAL], show))


def test_unlisted_duplicated_or_tiny_models_are_refused():
    assert not li.verified_local("http://localhost:11434", "qwen3:8b", fetch=fetcher([]))
    assert not li.verified_local("http://localhost:11434", "qwen3:8b", fetch=fetcher([LOCAL, LOCAL]))
    assert not li.verified_local("http://localhost:11434", "qwen3:8b", fetch=fetcher([{**LOCAL, "size": 1000}]))


def test_unreachable_daemon_is_not_local():
    def boom(url, body=None):
        raise OSError("refused")
    assert not li.verified_local("http://localhost:11434", "qwen3:8b", fetch=boom)


@pytest.mark.parametrize("model", ["gpt-oss:20b-cloud", "glm-5.3:cloud", "x-cloud-y", ""])
def test_cloud_named_or_missing_models_are_refused_without_a_query(model):
    def never(url, body=None):
        raise AssertionError("queried")
    assert not li.verified_local("http://localhost:11434", model, fetch=never)


def test_is_local_target_uses_verification(monkeypatch):
    monkeypatch.setattr(li, "verified_local", lambda url, model: model == "qwen3:8b" and url.startswith("http://127."))
    assert pdp.is_local_target("http://127.0.0.1:11434", "qwen3:8b")
    assert not pdp.is_local_target("http://10.1.1.1:11434", "qwen3:8b")
    assert not pdp.is_local_target("http://127.0.0.1:11434", "glm-5.3:cloud")
    assert pdp.is_local_target("http://127.0.0.1:8891")          # URL-only checks: loopback
    assert not pdp.is_local_target("http://192.168.0.2:8891")
