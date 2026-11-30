"""[UPDATE] and [LIFTED] follow-up emails for alerts already emailed."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core" / "platform"))

import alert_email

import intelligence.emergency_alerts as ea

NOW = datetime(2026, 11, 2, 6, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _collect_every_source(monkeypatch):
    """These tests exercise the mechanics with sources that are blocked by default."""
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", "none")


def _row(**o):
    base = {"id": "a1", "source_key": "nsw_rfs", "headline": "Bushfire - Katoomba", "jurisdiction": "NSW", "alert_type": "bushfire",
            "severity": "watch_and_act", "location": "Katoomba", "description": "Prepare to leave", "canonical_url": "https://x",
            "issued_at": None, "is_active": True, "last_seen_at": NOW.isoformat(), "emergency_email_tier": "watch_and_act", "emergency_email_hash": None,
            "emergency_email_last_at": (NOW - timedelta(hours=1)).isoformat(), "emergency_email_lifted_at": None}
    base.update(o)
    if base["emergency_email_hash"] is None and base["emergency_email_tier"]:
        base["emergency_email_hash"] = alert_email.content_hash(base)
    return base


def _run(rows, silences=None, send_ok=True):
    with patch.object(ea, "supabase_get", return_value=rows), \
         patch.object(ea.alert_silences, "list_active_silences", return_value=silences or []), \
         patch.object(ea, "_supabase_request") as req, \
         patch.object(ea, "send_email", return_value=send_ok) as send:
        out = ea._send_follow_up_emails(NOW)
    return out, send, req


def test_no_change_no_email():
    out, send, req = _run([_row()])
    assert out == {"updates": 0, "lifted": 0} and not send.called and not req.called


def test_alert_emailed_before_the_migration_is_baselined_silently():
    _out, send, req = _run([_row(emergency_email_tier=None, emergency_email_hash=None)])
    assert not send.called and "emergency_email_tier" in req.call_args.kwargs["body"]


def test_escalation_to_emergency_warning_emails_an_update_even_though_already_emailed():
    out, send, req = _run([_row(severity="emergency_warning")])
    kw = send.call_args.kwargs
    assert out["updates"] == 1 and kw["subject"].startswith("[UPDATE] NSW - ")
    assert "Escalated from Watch and Act to Emergency Warning" in kw["html"]
    assert "emergency_email_tier" in req.call_args.kwargs["body"]


def test_wording_change_is_not_emailed():
    changed = _row(description="Leave now")
    changed["emergency_email_hash"] = alert_email.content_hash(_row())
    out, send, req = _run([changed])
    assert out["updates"] == 0 and not send.called and not req.called


def test_downgrade_is_recorded_silently_so_a_re_escalation_emails_again():
    out, send, req = _run([_row(emergency_email_tier="emergency_warning")])
    assert out["updates"] == 0 and not send.called
    assert req.call_args.kwargs["body"]["emergency_email_tier"] == "watch_and_act"


def test_ended_alert_gets_one_lifted_notice_that_is_not_an_all_clear():
    ew = {"severity": "emergency_warning", "emergency_email_tier": "emergency_warning", "is_active": False}
    out, send, req = _run([_row(**ew)])
    kw = send.call_args.kwargs
    assert out["lifted"] == 1 and kw["subject"].startswith("[LIFTED] NSW - ")
    assert "not an all-clear" in kw["html"]
    assert "emergency_email_lifted_at" in req.call_args.kwargs["body"]
    assert _run([_row(**ew, emergency_email_lifted_at=NOW.isoformat())])[0]["lifted"] == 0


def test_ended_watch_and_act_is_closed_silently_for_the_digest():
    out, send, req = _run([_row(is_active=False)])
    assert out["lifted"] == 0 and not send.called and "emergency_email_lifted_at" in req.call_args.kwargs["body"]


def test_old_ended_alert_from_before_the_migration_is_closed_silently():
    out, send, req = _run([_row(is_active=False, emergency_email_tier=None)])
    assert out["lifted"] == 0 and not send.called and "emergency_email_lifted_at" in req.call_args.kwargs["body"]


def test_a_silence_suppresses_a_watch_and_act_update_but_not_an_emergency_warning_update():
    sil = {"id": "s", "reason": "t", "match_jurisdiction": "NSW", "match_alert_type": None, "match_severity": None,
           "match_source_key": None, "starts_at": "2000-01-01T00:00:00+00:00", "ends_at": "2999-01-01T00:00:00+00:00"}
    assert _run([_row(emergency_email_tier="advice")], silences=[sil])[0]["updates"] == 0
    assert _run([_row(severity="emergency_warning")], silences=[sil])[0]["updates"] == 1


def test_failed_send_is_not_recorded_so_it_retries():
    out, _send, req = _run([_row(is_active=False, emergency_email_tier="emergency_warning")], send_ok=False)
    assert out["lifted"] == 0 and not req.called


def test_read_failure_never_raises():
    with patch.object(ea, "supabase_get", side_effect=RuntimeError("column does not exist")):
        assert ea._send_follow_up_emails(NOW) == {"updates": 0, "lifted": 0}


def _bom(**o):
    base = {"source_key": "bom_qld", "headline": "Moderate Flood Warning for the Barcoo River", "severity": "unknown",
            "alert_type": "flood", "emergency_email_tier": "unknown", "description": "IDQ20001 issued 9:00 am"}
    base.update(o)
    return _row(**base)


def test_bom_wording_or_headline_change_is_not_an_update_and_ending_is_silent():
    out, send, _req = _run([{**_bom(), "headline": "Major Flood Warning for the Barcoo River"}])
    assert out["updates"] == 0 and not send.called
    storm = _bom(is_active=False, headline="Severe Thunderstorm Warning for the Hunter", alert_type="thunderstorm")
    out, send, req = _run([storm])
    assert out["lifted"] == 0 and not send.called and "emergency_email_lifted_at" in req.call_args.kwargs["body"]


def test_duplicate_bom_product_row_gets_no_follow_ups():
    assert _run([_bom(emergency_email_tier="duplicate", is_active=False)])[0] == {"updates": 0, "lifted": 0}


def test_same_bom_product_in_another_state_feed_is_not_emailed_twice():
    row = {"id": "r2", "headline": "Severe Thunderstorm Warning for the Hunter", "jurisdiction": "ACT", "alert_type": "thunderstorm",
           "location": None, "description": "IDN21033 text", "raw_text": "", "issued_at": None, "latitude": None, "longitude": None}
    with patch.object(ea, "supabase_get", side_effect=[[row], [{"id": "r1"}]]), \
         patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea.bom_attention, "attention_level", return_value=ea.bom_attention.HIGH), \
         patch.object(ea, "_supabase_request") as req, \
         patch.object(ea, "send_email", return_value=True) as send:
        assert ea._send_bom_attention_emails("bom_act") == 0
    assert not send.called and req.call_args.kwargs["body"]["emergency_email_tier"] == "duplicate"


def test_a_returned_alert_is_forgotten_as_sent_so_it_is_emailed_again():
    row = _row(severity="emergency_warning", emergency_email_tier="emergency_warning", emergency_email_lifted_at=NOW.isoformat())
    with patch.object(ea, "supabase_get", return_value=[row]), \
         patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea, "_supabase_request") as req, patch.object(ea, "send_email", return_value=True) as send:
        ea._send_follow_up_emails(NOW)
    assert req.call_args.kwargs["body"] == {"emergency_email_sent_at": None, "emergency_email_tier": None, "emergency_email_lifted_at": None}
    send.assert_not_called()  # the first-email sender does it, with the full warning


def test_senders_pick_up_a_returned_warning_in_the_same_run_and_clear_the_lifted_stamp():
    """Listed again for only one run, it must still be emailed (the follow-up pass would be a run too late)."""
    asked = []
    row = _row(severity="emergency_warning", emergency_email_lifted_at=NOW.isoformat())
    with patch.object(ea, "supabase_get", side_effect=lambda q: asked.append(q) or [row]), \
         patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea, "_supabase_request") as req, patch.object(ea, "send_email", return_value=True):
        assert ea._send_emergency_warning_emails("nsw_rfs") == 1
    assert "emergency_email_lifted_at.not.is.null" in asked[0] and "is_active=eq.true" in asked[0]
    assert req.call_args_list[0].kwargs["body"]["emergency_email_lifted_at"] is None
