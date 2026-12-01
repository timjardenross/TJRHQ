"""The compact digest: urgent first, changes since the last one, and official warnings that never depend on the model."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

import intelligence.emergency_alert_summary as eas

SINCE = "2026-11-30T22:00:00+00:00"
NOW = datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc)


def _a(i, severity="advice", source="qld_fire", headline=None, **kw):
    row = {"id": i, "source_key": source, "jurisdiction": "QLD" if source != "bom_vic" else "VIC", "severity": severity,
           "headline": headline or f"Warning {i}", "location": f"Place {i}", "issued_at": "2026-12-01T08:00:00+10:00",
           "description": "", "first_seen_at": "2026-11-01T00:00:00+00:00", "canonical_url": "https://x.example/" + i,
           "alert_type": "bushfire", "status": "active", "last_seen_at": NOW.isoformat(), "expiry": None}
    row.update(kw)
    return row


@pytest.fixture(autouse=True)
def _snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(eas, "_SNAPSHOT", tmp_path / "digest_snapshot.json")


def test_changes_list_new_escalated_downgraded_and_ended_but_not_merely_unseen():
    eas._save_snapshot([_a("up"), _a("down", "watch_and_act"), _a("gone"), _a("unseen"), _a("same")])
    current = [_a("up", "emergency_warning"), _a("down"), _a("same"), _a("fresh")]
    store = [{"id": "gone", "is_active": False}, {"id": "unseen", "is_active": True}]
    with patch.object(eas, "supabase_get", return_value=store):
        html = eas._changes_section(SINCE, NOW, current)
    for title in ("Escalated (1)", "New (1)", "Downgraded (1)", "No longer listed by the source (1)"):
        assert title in html
    assert "Warning gone" in html and "Warning unseen" not in html and "not currently verified" in html
    assert "Warning same" not in html and "not an all-clear" in html


def test_first_digest_without_a_snapshot_uses_first_seen_and_says_levels_are_not_compared():
    with patch.object(eas, "supabase_get", return_value=[]):
        html = eas._changes_section(SINCE, NOW, [_a("n", first_seen_at="2026-12-01T01:00:00+00:00"), _a("o")])
    assert "New (1)" in html and "Warning n" in html and "Warning o" not in html and "from the next digest" in html


def test_changes_that_cannot_be_worked_out_are_not_read_as_no_change():
    eas._save_snapshot([_a("gone")])
    with patch.object(eas, "supabase_get", side_effect=OSError("down")):
        assert "Do not read this as no change" in eas._changes_section(SINCE, NOW, [])


def test_counts_and_bom_grouping():
    alerts = [_a("1", "watch_and_act"), _a("2", "unknown", "wa_dfes"), _a("3", "unknown", "bom_vic", "Flood <Warning>")]
    counts = eas._counts_section(alerts)
    assert "National" in counts and "<strong>3</strong>" in counts
    bom = eas._bom_section(alerts)
    assert "<strong>VIC</strong>" in bom and "Flood &lt;Warning&gt;" in bom and "Place 3" in bom and "issued" in bom


def _send(ai):
    sent = {}

    class At(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    alerts = [_a("1", "emergency_warning", headline="Emergency Warning - Official Words"), _a("2")]

    def get(path):
        return alerts if path.startswith("alerts?is_active=eq.true") else []

    side = {"side_effect": ai} if isinstance(ai, Exception) else {"return_value": ai}
    with patch("datetime.datetime", At), patch.object(eas, "supabase_get", side_effect=get), \
         patch.object(eas, "current_alerts", lambda rows: (rows, 0)), \
         patch.object(eas, "_get_state", return_value={"last_sent_at": SINCE}), patch.object(eas, "_set_state"), \
         patch.object(eas, "record_heartbeat"), patch.object(eas.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(eas, "_generate_summary", **side), \
         patch.object(eas, "send_email", side_effect=lambda **k: sent.update(k) or True):
        out = eas.run()
    return out, sent["html"]


@pytest.mark.parametrize("ai", [("Everything at Atlantis was destroyed.", "gemini"), RuntimeError("model"), None])
def test_official_warnings_go_out_first_whatever_the_model_does(ai):
    out, html = _send(ai)
    assert out["emailed"] and out["provider"] == "deterministic"
    assert "Emergency Warning - Official Words" in html and "Place 1" in html and "https://x.example/1" in html
    assert "Atlantis" not in html and "Count-only overview" in html
    order = [html.index(t) for t in ("Urgent warnings", "<h3>Overview", "<h3>Counts", "<h3>Changes", "<h3>Feed health")]
    assert order == sorted(order)


def test_a_text_over_180_words_is_not_used():
    text = "A bushfire advice warning is current. " * 40
    assert eas._govern_summary(text, "gemini", [_a("1")])[1] == "deterministic"


def test_no_model_call_and_a_count_only_overview_unless_the_ai_overview_is_enabled(monkeypatch):
    monkeypatch.delenv("EMERGENCY_DIGEST_AI_OVERVIEW", raising=False)
    sent = {}
    with patch.object(eas, "supabase_get", return_value=[_a("1", "watch_and_act")]), \
         patch.object(eas, "current_alerts", side_effect=lambda rows: (rows, [])), \
         patch.object(eas, "_exclude_silenced", side_effect=lambda rows: rows), \
         patch.object(eas, "_get_state", return_value={}), patch.object(eas, "_set_state"), \
         patch.object(eas, "record_heartbeat"), patch.object(eas, "_DIGEST_HOUR_UTC", 0), \
         patch.object(eas, "_generate_summary") as model, \
         patch.object(eas, "send_email", side_effect=lambda **kw: sent.update(kw) or True):
        assert eas.run()["provider"] == "deterministic"
    model.assert_not_called()
    assert "Count-only overview (no AI)" in sent["html"] and "AI-written" not in sent["html"]
