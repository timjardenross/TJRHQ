"""8 Dec 2026 AI estate scope reduction: commander synthesis and decision-mode LLM classification are suspended by
Principal direction. While core/security/suspensions.py reports "commander-synthesis" suspended, every entry point
uses the deterministic path and no network call is made, whatever COMMANDER_SYNTHESIS_PROVIDER says (this closes the
manual-invocation pathway under the plain Infisical environment, which sets the provider to "ollama")."""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

import pytest

_SUPABASE_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "supabase"
if str(_SUPABASE_TOOLS) not in sys.path:
    sys.path.append(str(_SUPABASE_TOOLS))

import commander_synthesis as cs
import decision_mode_classifier as dmc

from core.security import suspensions


@pytest.fixture
def suspended(monkeypatch, tmp_path):
    monkeypatch.setattr(suspensions, "SUSPENSION_DIR", str(tmp_path))
    (tmp_path / "commander-synthesis").write_text("suspended")
    monkeypatch.setenv("COMMANDER_SYNTHESIS_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")

    def no_network(*_a, **_k):
        raise AssertionError("network call attempted while suspended")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    return tmp_path


def test_synthesize_commander_uses_deterministic_template_while_suspended(suspended, monkeypatch):
    monkeypatch.setattr(cs, "deterministic_synthesis", lambda *a, **k: "TEMPLATE")
    text, meta = cs.synthesize_commander("Q?", {}, [], None)
    assert text == "TEMPLATE"
    assert meta == {"provider": "deterministic", "model": "template"}


@pytest.mark.parametrize("fn", ["ollama_synthesis", "litellm_synthesis"])
def test_direct_provider_calls_are_refused_while_suspended(suspended, fn):
    with pytest.raises(RuntimeError, match="suspended"):
        getattr(cs, fn)("Q?", {}, [], None, "any-model")


def test_classifier_uses_rules_while_suspended(suspended, monkeypatch):
    monkeypatch.setattr(dmc, "_llm_classify", lambda _q: (_ for _ in ()).throw(AssertionError("LLM classifier called")))
    result = dmc.classify_decision_mode("Should we renew the vendor contract this quarter?")
    assert result is not None


def test_unreadable_state_counts_as_suspended(suspended, monkeypatch):
    monkeypatch.setattr(suspensions.os.path, "lexists", lambda _p: (_ for _ in ()).throw(OSError("unreadable")))
    assert cs._commander_synthesis_suspended() is True
    assert dmc._suspended() is True


def test_not_suspended_keeps_existing_provider_behaviour(monkeypatch, tmp_path):
    monkeypatch.setattr(suspensions, "SUSPENSION_DIR", str(tmp_path))
    monkeypatch.setenv("COMMANDER_SYNTHESIS_PROVIDER", "ollama")
    called = []
    monkeypatch.setattr(dmc, "_llm_classify", lambda q: called.append(q) or dmc._rules_classify(q))
    dmc.classify_decision_mode("Should we renew?")
    assert called == ["Should we renew?"]
