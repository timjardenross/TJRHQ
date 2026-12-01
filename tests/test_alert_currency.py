"""Stored alerts must not be presented as current when their source is not collected, when the collector has not
seen them recently, or when they are past their own expiry. Offline: every read and send is replaced."""

from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import intelligence.alert_source_controls as controls
import intelligence.brief_coverage as bc
import intelligence.emergency_alert_summary as summary
import intelligence.emergency_alerts as ea
from intelligence.brief import domains_view, external_domains
from intelligence.persistence import intelligence_store as store

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _default_controls(monkeypatch):
    # nothing is blocked by default since 2026-11-30; the blocked-source behaviour is exercised with these two
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", "sa_cfs,wa_dfes")


def _row(source_key="nsw_rfs", headline="h", age=timedelta(minutes=5), expiry=None, **extra):
    return {"id": headline, "source_key": source_key, "jurisdiction": "NSW", "alert_type": "bushfire", "severity": "emergency_warning",
            "status": "active", "headline": headline, "location": None, "description": "", "issued_at": None, "canonical_url": None,
            "last_seen_at": (NOW - age).isoformat(), "expiry": expiry, **extra}


def _mixed():
    return [_row(headline="Fresh fire"), _row(headline="Stale fire", age=timedelta(minutes=46)),
            _row(headline="Expired fire", expiry=(NOW - timedelta(minutes=1)).isoformat()),
            _row(headline="Unseen fire", last_seen_at=None), _row("sa_cfs", "Blocked fire")]


# ---- the rule -------------------------------------------------------------------------------------------------------


def test_stale_limit_is_three_collection_intervals():
    assert controls.STALE_AFTER == timedelta(minutes=45)


@pytest.mark.parametrize("row,expected", [
    (_row(), "current"),
    (_row(age=timedelta(minutes=44)), "current"),
    (_row(age=timedelta(minutes=46)), "unverified"),
    (_row(last_seen_at=None), "unverified"),
    (_row(last_seen_at="not a time"), "unverified"),
    (_row(expiry="not a time"), "unverified"),
    (_row(expiry=(NOW + timedelta(hours=1)).isoformat()), "current"),
    (_row(expiry=(NOW - timedelta(seconds=1)).isoformat()), "expired"),
    (_row("sa_cfs"), "blocked"),
    (_row("wa_dfes", age=timedelta(days=3)), "blocked"),
])
def test_alert_currency(row, expected):
    assert controls.alert_currency(row, NOW) == expected


# ---- a misspelled key fails closed ----------------------------------------------------------------------------------


def test_known_sources_are_exactly_the_collectors():
    assert controls.KNOWN_SOURCES == frozenset(ea._ADAPTERS)
    assert controls.DEFAULT_BLOCKED_SOURCES <= controls.KNOWN_SOURCES


@pytest.mark.parametrize("value", ["bom_nws", "none,bom_nsw", "non", ",", "wa-dfes, sa_cfs"])
def test_a_misspelled_key_keeps_the_default_list_blocked_and_logs_an_error(value, monkeypatch, caplog):
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", value)
    assert controls.DEFAULT_BLOCKED_SOURCES <= controls.blocked_sources()
    assert any(r.levelname == "ERROR" for r in caplog.records)


def test_a_misspelled_key_does_not_unblock_a_correctly_named_one(monkeypatch):
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", "nsw_rfs,qld_fir")
    assert controls.blocked_sources() == controls.DEFAULT_BLOCKED_SOURCES | {"nsw_rfs"}


def test_portal_and_backend_agree():
    ts = (REPO / "lcars-portal" / "src" / "lib" / "alertSourceControls.ts").read_text(encoding="utf-8")

    def keys(name):
        block = re.search(name + r"[^=]*=\s*\[(.*?)\]", ts, re.DOTALL).group(1)
        return frozenset(re.findall(r"'([a-z_]+)'", block))

    assert keys("DEFAULT_BLOCKED_SOURCES") == controls.DEFAULT_BLOCKED_SOURCES
    assert keys("KNOWN_ALERT_SOURCES") == controls.KNOWN_SOURCES
    minutes = int(re.search(r"ALERT_STALE_AFTER_MINUTES\s*=\s*(\d+)", ts).group(1))
    assert timedelta(minutes=minutes) == controls.STALE_AFTER


# ---- brief reads ----------------------------------------------------------------------------------------------------


def test_brief_read_returns_only_current_alerts_and_counts_the_rest(monkeypatch):
    monkeypatch.setattr(store, "_get_strict", lambda path: _mixed())
    rows = store.load_active_emergency_alerts(limit=10)
    assert [r["headline"] for r in rows] == ["Fresh fire"]
    assert rows.unverified == 3


def test_brief_read_applies_the_limit_after_filtering(monkeypatch):
    monkeypatch.setattr(store, "_get_strict", lambda path: [_row(headline="old", age=timedelta(days=1)), _row(headline="a"), _row(headline="b")])
    rows = store.load_active_emergency_alerts(limit=1)
    assert [r["headline"] for r in rows] == ["a"] and rows.unverified == 1


def _loader(rows, unverified=0):
    out = store.AlertRows(rows)
    out.unverified = unverified
    return lambda limit: out


def test_warnings_line_names_what_is_missing_when_alerts_are_active():
    line = bc.warnings_line(_loader([_row()]))
    assert "Official warnings are active in NSW" in line
    assert "Not collected" in line and "BOM" not in line
    assert "SA CFS" in line and "WA DFES" in line and "official warning services" in line


def test_warnings_line_states_the_unverified_count_and_never_says_none_active(monkeypatch):
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", "none")
    line = bc.warnings_line(_loader([], unverified=3))
    assert "none active" not in line and "3 stored alerts" in line and "not an all-clear" in line
    assert "3 stored alerts" in bc.warnings_line(_loader([_row()], unverified=3))


def test_brief_domain_carries_the_notice(monkeypatch):
    monkeypatch.setattr(store, "_get_strict", lambda path: _mixed())
    result = external_domains.fetch_emergency_alerts()
    assert [s.title for s in result.signals] == ["Fresh fire"]
    assert "Not collected" in result.notice and "3 stored alerts" in result.notice


# ---- stored brief snapshot ------------------------------------------------------------------------------------------


def _brief(age):
    return {"brief_id": "b", "generated_at": (NOW - age).isoformat(), "domain_picture": {
        "emergency": {"label": "Emergency Alerts", "count": 1, "worst_risk": "RED", "events": [{"title": "Old fire", "risk_rating": "RED"}]}}}


def _emergency_domain(age):
    doc = domains_view.assemble_domains_document([], _brief(age))
    return doc, next(d for d in doc.domains if d.key == "emergency")


def test_an_old_brief_snapshot_does_not_present_its_alerts_as_current():
    doc, domain = _emergency_domain(timedelta(hours=2))
    assert "Old fire" not in str(domain) and domain.posture == "UNKNOWN" and domain.availability == "degraded"
    assert domain.evidence_count == 0
    assert any("1 emergency alert" in w and "official warning services" in w for w in doc.warnings)


def test_a_new_brief_snapshot_is_shown():
    _doc, domain = _emergency_domain(timedelta(minutes=5))
    assert domain.what_matters == ["Old fire"]


# ---- digest ---------------------------------------------------------------------------------------------------------


def test_digest_presents_only_current_alerts_and_states_how_many_were_left_out(monkeypatch):
    monkeypatch.setenv("EMERGENCY_DIGEST_AI_OVERVIEW", "1")
    sent, seen = {}, []
    with patch.object(summary, "supabase_get", side_effect=lambda path, **k: [] if "integrity" in path else _mixed()), \
         patch.object(summary.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(summary, "_get_state", return_value={"last_fingerprint": None, "last_sent_at": None}), \
         patch.object(summary, "_set_state"), patch.object(summary, "record_heartbeat"), patch.object(summary, "_DIGEST_HOUR_UTC", 0), \
         patch.object(summary, "_generate_summary", side_effect=lambda a: seen.extend(a) or ("text", "gemini")), \
         patch.object(summary, "_govern_summary", side_effect=lambda t, p, a: (t, p, False)), \
         patch.object(summary, "send_email", side_effect=lambda **kw: sent.update(kw) or True):
        result = summary.run()
    assert result["count"] == 1 and [a["headline"] for a in seen] == ["Fresh fire"]
    body = sent["html"]
    for hidden in ("Stale fire", "Expired fire", "Unseen fire", "Blocked fire"):
        assert hidden not in body
    assert "3 stored alerts" in body and "not an all-clear" in body


# ---- per-alert emails -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("send", [
    lambda: ea._send_emergency_warning_emails("nsw_rfs"),
    lambda: ea._send_watch_and_act_emails("nsw_rfs"),
    lambda: ea._send_advice_emails("nsw_rfs", [("NSW", "bushfire")]),
    lambda: ea._send_bom_attention_emails("bom_nsw"),
])
def test_warning_email_reads_ask_only_for_current_alerts(send):
    paths = []
    with patch.object(ea, "supabase_get", side_effect=lambda path: paths.append(path) or []):
        send()
    cutoff = re.search(r"&last_seen_at=gte\.([0-9TZ:-]+)", paths[0]).group(1)
    age = datetime.now(timezone.utc) - datetime.fromisoformat(cutoff.replace("Z", "+00:00"))
    assert timedelta(minutes=45) <= age < timedelta(minutes=46)
    assert re.search(r"&or=\(expiry\.is\.null,expiry\.gt\.[0-9TZ:-]+\)", paths[0])


@pytest.mark.parametrize("extra", [{"last_seen_at": (NOW - timedelta(hours=1)).isoformat()},
                                   {"expiry": (NOW - timedelta(minutes=1)).isoformat()}])
def test_no_update_email_about_an_alert_that_is_not_current(extra):
    row = _row(**{"is_active": True, "emergency_email_tier": "watch_and_act", "emergency_email_hash": None,
                  "emergency_email_last_at": None, "emergency_email_lifted_at": None, "first_seen_at": NOW.isoformat(), **extra})
    with patch.object(ea, "supabase_get", return_value=[row]), patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea, "_deliver") as deliver, patch.object(ea, "_supabase_request") as request:
        assert ea._send_follow_up_emails() == {"updates": 0, "lifted": 0}
    deliver.assert_not_called()
    request.assert_not_called()


NOW_SKEW = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("row, expected", [
    ({"source_key": "nsw_rfs", "last_seen_at": (NOW_SKEW + timedelta(days=2)).isoformat()}, "unverified"),
    ({"source_key": "nsw_rfs", "last_seen_at": (NOW_SKEW + timedelta(minutes=4)).isoformat()}, "current"),
    ({"last_seen_at": NOW_SKEW.isoformat()}, "unverified"),
    ({"source_key": "made_up", "last_seen_at": NOW_SKEW.isoformat()}, "unverified"),
    ({"source_key": "nsw_rfs", "last_seen_at": "2026-11-29T11:00:00+11:00"}, "current"),
])
def test_unidentified_or_future_observations_are_not_current(row, expected):
    assert controls.alert_currency(row, NOW_SKEW, frozenset()) == expected


def test_query_filter_bounds_time_and_source():
    query = controls.current_filter(NOW_SKEW)
    assert "last_seen_at=lte.2026-11-29T00:05:00Z" in query and "source_key=in.(act_esa," in query
