"""BRIEF_ORI_DETERMINISTIC_V1: the ORI brief with no model call is the brief readers already receive (all calls fail since 1 Dec)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from intelligence.brief import brief_generator as bg
from intelligence.brief.external_domains import DomainFetchResult
from tests.test_intelligence_brief_generator import _make_ranked_event


def _store():
    s = MagicMock()
    s.filter_unpersisted_events.side_effect = lambda events: events
    s.save_event.return_value = "uuid-1"
    s.save_brief.return_value = "brief-uuid-1"
    s.load_latest_brief.return_value = None
    return s


def _generate(llm_reply):
    top = [_make_ranked_event(f"Event {i}", i) for i in range(1, 4)]
    with patch.object(bg, "collect_all", return_value=([], [])), patch.object(bg, "store", _store()), \
         patch.object(bg, "classify", side_effect=lambda x: x), patch.object(bg, "rank", return_value=top), \
         patch.object(bg, "top_events", return_value=top), patch.object(bg.morning_cycle, "get_status", return_value=None), \
         patch.object(bg.external_domains, "fetch_health_signals", return_value=DomainFetchResult(domain="health", available=True, signals=[])), \
         patch.object(bg.external_domains, "fetch_emergency_alerts", return_value=DomainFetchResult(domain="emergency", available=True, signals=[])), \
         patch.object(bg, "LLMProvider") as cls:
        llm = MagicMock()
        llm.generate.side_effect = llm_reply
        cls.return_value = llm
        brief = bg.BriefGenerator().generate()
    return brief, llm


def _timeout(*_a, **_k):
    return None, None                 # LLMProvider.generate's result when every provider times out (it catches and logs)


def _shape(b):
    return {"risk": b.overall_risk, "events": [(e.event_id, e.so_what) for e in b.top_events],
            "narrative": (b.executive_snapshot, b.emerging_themes, b.forward_watch, b.cps230_implications, b.bottom_line),
            "available": b.narrative_available}


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setenv(bg.ORI_DETERMINISTIC_FLAG, "1")


def test_no_model_call_at_all_when_on(flag_on):
    brief, llm = _generate(lambda *a, **k: ('{"executive_snapshot": "x", "bottom_line": "y"}', "gemini"))
    assert llm.generate.call_count == 0
    assert llm.check_brief_quality.call_count == 0 and llm.check_risk_rating.call_count == 0
    assert brief.narrative_available is False
    assert all(e.so_what for e in brief.top_events)               # the deterministic template fills every "so what"


def test_same_brief_as_production_today(monkeypatch):
    """Production since 1 Dec: every model call times out, so the template and empty narrative are what readers get."""
    monkeypatch.delenv(bg.ORI_DETERMINISTIC_FLAG, raising=False)
    today, llm_off = _generate(_timeout)
    assert llm_off.generate.call_count >= 2                       # so-what and narrative were attempted and failed
    monkeypatch.setenv(bg.ORI_DETERMINISTIC_FLAG, "1")
    flagged, llm_on = _generate(_timeout)
    assert llm_on.generate.call_count == 0
    today_shape, flagged_shape = _shape(today), _shape(flagged)
    assert flagged_shape == today_shape


def test_default_off():
    assert bg.ori_deterministic({}) is False and bg.ori_deterministic({bg.ORI_DETERMINISTIC_FLAG: "true"}) is True
