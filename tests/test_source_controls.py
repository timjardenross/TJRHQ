"""Source controls: publishers that prohibit or refuse automated collection.

  * blocked emergency sources are not fetched, expire nothing and are never emailed about;
  * the platform sends its own honest user agent, never a browser string;
  * HTTP 401 / 403 / 429 is a refusal: no third-party service refetches the page.

Offline: every network and database call is replaced.
"""

from __future__ import annotations

import importlib.util
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import intelligence.brief_coverage as bc
import intelligence.emergency_alert_summary as summary
import intelligence.emergency_alerts as ea
from intelligence.ingestion import brightdata_fetch, firecrawl_client, rss_adapter
from intelligence.ingestion import downdetector_adapter as dd
from intelligence.ingestion import scrape_adapter as sa
from intelligence.ingestion.emergency_alert_adapters import bom_warnings
from intelligence.ingestion.emergency_alert_adapters.base import CanonicalAlert
from intelligence.models import SourceRecord
from intelligence.persistence import intelligence_store as store

BLOCKED = ("bom_act", "bom_nsw", "bom_nt", "bom_qld", "bom_sa", "bom_tas", "bom_vic", "bom_wa", "sa_cfs", "wa_dfes")
PERMITTED = ("act_esa", "nsw_rfs", "nt_securent", "qld_fire", "tas_fire", "vic_emergency")


@pytest.fixture(autouse=True)
def _controls(monkeypatch):
    # The mechanism is exercised with a wide block list; the default list is checked in test_env_override and test_alert_currency.
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", ",".join(BLOCKED))


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def _open(req, *a, **k):
        calls.append(req)
        raise AssertionError("network access attempted")

    monkeypatch.setattr(urllib.request, "urlopen", _open)
    return calls


# ---- 1. blocked emergency sources -----------------------------------------------------------------------------------


def _mock_adapters():
    out = {}
    for key, (_adapter, domain) in ea._ADAPTERS.items():
        fetch = MagicMock(return_value=[CanonicalAlert(source_key=key, jurisdiction="NSW", headline="h", event_key="e", severity="emergency_warning")])
        out[key] = (SimpleNamespace(fetch=fetch), domain)
    return out


def _quiet_run_all(adapters):
    with patch.object(ea, "_ADAPTERS", adapters), \
         patch.object(ea, "_upsert_batch") as upsert, \
         patch.object(ea, "supabase_get", return_value=[]) as get, \
         patch.object(ea, "_supabase_request") as request, \
         patch.object(ea, "_send_emergency_warning_emails", return_value=0) as emails, \
         patch.object(ea, "_send_follow_up_emails", return_value={}), \
         patch.object(ea, "_send_feed_emails", return_value={}), \
         patch.object(ea, "record_heartbeats") as beats:
        results = ea.run_all()
    return SimpleNamespace(results=results, upsert=upsert, get=get, request=request, emails=emails,
                           beats={b["domain_key"]: b for b in beats.call_args.args[0]})


@pytest.mark.parametrize("key", BLOCKED)
def test_blocked_source_is_not_fetched_and_records_an_honest_skip(key, no_network):
    adapters = _mock_adapters()
    with patch.object(ea, "_ADAPTERS", adapters), patch.object(ea, "_record_heartbeat") as beat, \
         patch.object(ea, "_upsert_batch") as upsert, patch.object(ea, "_expire_stale") as expire, \
         patch.object(ea, "supabase_get") as get, patch.object(ea, "_deliver") as deliver:
        result = ea.run_source(key)

    adapters[key][0].fetch.assert_not_called()
    for mock in (upsert, expire, get, deliver):
        mock.assert_not_called()
    assert beat.call_args.args[0] == adapters[key][1]
    assert beat.call_args.kwargs["status"] == "skipped"
    detail = beat.call_args.kwargs["detail"].lower()
    assert "not collected" in detail and "official warning services" in detail
    assert not result.get("pending_expiry") and not result.get("error")


@pytest.mark.parametrize("key", ["bom_nsw", "wa_dfes", "sa_cfs"])
def test_real_blocked_adapters_make_no_network_call(key, no_network):
    with patch.object(ea, "_record_heartbeat"):
        ea.run_source(key)
    assert no_network == []


def test_run_all_fetches_only_permitted_sources_and_never_expires_blocked_ones():
    adapters = _mock_adapters()
    run = _quiet_run_all(adapters)

    assert sorted(k for k, (a, _d) in adapters.items() if a.fetch.called) == sorted(PERMITTED)
    assert run.upsert.call_count == len(PERMITTED)
    assert sorted(c.args[0] for c in run.emails.call_args_list) == sorted(PERMITTED)
    queries = " ".join(c.args[0] for c in run.get.call_args_list)
    assert queries and not any(k in queries for k in BLOCKED)
    for key in BLOCKED:
        assert run.beats[adapters[key][1]]["status"] == "skipped"
    for key in PERMITTED:
        assert run.beats[adapters[key][1]]["status"] == "ok"


@pytest.mark.parametrize("value,fetched,not_fetched", [
    ("none", ("bom_nsw", "wa_dfes", "sa_cfs", "nsw_rfs"), ()),
    (" NONE ", ("bom_nsw",), ()),
    ("", ("nsw_rfs", "wa_dfes", "bom_nsw", "sa_cfs"), ()),
    ("nsw_rfs, qld_fire", ("bom_nsw", "wa_dfes"), ("nsw_rfs", "qld_fire")),
])
def test_env_override(value, fetched, not_fetched, monkeypatch):
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", value)
    adapters = _mock_adapters()
    _quiet_run_all(adapters)
    assert all(adapters[k][0].fetch.called for k in fetched)
    assert not any(adapters[k][0].fetch.called for k in not_fetched)


def _emailed_row(source_key, **extra):
    now = datetime.now(timezone.utc).isoformat()
    row = {"id": source_key, "source_key": source_key, "headline": "Severe Thunderstorm Warning", "jurisdiction": "NSW", "alert_type": "storm",
           "severity": "emergency_warning", "location": None, "description": "d", "canonical_url": None, "issued_at": None, "is_active": True,
           "first_seen_at": now, "last_seen_at": now, "emergency_email_tier": "watch_and_act", "emergency_email_hash": None,
           "emergency_email_last_at": None, "emergency_email_lifted_at": None}
    return {**row, **extra}


def test_follow_ups_say_nothing_about_blocked_sources():
    rows = [_emailed_row("wa_dfes", is_active=False), _emailed_row("sa_cfs"), _emailed_row("bom_qld", is_active=False)]
    with patch.object(ea, "supabase_get", return_value=rows), patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea, "_deliver") as deliver, patch.object(ea, "_supabase_request") as request:
        counts = ea._send_follow_up_emails()
    deliver.assert_not_called()
    request.assert_not_called()  # nothing is stamped "lifted" either
    assert counts == {"updates": 0, "lifted": 0}


def test_follow_ups_still_work_for_permitted_sources():
    with patch.object(ea, "supabase_get", return_value=[{**_emailed_row("nsw_rfs", is_active=False), "severity": "emergency_warning", "emergency_email_tier": "emergency_warning"}]), \
         patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea, "_deliver", return_value=True) as deliver, patch.object(ea, "_supabase_request"):
        assert ea._send_follow_up_emails()["lifted"] == 1
    deliver.assert_called_once()


def test_a_blocked_source_that_was_down_is_not_announced_as_recovered():
    state = [{"source_key": "bom_nsw", "problem": "failed", "consecutive": 5, "since": "2026-11-01T00:00:00+00:00", "emailed_at": "2026-11-01T01:00:00+00:00"}]
    with patch.object(ea, "_record_heartbeat"):
        result = ea.run_source("bom_nsw")
    with patch.object(ea, "supabase_get", return_value=state), patch.object(ea, "_deliver") as deliver, patch.object(ea, "_supabase_request") as request:
        counts = ea._send_feed_emails({"bom_nsw": result}, {})
    deliver.assert_not_called()
    assert counts == {"down": 0, "reminders": 0, "recovered": 0}
    assert request.call_args.kwargs["body"][0]["problem"] is None  # old "down" state cleared quietly


def _alert_row(source_key, headline, severity="advice"):
    return {"id": source_key, "jurisdiction": "NSW", "alert_type": "bushfire", "severity": severity, "status": "active",
            "headline": headline, "location": None, "description": "", "issued_at": None, "source_key": source_key,
            "last_seen_at": datetime.now(timezone.utc).isoformat()}


def test_digest_omits_blocked_sources_and_says_they_are_not_collected(monkeypatch):
    monkeypatch.setenv("EMERGENCY_DIGEST_AI_OVERVIEW", "1")
    alerts = [_alert_row("nsw_rfs", "Kept fire"), _alert_row("wa_dfes", "Frozen WA fire", "emergency_warning")]
    now = datetime.now(timezone.utc).isoformat()
    integrity = [{"source_key": "nsw_rfs", "checked_at": now, "status": "ok", "items_seen": 1, "accepted": 1},
                 {"source_key": "bom_nsw", "checked_at": "2026-01-01T00:00:00+00:00", "status": "failed", "items_seen": 9, "accepted": 0}]
    sent = {}
    seen_by_model = []
    with patch.object(summary, "supabase_get", side_effect=lambda path, **k: integrity if "integrity" in path else alerts), \
         patch.object(summary.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(summary, "_get_state", return_value={"last_fingerprint": None, "last_sent_at": None}), \
         patch.object(summary, "_set_state"), patch.object(summary, "record_heartbeat"), patch.object(summary, "_DIGEST_HOUR_UTC", 0), \
         patch.object(summary, "_generate_summary", side_effect=lambda a: seen_by_model.extend(a) or ("Nothing above Advice.", "gemini")), \
         patch.object(summary, "_govern_summary", side_effect=lambda t, p, a: (t, p, False)), \
         patch.object(summary, "send_email", side_effect=lambda **kw: sent.update(kw) or True):
        result = summary.run()

    assert result["count"] == 1 and [a["source_key"] for a in seen_by_model] == ["nsw_rfs"]
    body = sent["html"]
    assert "Frozen WA fire" not in body and "bom_nsw</strong>" not in body
    assert "Not collected" in body and "official warning services" in body and "wa_dfes" in body
    assert "No faults across 1 sources" in body and "has not reported" not in body


def test_brief_never_shows_none_active_as_an_all_clear_while_sources_are_blocked(monkeypatch):
    line = bc.warnings_line(lambda limit: [])
    assert "none active." not in line and "not an all-clear" in line and "official warning services" in line
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", "none")
    assert bc.warnings_line(lambda limit: []) == "- Official warnings: none active."


def test_brief_alert_read_excludes_blocked_sources(monkeypatch):
    paths = []
    monkeypatch.setattr(store, "_get_strict", lambda path: paths.append(path) or [])
    store.load_active_emergency_alerts()
    assert f"source_key=not.in.({','.join(BLOCKED)})" in paths[0]
    monkeypatch.setenv("EMERGENCY_ALERTS_BLOCKED_SOURCES", "none")
    store.load_active_emergency_alerts()
    assert "not.in" not in paths[1]


# ---- 2. honest user agent -------------------------------------------------------------------------------------------


class _Sent(Exception):
    pass


def _capture_ua(monkeypatch, call):
    seen = []

    def _open(req, *a, **k):
        seen.append(req.get_header("User-agent"))
        raise _Sent()

    monkeypatch.setattr(urllib.request, "urlopen", _open)
    try:
        call()
    except _Sent:
        pass
    assert seen, "no request was made"
    return seen[0]


def _source(name="Some Source", url="https://example.org/news", source_type="scrape"):
    return SourceRecord(source_id="s1", source_name=name, category="c", priority_rank=1, source_type=source_type, url=url,
                        jurisdiction="AU", confidence_weight=1.0, active=True)


def test_rss_adapter_sends_the_platform_user_agent(monkeypatch):
    pytest.importorskip("feedparser")
    ua = _capture_ua(monkeypatch, rss_adapter.RSSAdapter(_source(source_type="rss")).collect)
    assert ua == sa._UA


def test_bom_adapter_sends_the_platform_user_agent(monkeypatch):
    ua = _capture_ua(monkeypatch, lambda: bom_warnings._http_get_bom("https://example.org/feed.xml"))
    assert ua == sa._UA


def test_health_collector_sends_the_platform_user_agent(monkeypatch):
    spec = importlib.util.spec_from_file_location("collect_health_signals_under_test", REPO / "tools" / "health" / "collect_health_signals.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fake = SimpleNamespace(stats={"errors": 0}, per_domain_limit=1)
    cls = next(v for v in vars(module).values() if isinstance(v, type) and "fetch_rss" in vars(v))
    seen = []

    def _open(req, *a, **k):
        seen.append(req.get_header("User-agent"))
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", _open)
    cls.fetch_rss(fake, {"source_name": "WHO", "url": "https://example.org/rss", "kind": "agency_news"})
    assert seen == [sa._UA]


@pytest.mark.parametrize("path", ["intelligence/ingestion/rss_adapter.py", "intelligence/ingestion/emergency_alert_adapters/bom_warnings.py",
                                  "tools/health/collect_health_signals.py"])
def test_no_browser_string_left_in_the_collectors(path):
    assert "Mozilla" not in (REPO / path).read_text(encoding="utf-8")


# ---- 3. a refusal is final ------------------------------------------------------------------------------------------


@pytest.fixture
def third_parties(monkeypatch):
    firecrawl = MagicMock(return_value="<html></html>")
    brightdata = MagicMock(return_value="<html></html>")
    monkeypatch.setattr(firecrawl_client, "fetch_html", firecrawl)
    monkeypatch.setattr(brightdata_fetch, "fetch_html", brightdata)
    yield
    firecrawl.assert_not_called()
    brightdata.assert_not_called()


def _http_error(code):
    def _raise(req, *a, **k):
        raise urllib.error.HTTPError(req.full_url, code, "refused", {}, None)
    return _raise


@pytest.mark.parametrize("code", [401, 403, 429])
@pytest.mark.parametrize("name", ["OAIC Breach Notifications", "AEMO Market Notices", "ASIC News Centre", "Optus National Outage Register",
                                  "ATO System Maintenance", "Some Source"])
def test_scrape_refusal_raises_and_is_never_refetched(code, name, monkeypatch, third_parties):
    pytest.importorskip("bs4")
    monkeypatch.setattr(urllib.request, "urlopen", _http_error(code))
    with pytest.raises(RuntimeError, match=f"HTTP {code}"):
        sa.ScrapeAdapter(_source(name)).collect()


def test_scrape_refusal_on_the_timeout_retry_is_also_final(monkeypatch, third_parties):
    pytest.importorskip("bs4")
    attempts = []

    def _open(req, *a, **k):
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError("slow")
        return _http_error(403)(req)

    monkeypatch.setattr(urllib.request, "urlopen", _open)
    with pytest.raises(RuntimeError, match="HTTP 403"):
        sa.ScrapeAdapter(_source("ASIC News Centre")).collect()


@pytest.mark.parametrize("code", [401, 403, 429])
@pytest.mark.parametrize("slug", ["telstra", "commbank", "agl"])
def test_downdetector_refusal_raises_and_is_never_refetched(code, slug, monkeypatch, third_parties):
    monkeypatch.setattr(urllib.request, "urlopen", _http_error(code))
    source = _source(f"Downdetector AU - {slug}", f"https://downdetector.com.au/status/{slug}/", "downdetector")
    with pytest.raises(RuntimeError, match=f"HTTP {code}"):
        dd.DowndetectorAdapter(source).collect()
