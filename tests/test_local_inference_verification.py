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


# -- Codex HOLD (PR 926): assurance is fresh for every dispatch; a past pass authorises nothing -----------------------

class MutableDaemon:
    """A daemon whose answers can change between calls; records every request."""

    def __init__(self):
        self.tags = [LOCAL]
        self.show = {"details": {"format": "gguf"}}
        self.calls = []

    def __call__(self, url, body=None):
        self.calls.append(url)
        if url.endswith("/api/tags"):
            return {"models": self.tags}
        return self.show


URL = "http://127.0.0.1:11434"


def test_same_name_repointed_to_cloud_alias_is_refused_on_second_dispatch():
    d = MutableDaemon()
    assert li.verified_local(URL, "qwen3:8b", fetch=d)
    d.tags = [{**LOCAL, "size": 306, "remote_host": "https://ollama.com", "remote_model": "x:480b"}]
    assert not li.verified_local(URL, "qwen3:8b", fetch=d)


@pytest.mark.parametrize("change", ["show_remote", "model_gone", "show_error", "daemon_down"])
def test_show_remote_or_model_disappears_is_refused_on_second_dispatch(change):
    d = MutableDaemon()
    assert li.verified_local(URL, "qwen3:8b", fetch=d)
    if change == "show_remote":
        d.show = {"details": {"format": "gguf"}, "remote_host": "https://ollama.com"}
    elif change == "model_gone":
        d.tags = []
    elif change == "show_error":
        d.show = {"error": "model not found"}
    else:
        def down(url, body=None):
            raise OSError("daemon down")
        d = down
    assert not li.verified_local(URL, "qwen3:8b", fetch=d)


def test_every_call_queries_the_daemon_and_nothing_is_reused_from_a_prior_pass():
    d = MutableDaemon()
    for _ in range(3):
        assert li.verified_local(URL, "qwen3:8b", fetch=d)
    assert d.calls.count(f"{URL}/api/tags") == 3 and d.calls.count(f"{URL}/api/show") == 3
    assert not hasattr(li, "_cache")


def test_restart_or_replacement_inside_former_window_does_not_reuse_old_success():
    d = MutableDaemon()
    assert li.verified_local(URL, "qwen3:8b", fetch=d)
    replacement = MutableDaemon()                    # restarted/replaced daemon: same name, model absent
    replacement.tags = []
    assert not li.verified_local(URL, "qwen3:8b", fetch=replacement)
    assert replacement.calls, "the replacement was asked, not assumed"
