"""8 Dec 2026 health information incident containment: health_signal_curation runs only on a positively verified
LOCAL model. No cloud default, no Model Router / Gemini / Mistral fallback, and a loopback endpoint or a model name
alone never establishes local execution. Anything unverifiable abstains (ESCALATE to a human). No test reaches a model.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "health-osint"))

import health_signal_curation as hsc

URL = "http://127.0.0.1:11434"
SIZE = 60_000_000


def _signal():
    return {"signal_id": "sig-1", "title": "t", "description": "d", "signal_type": "study", "health_domain": "x",
            "contributing_factor_type": None, "population_description": None, "study_design": None,
            "fda_flagged": False, "adverse_event_text": None, "source_name": "s", "canonical_url": None}


@pytest.fixture
def blobs(tmp_path, monkeypatch):
    folder = tmp_path / "blobs"
    folder.mkdir()
    weights = folder / "sha256-abc"
    with open(weights, "wb") as f:
        f.truncate(SIZE)                      # sparse: real size, no disk use
    monkeypatch.setattr(hsc, "_OLLAMA_BLOBS", str(folder) + "/")
    return weights


def daemon(tags=None, show=None, fail=False):
    def urlopen(req, timeout=None):
        if fail:
            raise OSError("connection refused")
        url = req if isinstance(req, str) else req.full_url
        body = tags if url.endswith("/api/tags") else show
        cm = mock.MagicMock()
        cm.__enter__.return_value = io.BytesIO(json.dumps(body).encode())
        return cm
    return mock.patch("urllib.request.urlopen", side_effect=urlopen)


def local(model, weights, **over):
    tags = {"models": [{"name": model, "model": model, "size": SIZE, **over.pop("tag", {})}]}
    show = {"details": {"format": "gguf"}, "modelfile": f"FROM {weights}\n", **over.pop("show", {})}
    return tags, show


def test_there_is_no_cloud_default_and_an_unset_model_abstains_without_any_call():
    assert "cloud" not in hsc.CURATION_OLLAMA_MODEL
    with mock.patch.object(hsc, "CURATION_OLLAMA_MODEL", ""), \
         mock.patch("core.llm.provider_chain.call_ollama") as call, mock.patch("urllib.request.urlopen") as net:
        assert hsc._classify(_signal())["decision"] == "ESCALATE"
    call.assert_not_called()
    net.assert_not_called()


def test_no_remote_provider_or_fallback_remains():
    source = (_REPO_ROOT / "tools" / "health-osint" / "health_signal_curation.py").read_text()
    for name in ("call_gemini", "call_mistral", "_call_model_router", "MODEL_ROUTER_URL", "\"gpt-oss"):
        assert name not in source, name


def test_verified_local_model_passes(blobs):
    with daemon(*local("qwen3:8b", blobs)):
        hsc.verify_local_model(URL, "qwen3:8b")


@pytest.mark.parametrize("url", ["http://10.0.0.5:11434", "https://127.0.0.1:11434", "http://ollama.com", "http://127.0.0.1:11434/proxy",
                                 "http://127.0.0.1.evil.example:11434", ""])
def test_non_loopback_endpoint_refused_before_any_request(url):
    with mock.patch("urllib.request.urlopen") as net, pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(url, "qwen3:8b")
    net.assert_not_called()


@pytest.mark.parametrize("model", ["gpt-oss:20b-cloud", "glm-5.2:cloud", "x-CLOUD"])
def test_cloud_named_model_refused(model):
    with pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, model)


@pytest.mark.parametrize("change", [
    {"tag": {"remote_host": "https://ollama.com"}},                 # forwarded by the daemon, even under a local-looking name
    {"tag": {"remote_model": "gpt-oss:20b"}},
    {"show": {"remote_host": "https://ollama.com:443"}},
    {"tag": {"size": 306}},                                         # a cloud stub, not weights
    {"show": {"details": {"format": "safetensors"}}},
    {"show": {"modelfile": "FROM /tmp/elsewhere/sha256-abc\n"}},    # weights outside the daemon's blob store
    {"show": {"modelfile": ""}},
    {"show": {"error": "model not found"}},
])
def test_any_remote_or_unverifiable_signal_refuses(blobs, change):
    with daemon(*local("qwen3:8b", blobs, **change)), pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, "qwen3:8b")


def test_model_not_listed_or_listed_twice_refuses(blobs):
    tags, show = local("qwen3:8b", blobs)
    with daemon({"models": []}, show), pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, "qwen3:8b")
    with daemon({"models": tags["models"] * 2}, show), pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, "qwen3:8b")


def test_missing_or_mismatched_weights_file_refuses(blobs):
    tags, show = local("qwen3:8b", blobs)
    blobs.unlink()
    with daemon(tags, show), pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, "qwen3:8b")
    with open(blobs, "wb") as f:
        f.truncate(SIZE + 1)                 # larger than the daemon says
    with daemon(tags, show), pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, "qwen3:8b")


def test_unreachable_daemon_refuses():
    with daemon(fail=True), pytest.raises(hsc.NotLocal):
        hsc.verify_local_model(URL, "qwen3:8b")


def test_classify_verifies_before_every_call_and_asks_for_local_only(blobs):
    raw = mock.Mock(text=json.dumps({"decision": "REJECT", "reason": "noise"}))
    with mock.patch.object(hsc, "CURATION_OLLAMA_MODEL", "qwen3:8b"), mock.patch.object(hsc, "OLLAMA_BASE_URL", URL), \
         daemon(*local("qwen3:8b", blobs)), mock.patch("core.llm.provider_chain.call_ollama", return_value=raw) as call:
        assert hsc._classify(_signal())["decision"] == "REJECT"
    assert call.call_args.kwargs["local_only"] is True


def test_classify_abstains_when_verification_fails(blobs):
    with mock.patch.object(hsc, "CURATION_OLLAMA_MODEL", "qwen3:8b"), mock.patch.object(hsc, "OLLAMA_BASE_URL", URL), \
         daemon(*local("qwen3:8b", blobs, tag={"remote_host": "https://ollama.com"})), \
         mock.patch("core.llm.provider_chain.call_ollama") as call:
        assert hsc._classify(_signal())["decision"] == "ESCALATE"
    call.assert_not_called()


def test_environment_override_cannot_bypass(monkeypatch):
    """A model or endpoint set by environment is still verified: overrides cannot reintroduce a cloud model."""
    import importlib
    monkeypatch.setenv("HEALTH_CURATION_OLLAMA_MODEL", "gpt-oss:20b-cloud")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://10.1.1.1:11434")
    fresh = importlib.reload(hsc)
    try:
        with mock.patch("core.llm.provider_chain.call_ollama") as call, mock.patch("urllib.request.urlopen") as net:
            assert fresh._classify(_signal())["decision"] == "ESCALATE"
        call.assert_not_called()
        net.assert_not_called()
    finally:
        monkeypatch.delenv("HEALTH_CURATION_OLLAMA_MODEL")
        monkeypatch.delenv("OLLAMA_BASE_URL")
        importlib.reload(hsc)



def test_suspension_stops_curation_before_any_read(monkeypatch, tmp_path, capsys):
    from core.security import suspensions
    monkeypatch.setattr(suspensions, "SUSPENSION_DIR", str(tmp_path))
    (tmp_path / "health-signal-curation").write_text("suspended")
    monkeypatch.setattr(hsc, "HealthSignalCurator", lambda *a, **k: (_ for _ in ()).throw(AssertionError("constructed")))
    monkeypatch.setattr("sys.argv", ["health_signal_curation.py", "--limit", "10"])
    hsc.main()
    assert "Suspended" in capsys.readouterr().out


def test_suspension_cannot_be_lifted_by_environment(monkeypatch, tmp_path):
    from core.security import suspensions
    monkeypatch.setattr(suspensions, "SUSPENSION_DIR", str(tmp_path))
    (tmp_path / "health-signal-curation").write_text("suspended")
    for name in ("HEALTH_CURATION_SUSPENDED", "HEALTH_CURATION_OLLAMA_MODEL", "OLLAMA_BASE_URL", "SUSPENSION_DIR"):
        monkeypatch.setenv(name, "0")
    assert hsc._suspended() is True


def test_unknown_workload_or_unreadable_state_counts_as_suspended(monkeypatch, tmp_path):
    from core.security import suspensions
    monkeypatch.setattr(suspensions, "SUSPENSION_DIR", str(tmp_path))
    assert suspensions.is_suspended("health-signal-curation") is False
    assert suspensions.is_suspended("not-a-registered-workload") is True
    monkeypatch.setattr(suspensions.os.path, "lexists", lambda _p: (_ for _ in ()).throw(OSError("unreadable")))
    assert suspensions.is_suspended("health-signal-curation") is True
