"""Stored-copy provenance for morning briefs (flag-independent, fail-closed). Synthetic data only.

The stored copy of a morning brief must never be written unfiltered: restricted-domain items are withheld by provenance (incident id,
report ids, long headline) whether or not BRIEF_LAYERED_V1 is on, and when that provenance cannot be read the brief is not stored.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

import pytest

import intelligence.captains_brief as cb
from intelligence.brief import layered_shadow as ls
from intelligence.brief import stored_withhold as sw

NOW = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)
INC = "inc-a1b2c3d4e5"
HEAD = "Synthetic clinic booking outage across the southern region"
TEXT = "\n".join(
    [
        "MORNING BRIEF synthetic 2026-12-05 06:00",
        "• Synthetic public regulator consultation announced. [inc-public001; 1 report(s); evidence: Synthetic Wire #1a2b3c]",
        "• Verbatim headline: "
        + HEAD
        + " ["
        + INC
        + "; 1 report(s); evidence: Synthetic Wire #7c1d2e]",
        "• Southern clinics report booking failures; coverage limited to one wire. ["
        + INC
        + "; 1 report(s); evidence: Synthetic Wire #7c1d2e]",
    ]
)


def _ev():
    health = {
        "incident_id": INC,
        "headline": HEAD,
        "event_type": "health",
        "last_seen": NOW,
        "reports": [{"report_id": "rpt-synth-0001"}],
    }
    public = {
        "incident_id": "inc-public001",
        "headline": "Synthetic public regulator consultation announced",
        "event_type": "regulation",
        "last_seen": NOW,
        "reports": [{"report_id": "rpt-synth-0002"}],
    }
    return SimpleNamespace(
        incidents=[health, public],
        n_events=2,
        generated_at=NOW,
        window_hours=72,
        method_version="t",
    )


def test_storage_tokens_name_the_restricted_incident_with_the_flag_off(monkeypatch):
    monkeypatch.delenv("BRIEF_LAYERED_V1", raising=False)
    with mock.patch.object(ls, "_evidence_72h", return_value=(_ev(), {}, None)):
        tokens = ls.storage_withhold_tokens(lambda *a, **k: [], now=NOW)
    assert INC in tokens and "rpt-synth-0001" in tokens
    assert "inc-public001" not in tokens


def test_cited_paraphrase_and_verbatim_headline_are_withheld_by_provenance():
    tokens = frozenset({INC, "rpt-synth-0001", HEAD.lower()})
    stored = sw.stored_text(TEXT, tokens)
    assert HEAD not in stored
    assert "Southern clinics" not in stored
    assert "inc-public001" in stored and "Synthetic public regulator" in stored


def test_classifier_read_failure_is_raised_in_strict_mode():
    def boom(*a, **k):
        raise RuntimeError("synthetic outage")

    with pytest.raises(RuntimeError):
        ls.load_classifier_fields(boom, ["e1"], strict=True)
    assert ls.load_classifier_fields(boom, ["e1"]) == {}


def test_unreadable_provenance_gives_no_tokens_and_the_brief_is_not_stored(monkeypatch):
    monkeypatch.setattr(
        ls,
        "storage_withhold_tokens",
        mock.Mock(side_effect=RuntimeError("synthetic outage")),
    )
    assert cb._storage_withheld_for("morning") is None
    sent = []
    with (
        mock.patch.object(cb, "_SUPABASE_URL", "https://example.test"),
        mock.patch.object(cb, "_SUPABASE_KEY", "k"),
        mock.patch(
            "urllib.request.urlopen", side_effect=lambda *a, **k: sent.append(a)
        ),
    ):
        assert cb._persist_brief("morning", TEXT, withheld_tokens=None) is None
    assert sent == []


def test_provenance_is_not_needed_for_other_brief_types(monkeypatch):
    monkeypatch.setattr(
        ls,
        "storage_withhold_tokens",
        mock.Mock(side_effect=AssertionError("not called")),
    )
    assert cb._storage_withheld_for("eod") == frozenset()
