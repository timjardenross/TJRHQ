"""Shadow pass-criteria checks in the replay tool (synthetic rows only)."""

from datetime import datetime, timedelta, timezone

from tools.emergency_alerts import situation_replay as sr

T0 = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)


def _row(i, sent=None, lifted=None, tier="emergency_warning"):
    return {"id": i, "source_key": "vic_emergency", "event_key": f"e{i}", "emergency_email_tier": tier,
            "emergency_email_sent_at": sent.isoformat() if sent else None,
            "emergency_email_lifted_at": lifted.isoformat() if lifted else None}


def test_shadow_checks_match_and_report_misses():
    rows = [_row(1, sent=T0, lifted=T0 + timedelta(hours=3)), _row(2, sent=T0), _row(3, sent=T0, tier="watch_and_act")]
    log = [(T0, "I1", "vic_emergency:e1"), (T0 + timedelta(hours=3, minutes=30), "I4", "vic_emergency:e1"),
           (T0 + timedelta(hours=2), "I1", "vic_emergency:e2")]  # e2's I1 is two hours late: a miss
    c = sr.shadow_checks(rows, log, T0 - timedelta(hours=1), T0 + timedelta(days=1))
    assert (c["ew_emails_sent"], c["ew_with_i1"], c["ew_missed_alert_ids"]) == (2, 1, ["2"])
    assert (c["lifted_emails_sent"], c["lifted_with_i4"]) == (1, 1)
    assert c["i1_minus_sent_minutes_max"] == 0
