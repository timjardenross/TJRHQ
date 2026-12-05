"""Metadata-only permission: title, link, dates and source identity. No summary or body may reach storage or AI processing.
SYNTHETIC; no network."""
import json
from datetime import datetime, timezone

import pytest

from intelligence import brief_evidence as be
from intelligence import brief_themes as bt
from intelligence import captains_brief as cb
from intelligence import collection_permissions as perm
from intelligence.classification.classifier import classify
from intelligence.ingestion import collection_engine, publisher_verification
from intelligence.ingestion.base_adapter import BaseSourceAdapter
from intelligence.models import IntelligenceItem, SourceRecord
from intelligence.persistence import intelligence_store as store
from intelligence.ranking.ranker import rank
from intelligence.watchlist import webhook_queue

SECRET = "RESTRICTED-BODY-TEXT customers lost access to CVE-2026-0001"
NOW = datetime(2026, 11, 29, 1, tzinfo=timezone.utc)
ENV = perm.ENV


def source(name="Example Wire", **over):
    base = {"source_id": "src-1", "source_name": name, "source_type": "rss", "category": "media", "priority_rank": 2,
            "confidence_weight": 0.8, "url": "https://wire.example/", "rss_url": "https://wire.example/rss", "api_endpoint": None, "jurisdiction": "AU", "active": True}
    base.update(over)
    fields = SourceRecord.__dataclass_fields__
    return SourceRecord(**{k: v for k, v in base.items() if k in fields})


class Adapter(BaseSourceAdapter):
    def collect(self):
        return [self._make_item("Harbour Bank outage", SECRET, "https://wire.example/a", NOW,
                                provenance={"published_at_basis": "feed", "excerpt": SECRET})]


def direct_item(name="Example Wire"):
    return IntelligenceItem(source_id="src-1", source_name=name, source_priority=2, source_confidence_weight=0.8, source_category="media",
                            raw_title="Harbour Bank outage", raw_summary=SECRET, canonical_url="https://wire.example/a",
                            published_at=NOW, collected_at=NOW, provenance={"published_at_basis": "feed", "excerpt": SECRET})


def leaks(value) -> bool:
    return "RESTRICTED" in json.dumps(value, default=str)


@pytest.fixture(autouse=True)
def known_sources(monkeypatch):
    names = [("Example Wire", "src-1"), ("Open Source", "src-2"), ("Other", "src-3"), ("Other Source", "src-4"), ("example wire", "src-1")]
    monkeypatch.setattr(perm, "_registry", lambda: [source(n, source_id=i) for n, i in names])
    perm.forget_registry()
    yield
    perm.forget_registry()


@pytest.fixture
def restricted(monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai")


@pytest.mark.parametrize("setting", ["Example Wire", " example wire ,Other", "src-1"])
def test_the_adapter_never_produces_restricted_text(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    (item,) = Adapter(source()).collect()
    assert item.raw_summary is None and not leaks(item.__dict__)
    assert (item.raw_title, item.canonical_url, item.published_at) == ("Harbour Bank outage", "https://wire.example/a", NOW)
    assert item.provenance == {"published_at_basis": "feed"}
    event = classify(item)
    assert not leaks(event.__dict__) and event.affected_cves == []


def test_permitted_sources_are_unchanged(monkeypatch):
    for setting in ("", "Other Source"):
        monkeypatch.setenv(ENV, setting)
        (item,) = Adapter(source()).collect()
        assert item.raw_summary == SECRET


def test_collection_strips_an_adapter_that_builds_items_itself(restricted, monkeypatch):
    class Own(BaseSourceAdapter):
        def collect(self):
            return [direct_item()]
    monkeypatch.setitem(collection_engine._ADAPTER_MAP, "rss", Own)
    monkeypatch.setattr(perm, "_read_robots", lambda _url: (404, ""))
    monkeypatch.setattr(store, "save_source_health_batch", lambda *_: None)
    monkeypatch.setenv("INTELLIGENCE_PAUSED_SOURCES", "none")
    items, _ = collection_engine.collect_all([source()])
    assert items and not leaks([i.__dict__ for i in items])


def test_storage_refuses_restricted_text_from_any_caller(restricted, monkeypatch):
    posted = []
    monkeypatch.setattr(store, "_post", lambda table, row, **_: posted.append(row) or None)
    (event,) = rank([classify(direct_item())])
    store.save_event(event, ori={"organisation": "x", "executive_relevance": SECRET, "regulatory_topic": SECRET},
                     phase_a={"score_provenance": {"method": "heuristic"}})
    assert posted and posted[0]["raw_summary"] is None and not leaks(posted)


def test_the_original_page_is_never_fetched_for_a_restricted_source(restricted):
    (event,) = rank([classify(direct_item())])
    assert publisher_verification._candidates([event], NOW, set()) == []


def test_a_watch_notification_is_not_written_to_disk(restricted, monkeypatch, tmp_path):
    monkeypatch.setattr(webhook_queue, "QUEUE_DIR", tmp_path)
    monkeypatch.setattr(perm, "restricted_urls", lambda: frozenset({"https://wire.example/"}))
    webhook_queue.append_signal("changedetection", {"url": "https://wire.example/", "title": "Change", "summary": SECRET,
                                                    "message": SECRET})
    (line,) = (tmp_path / "changedetection.jsonl").read_text().splitlines()
    assert "RESTRICTED" not in line and json.loads(line)["title"] == "Change"


# ── text stored before the permission changed never reaches products or AI ──

def stored(name, source_id="src-1"):
    return {"event_id": "e1", "source_id": source_id, "raw_title": "Harbour Bank outage", "raw_summary": SECRET,
            "enriched_summary": SECRET, "canonical_url": "https://wire.example/a", "collected_at": NOW.isoformat(),
            "published_at": NOW.isoformat(), "geography": "Australia", "intelligence_source_registry": {"source_name": name}}


def test_every_reader_masks_earlier_text(restricted, monkeypatch):
    table = [stored("Example Wire")]
    get = lambda _t, q="": table if "offset" not in q or "offset=0" in q else []
    assert not leaks(be.load_events(get, hours=24, now=NOW))
    assert not leaks(bt.load_reports(get, now=NOW))
    monkeypatch.setattr(cb, "_sb_request", lambda *a, **k: [dict(r) for r in table])
    assert not leaks(cb._get_recent_signals())
    monkeypatch.setattr(store, "_get", lambda *a, **k: [dict(r) for r in table])
    assert not leaks(store.load_recent_events(days=7))


def test_a_row_whose_source_cannot_be_identified_is_masked(restricted, monkeypatch):
    monkeypatch.setattr(perm, "_source_names", dict)
    row = {"event_id": "e1", "raw_summary": SECRET}
    assert not leaks(perm.mask_rows([row]))
    named = stored("Open Source", "src-2")
    assert perm.mask_rows([named])[0]["raw_summary"] == SECRET


def test_nothing_is_masked_when_no_source_is_restricted(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert perm.mask_rows([{"raw_summary": SECRET}])[0]["raw_summary"] == SECRET


def test_an_unmatched_setting_is_reported(monkeypatch, caplog):
    monkeypatch.setenv(ENV, "Nobody At All")
    perm.check_configured()
    assert "nobody at all" in caplog.text and "nothing is collected" in caplog.text


def test_stored_text_is_withheld_from_analysis_and_exports(restricted, monkeypatch):
    from intelligence import intel_products_job as job
    from intelligence.workflow import service
    monkeypatch.setattr(perm, "_source_names", lambda: {"src-1": "Example Wire"})
    row = {"event_id": "e1", "source_id": "src-1", "raw_title": "Harbour Bank outage", "raw_summary": SECRET, "published_at": None}
    assert not leaks(service._signal_from_event(dict(row)))

    def getter(table, query):
        if table == "intelligence_source_registry":
            return [{"source_id": "src-1", "source_name": "Example Wire"}]
        return [dict(row)] if "published_at=is.null" in query and "offset" not in query else []
    out = job.fetch_rows(NOW, getter=getter)
    assert out and not leaks(out)


# ── configuration fails closed ──

@pytest.mark.parametrize("setting,restricted_expected", [
    ("Example Wire=metadata", True), ("Example Wire=ful", True), ("Example Wire=", True), ("Example Wire=headline", True),
    ("Example Wire=full", False), ("Example Wire = FULL", False), ("Example Wire=full,Example Wire=metadata", True),
])
def test_an_unknown_mode_is_metadata_only(monkeypatch, setting, restricted_expected):
    monkeypatch.setenv(ENV, setting)
    assert perm.is_metadata_only("Example Wire", "src-1") is restricted_expected


# ── before any fetch: robots, honest identity, no detail pages ──

@pytest.mark.parametrize("status,body,allowed", [
    (200, "User-agent: *\nAllow: /\n", True),
    (404, "", True),
    (200, "User-agent: *\nDisallow: /\n", False),
    (200, "User-agent: GPTBot\nDisallow: /\n", False),                    # an AI-agent bar applies to a collector that feeds AI
    (200, "User-agent: ClaudeBot\nDisallow: /rss\nUser-agent: *\nAllow: /\n", False),
    (403, "", False), (500, "", False), (None, "", False),
])
def test_robots_is_read_before_a_restricted_source_is_fetched(restricted, monkeypatch, status, body, allowed):
    monkeypatch.setattr(perm, "_read_robots", lambda _url: (status, body))
    fetched = []

    class Fetching(Adapter):
        def collect(self):
            fetched.append(True)
            return super().collect()

    items, health = Fetching(source()).run()
    assert bool(fetched) is allowed and bool(items) is allowed
    if not allowed:
        assert health.status == "failed" and "robots" in (health.error_message or "")


def test_a_permitted_source_is_fetched_without_a_robots_read(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setattr(perm, "_read_robots", lambda _url: pytest.fail("not read for a source with no restriction"))
    assert Adapter(source()).run()[0]


def test_a_restricted_feed_is_requested_under_the_platforms_own_name(restricted, monkeypatch):
    from intelligence.ingestion import rss_adapter
    seen = []

    def opened(req, timeout=None):
        seen.append(req.get_header("User-agent"))
        raise OSError("stop here")

    monkeypatch.setattr(perm, "open_restricted", opened)
    with pytest.raises(OSError):
        rss_adapter.RSSAdapter(source()).collect()
    assert seen == [perm.USER_AGENT] and "Mozilla" not in seen[0]


def test_scrape_detail_pages_are_not_fetched_for_a_restricted_source(restricted):
    assert perm.detail_pages_allowed(source()) is False
    assert perm.detail_pages_allowed(source("Open Source", source_id="src-2")) is True


# ── a setting that cannot be matched restricts everything ──

REGISTRY = [source("Example Wire"), source("Open Source", source_id="src-2", url="https://open.example/", rss_url=None)]


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setattr(perm, "_registry", lambda: list(REGISTRY))
    perm.forget_registry()
    yield
    perm.forget_registry()


@pytest.mark.parametrize("setting", [
    "Exmple Wire", "Example Wire;Open Source", "Example Wire=metadata,Gone Source", "Open Source,Example  Wires", "Exmple Wire=full,Typo",
])
def test_an_unmatched_entry_means_no_source_is_collected_in_full(registry, monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    assert perm.is_metadata_only("Example Wire", "src-1") and perm.is_metadata_only("Open Source", "src-2")
    (item,) = Adapter(source()).collect()
    assert item.raw_summary is None and Adapter(source()).run()[0] == []


def test_a_matched_setting_restricts_only_what_it_names(registry, monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire,src-2=full")
    assert perm.is_metadata_only("Example Wire", "src-1") and not perm.is_metadata_only("Open Source", "src-2")


@pytest.mark.parametrize("broken", [list, lambda: (_ for _ in ()).throw(OSError("registry down"))])
def test_an_unreadable_registry_restricts_everything(monkeypatch, broken):
    monkeypatch.setattr(perm, "_registry", broken)
    perm.forget_registry()
    monkeypatch.setenv(ENV, "Example Wire")
    assert perm.is_metadata_only("Open Source", "src-2")
    perm.forget_registry()


def test_a_mistyped_variable_name_restricts_everything(registry, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setenv("INTELLIGENCE_METADATA_ONLY_SOURCE", "Example Wire")
    assert perm.is_metadata_only("Open Source", "src-2") and perm.configured()


def test_no_setting_restricts_nothing_and_reads_no_registry(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setattr(perm, "_registry", lambda: pytest.fail("not read"))
    perm.forget_registry()
    assert not perm.is_metadata_only("Example Wire", "src-1")


# ── paths that fetch on their own stay off while any restriction is set ──

def test_publisher_pages_and_health_articles_are_not_fetched_while_restricted(registry, monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire")
    (event,) = rank([classify(direct_item("Open Source"))])
    assert publisher_verification._candidates([event], NOW, set()) == []
    assert perm.independent_fetch_allowed() is False
    monkeypatch.delenv(ENV)
    assert perm.independent_fetch_allowed() is True


# ═══ consolidated HOLD: mechanisms, not examples ═══

# 1. An access rule that cannot be evaluated reliably means no fetch.
@pytest.mark.parametrize("body", [
    "User-agent: *\nDisallow: /feed/*\n", "User-agent: *\nDisallow: /*.xml$\n", "User-agent: *\nDisallow: /f*d/\n",
    "User-agent: GPTBot   # AI crawler\nDisallow: /\n", "user-agent:gptbot#x\ndisallow: /feed\nUser-agent: *\nAllow: /\n",
    "User-agent: Other\nUser-agent: ClaudeBot\nDisallow: /feed/\n", "User-agent: CCBot/2.0\nDisallow: /\n",
    "<!DOCTYPE html><html><body>Access Denied</body></html>", "Access Denied", "{\"error\": \"forbidden\"}",
    "User-agent: *\nDisallow: /\nAllow: /public/\n", "Disallow /feed\n", "User-agent: *\nDisallow: /%66eed/\n", "User-agent: USS-TJR-Intelligence-Agent\nDisallow: /\n",
])
def test_rules_that_bar_or_cannot_be_read_refuse(body):
    assert perm.robots_refusal(200, body, "https://wire.example/feed/news.xml")


@pytest.mark.parametrize("body", [
    "", "# nothing here\n", "User-agent: *\nDisallow:\n", "User-agent: *\nDisallow: /private/\nCrawl-delay: 5\nSitemap: https://x/s.xml\n",
    "User-agent: *\nDisallow: /feed/\nAllow: /feed/news.xml\n", "User-agent: *\nAllow: /\nContent-Signal: search=yes\n",
    "User-agent: BadBot\nDisallow: /\n",
])
def test_rules_that_permit_are_honoured(body):
    assert perm.robots_refusal(200, body, "https://wire.example/feed/news.xml") == ""


# 2. Only the one path that is fully covered may fetch for a restricted source.
@pytest.mark.parametrize("kind", ["api", "scrape", "github_markdown", "downdetector", "browser", "changedetection", "uptime_kuma", "manual", "new"])
def test_only_rss_may_be_fetched_while_restricted(restricted, monkeypatch, kind):
    monkeypatch.setattr(perm, "_read_robots", lambda _url: (200, ""))
    assert "rss" in perm.refusal(source(source_type=kind))
    assert perm.refusal(source()) == ""


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_a_restricted_fetch_never_follows_a_redirect(code):
    import urllib.error
    import urllib.request
    handler = perm._NoRedirect()
    request = urllib.request.Request("https://wire.example/rss")
    with pytest.raises(urllib.error.HTTPError):
        handler.redirect_request(request, None, code, "moved", {}, "https://elsewhere.example/page")


# 3. A setting that cannot be trusted stops collection altogether.
@pytest.mark.parametrize("name,value", [
    (ENV, "Exmple Wire"), (ENV, "Example Wire;Open Source"), (ENV, "Example Wire=full,Example Wire=metadata"),
    (ENV, "Example Wire=metadata,Example Wire=full"), ("INTELLIGENCE_METADATA_ONLY_SOURCE", "Example Wire"),
    (ENV.lower(), "Example Wire"), (ENV + " ", "Example Wire"),
])
def test_an_untrustworthy_setting_collects_nothing(monkeypatch, name, value):
    fetched = []

    class Own(BaseSourceAdapter):
        def collect(self):
            fetched.append(self.source.source_name)
            return [direct_item()]

    monkeypatch.setitem(collection_engine._ADAPTER_MAP, "rss", Own)
    monkeypatch.setattr(store, "save_source_health_batch", lambda *_: None)
    monkeypatch.setenv("INTELLIGENCE_PAUSED_SOURCES", "none")
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setenv(name, value)
    perm.forget_registry()
    items, health = collection_engine.collect_all([source(), source("Open Source", source_id="src-2")])
    assert items == [] and fetched == [] and {h.status for h in health} == {"failed"}
    assert Own(source()).run()[0] == [] and fetched == []


def test_the_other_registry_fetcher_skips_restricted_sources(restricted, monkeypatch):
    import sys

    from tools.intelligence import wellness_rss_import as script
    seen = []
    monkeypatch.setattr(store, "load_source_registry", lambda: [source(category="wellness"),
                                                                source("Open Source", source_id="src-2", category="wellness")])
    monkeypatch.setattr(script, "_collect_rss", lambda sources: seen.extend(s.source_name for s in sources) or [])
    monkeypatch.setattr(sys, "argv", ["x", "--dry-run"])
    try:
        script.main()
    except SystemExit:
        pass
    assert seen == ["Open Source"]


# ═══ Prod Ops hold: the remaining leak mechanisms ═══

def test_an_id_setting_masks_rows_that_carry_only_the_source_name(monkeypatch):
    monkeypatch.setenv(ENV, "src-1")
    row = {"event_id": "e1", "raw_summary": SECRET, "analysis_summary": SECRET, "intelligence_source_registry": {"source_name": "Example Wire"}}
    assert not leaks(perm.mask_rows([row]))


@pytest.mark.parametrize("setting", ['"Example Wire"', "'Example Wire'", "Example Wire–metadata", "Example Wire - metadata",
                                      "Example, Wire", "[Example Wire]"])
def test_quoted_dashed_or_split_names_never_collect_in_full(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    assert Adapter(source()).run()[0] == []


def test_nothing_derived_from_a_restricted_summary_is_kept(restricted):
    item = direct_item()
    item.provenance = {"published_at_basis": "feed", "event_window_start": "2026-12-01T00:00:00+00:00", "event_window_end": None}
    assert perm.restrict(item).provenance == {"published_at_basis": "feed"}


def test_the_feed_summary_is_dropped_before_anything_reads_it(restricted, monkeypatch):
    from intelligence import provenance as prov
    from intelligence.ingestion import rss_adapter
    seen = []
    real = prov.parse_event_window
    monkeypatch.setattr(prov, "parse_event_window", lambda text: seen.append(text) or real(text))
    feed = (b"<?xml version='1.0'?><rss version='2.0'><channel><title>t</title><item><title>Harbour Bank outage</title>"
            b"<link>https://wire.example/a</link><description>RESTRICTED-BODY-TEXT maintenance 1 Dec 02:00 UTC</description></item></channel></rss>")

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, *_):
            return feed

    monkeypatch.setattr(perm, "open_restricted", lambda *a, **k: Reply())
    adapter = rss_adapter.RSSAdapter(source())
    items = adapter.collect()
    assert items and not leaks([i.__dict__ for i in items]) and not leaks(seen)


def test_audit_classifier_and_tracker_never_see_restricted_text(restricted, monkeypatch):
    from intelligence.classification import content_classifier
    from intelligence.watchlist import tracker
    row = stored("Example Wire")
    row["analysis_summary"] = SECRET
    assert "restricted" not in tracker._text_of(dict(row))
    scored = content_classifier.score_for_content(dict(row, raw_title="Harbour Bank outage"))
    assert scored is None or not leaks(scored.__dict__)


def test_watch_notifications_keep_what_draining_needs_and_log_no_body(restricted, monkeypatch, tmp_path):
    monkeypatch.setattr(webhook_queue, "QUEUE_DIR", tmp_path)
    monkeypatch.setattr(perm, "restricted_urls", lambda: frozenset({"https://wire.example/"}))
    webhook_queue.append_signal("changedetection", {"url": "https://wire.example/", "source_url": "https://wire.example/",
                                                    "title": "Change", "summary": SECRET})
    assert webhook_queue.drain_signals("changedetection", source_url="https://wire.example/")
    from pathlib import Path
    for name in ("changedetection_webhook.py", "uptime_kuma_webhook.py"):
        text = (Path(webhook_queue.__file__).parent / name).read_text()
        assert "%r\", body" not in text and "not queued: %r" not in text


# ═══ principal, 29 Nov: restricted-source headlines enter no AI prompt unless the permission says so ═══

@pytest.mark.parametrize("setting", ["Example Wire", "Example Wire=metadata", "src-1", "Example Wire=metadata+al", "Example Wire=ai"])
def test_without_explicit_ai_permission_nothing_is_collected_or_stored(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    monkeypatch.setattr(perm, "_read_robots", lambda _url: (404, ""))
    fetched, posted = [], []

    class Fetching(Adapter):
        def collect(self):
            fetched.append(True)
            return super().collect()

    items, health = Fetching(source()).run()
    assert items == [] and fetched == [] and "AI" in health.error_message
    monkeypatch.setattr(store, "_post", lambda table, row, **_: posted.append(row) or None)
    assert store.save_event(rank([classify(direct_item())])[0]) is None and posted == []


def test_with_explicit_ai_permission_metadata_only_is_collected(monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai")
    monkeypatch.setattr(perm, "_read_robots", lambda _url: (404, ""))
    items, _ = Adapter(source()).run()
    assert [(i.raw_title, i.raw_summary) for i in items] == [("Harbour Bank outage", None)]


@pytest.mark.parametrize("setting", ["Example Wire", "Exmple Wire", "Example Wire=metadata,Example Wire=metadata+ai"])
def test_earlier_headlines_never_reach_a_prompt(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    table = [stored("Example Wire")]
    get = lambda _t, q="": table if "offset" not in q or "offset=0" in q else []
    monkeypatch.setattr(cb, "_sb_request", lambda *a, **k: [dict(r) for r in table])
    monkeypatch.setattr(store, "_get", lambda *a, **k: [dict(r) for r in table])
    for read in (be.load_events(get, hours=24, now=NOW), bt.load_reports(get, now=NOW), cb._get_recent_signals(),
                 store.load_recent_events(days=7), perm.mask_rows([dict(table[0])])):
        assert "Harbour" not in json.dumps(list(read), default=str)


def test_other_sources_headlines_are_untouched(monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire")
    assert perm.mask_rows([stored("Open Source", "src-2")])[0]["raw_title"] == "Harbour Bank outage"


def test_a_watch_notification_without_ai_permission_is_not_written(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV, "Example Wire")
    monkeypatch.setattr(webhook_queue, "QUEUE_DIR", tmp_path)
    webhook_queue.append_signal("changedetection", {"url": "https://wire.example/", "title": "Change", "summary": SECRET})
    assert not (tmp_path / "changedetection.jsonl").exists() or "Change" not in (tmp_path / "changedetection.jsonl").read_text()


# ═══ Prod Ops M1-M6 ═══

def test_the_rules_are_read_for_the_address_that_is_actually_fetched(restricted, monkeypatch):
    from intelligence.ingestion import rss_adapter
    asked = []
    monkeypatch.setattr(perm, "_read_robots", lambda url: asked.append(url) or (200, "User-agent: *\nDisallow: /api/\n"))
    s = source(rss_url=None, api_endpoint="https://wire.example/api/feed.xml#x")
    assert perm.refusal(s).startswith("robots") and asked == ["https://wire.example/api/feed.xml"]
    assert rss_adapter.RSSAdapter(s)._feed_url == asked[0]


@pytest.mark.parametrize("between", ["Sitemap: https://x/s.xml", "Crawl-delay: 5", "Content-Signal: ai-input=no", "Host: x"])
def test_other_lines_between_agents_do_not_split_a_group(between):
    body = f"User-agent: GPTBot\n{between}\nUser-agent: Other\nDisallow: /\n"
    assert perm.robots_refusal(200, body, "https://wire.example/rss")


def test_naming_an_inactive_source_is_not_an_error(monkeypatch):
    from intelligence.persistence import intelligence_store as real
    monkeypatch.undo()
    rows_ = [{"source_id": "src-1", "source_name": "Example Wire", "url": "u", "active": False},
             {"source_id": "src-2", "source_name": "Open Source", "url": "v", "active": True}]
    monkeypatch.setattr(real, "load_source_registry_all", lambda: rows_)
    perm.forget_registry()
    monkeypatch.setenv(ENV, "Example Wire")
    assert perm.unmatched() == [] and not perm.is_metadata_only("Open Source", "src-2")
    perm.forget_registry()


def test_a_row_under_a_name_the_registry_no_longer_knows_is_left_out(monkeypatch):
    monkeypatch.setenv(ENV, "src-1")
    row = {"event_id": "e", "raw_title": "Harbour Bank outage", "raw_summary": SECRET, "source_name": "Old Wire Name"}
    assert perm.mask_rows([row]) == []


def test_the_digest_sync_stores_nothing_for_a_restricted_or_untrusted_setting(monkeypatch):
    from tools.intelligence import github_brief_sync as sync
    monkeypatch.setattr(sync, "_run_inner", lambda *a, **k: pytest.fail("ran"))
    monkeypatch.setattr(sync, "_resolve_source", lambda *_: source("Example Wire"))
    for setting in ("Example Wire", "Exmple Wire"):
        monkeypatch.setenv(ENV, setting)
        assert sync.run(1, dry_run=False, backfill=False)["skipped"]


@pytest.mark.parametrize("script", ["scripts/export_weekly_evidence.py", "tools/ops/live_cycle_queries.py"])
def test_export_scripts_apply_the_same_rule(script):
    from pathlib import Path
    assert "mask_rows(" in (Path(__file__).resolve().parents[1] / script).read_text()


# ═══ Codex HOLD on f4790fc4: one source named two ways ═══

@pytest.mark.parametrize("setting", [
    "Example Wire=metadata,src-1=metadata+ai", "src-1=metadata,Example Wire=metadata+ai", "EXAMPLE WIRE=metadata,SRC-1=metadata+ai",
    "Example Wire=full,src-1=metadata", "src-1=full,Example Wire", "Example Wire=metadata+ai,src-1=full",
])
def test_conflicting_name_and_id_settings_are_untrustworthy(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    assert perm.unmatched() and not perm.ai_permitted("Example Wire", "src-1")
    assert perm.mask_rows([stored("Example Wire")]) == [] and perm.refusal(source())


@pytest.mark.parametrize("setting", ["Example Wire=metadata+ai,src-1=metadata+ai", "Example Wire=metadata,src-1"])
def test_agreeing_aliases_are_accepted(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    assert perm.unmatched() == []


@pytest.mark.parametrize("registry_rows", [
    [("Example Wire", "src-1"), ("Example Wire", "src-2")], [("Example Wire", "src-1"), ("example  wire", "src-2")],
    [("Example Wire", "src-1"), ("src-1", "src-2")],
])
def test_a_name_that_means_two_sources_is_untrustworthy(monkeypatch, registry_rows):
    monkeypatch.setattr(perm, "_registry", lambda: [source(n, source_id=i) for n, i in registry_rows])
    perm.forget_registry()
    monkeypatch.setenv(ENV, registry_rows[1][0] + "=metadata+ai" if registry_rows[1][0] == "src-1" else "Example Wire=metadata+ai")
    assert perm.unmatched() and not perm.ai_permitted("Example Wire", "src-2")
    perm.forget_registry()


def test_ambiguity_is_worked_out_once_per_setting_and_registry(monkeypatch):
    """Asked several times for every stored row: repeating the comparison made a day of rows take longer than the brief's slot."""
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai")
    perm._ambiguous_for.cache_clear()
    rows = [{"source_id": "src-2", "source_name": "Open Source", "raw_title": f"t{i}"} for i in range(200)]
    assert len(perm.mask_rows(rows)) == 200
    assert perm._ambiguous_for.cache_info().misses == 1


def test_a_changed_setting_or_registry_is_judged_again(monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai")
    assert not perm.unmatched()
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai,src-1=full")
    assert any("different modes" in p for p in perm.unmatched())
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai")
    assert not perm.unmatched()
    perm.forget_registry()
    monkeypatch.setattr(perm, "_registry", lambda: [source("Example Wire", source_id="src-1"), source("Example Wire", source_id="src-9")])
    assert any("more than one source" in p for p in perm.unmatched())
