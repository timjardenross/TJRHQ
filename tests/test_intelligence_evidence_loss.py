"""Two ways evidence is lost between collection and the brief.

1. Near-duplicate clustering marks materially different reports DUPLICATE, which
   every evidence reader excludes (signal_status=neq.DUPLICATE).
2. Cross-run dedup drops any item whose canonical_url is already stored, so a
   publisher's in-place update is never recorded.

Each group also holds true duplicates that must still be removed, so neither can
be passed by switching dedup off. No network or database: PostgREST is faked.
"""

import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from intelligence.classification.classifier import classify
from intelligence.ingestion.phase_a_enrichment import enrich_and_save
from intelligence.models import IntelligenceItem
from intelligence.persistence import intelligence_store as store
from intelligence.ranking.ranker import rank

DAY1 = datetime(2026, 11, 24, 3, 0, tzinfo=timezone.utc)


def _item(title, summary, url, published=DAY1, collected=DAY1, source="src-a"):
    return IntelligenceItem(
        source_id=source, source_name="Example Source", source_priority=2,
        source_confidence_weight=0.8, source_category="media", raw_title=title,
        raw_summary=summary, canonical_url=url, published_at=published, collected_at=collected,
    )


# ─── 1. Near-duplicate clustering ────────────────────────────────────────────

class _Store:
    def __init__(self):
        self.rows = []

    def save_event(self, event, ori=None, phase_a=None):
        eid = f"id-{len(self.rows)}"
        self.rows.append((event, dict(phase_a or {}), eid))
        return eid


def _enrich(texts):
    """One collection batch from one publisher; returns rows in input order."""
    items = [_item(t, s, f"https://publisher.example/{n}") for n, (t, s) in enumerate(texts)]
    fake = _Store()
    stats = enrich_and_save(rank([classify(i) for i in items], period_start=DAY1 - timedelta(days=1)), fake)
    assert stats["failed"] == 0
    by_url = {e.canonical_url: (pa, eid) for e, pa, eid in fake.rows}
    return [by_url[i.canonical_url] for i in items]


def _hidden(row):
    # Readers exclude exactly this status. If the fix changes the readers instead, change this one helper.
    return row[0].get("signal_status") == "DUPLICATE"


# Constructed pairs (fictitious organisations) except the last, which is two real CISA notices (public domain, excerpted).
DISTINCT = {
    "restored": [
        ("Kestrel Telecom outage cuts mobile services across Queensland",
         "Thousands of Kestrel Telecom customers in Queensland lost mobile services on Tuesday morning."),
        ("Kestrel Telecom restores mobile services across Queensland",
         "Kestrel Telecom says mobile services for Queensland customers were restored on Tuesday afternoon."),
    ],
    "number_changed": [
        ("Storm leaves 40,000 Ridgeline Energy customers without power",
         "About 40,000 homes and businesses lost power after storms damaged Ridgeline Energy lines."),
        ("Storm leaves 120,000 Ridgeline Energy customers without power",
         "About 120,000 homes and businesses lost power after storms damaged Ridgeline Energy lines."),
    ],
    "decimal_changed": [
        ("Court orders Meridian Super to pay penalty", "The court ordered Meridian Super to pay $2.5 million."),
        ("Court orders Meridian Super to pay penalty", "The court ordered Meridian Super to pay $25 million."),
    ],
    "negation_reversed": [
        ("Northgate Health says no patient data accessed in cyber attack",
         "Northgate Health says there is no evidence patient data was accessed during the cyber attack."),
        ("Northgate Health says patient data accessed in cyber attack",
         "Northgate Health says there is evidence patient data was accessed during the cyber attack."),
    ],
    "different_place": [
        ("Kestrel Telecom outage cuts mobile services across Queensland",
         "Thousands of Kestrel Telecom customers in Queensland lost mobile services on Tuesday morning."),
        ("Kestrel Telecom outage cuts mobile services across Tasmania",
         "Thousands of Kestrel Telecom customers in Tasmania lost mobile services on Tuesday morning."),
    ],
    "different_organisation": [
        ("Harbour Bank app and card payments fail for customers",
         "Harbour Bank customers could not use the app or make card payments on Friday."),
        ("Summit Bank app and card payments fail for customers",
         "Summit Bank customers could not use the app or make card payments on Friday."),
    ],
    "real_cisa_kev_notices": [
        ("CISA Adds Three Known Exploited Vulnerabilities to Catalog",
         ("CISA has added three new vulnerabilities to its Known Exploited Vulnerabilities (KEV) Catalog, based on "
         "evidence of active exploitation. CVE-2026-120705 OSGeo GeoServer XML Injection Vulnerability")),
        ("CISA Adds Three Known Exploited Vulnerabilities to Catalog",
         ("CISA has added three new vulnerabilities to its Known Exploited Vulnerabilities (KEV) Catalog, based on "
         "evidence of active exploitation. CVE-2026-131914 Idunno AntiCsrf Deserialization of Untrusted Data Vulnerability")),
    ],
}


@pytest.mark.parametrize("name", DISTINCT)
def test_materially_different_reports_are_not_hidden(name):
    rows = _enrich(DISTINCT[name])
    assert [_hidden(r) for r in rows] == [False, False]


def test_update_is_not_hidden_by_riding_along_with_true_duplicates():
    first, update = DISTINCT["restored"]
    rows = _enrich([first, first, update])
    assert sum(_hidden(r) for r in rows[:2]) == 1
    assert not _hidden(rows[2])


@pytest.mark.parametrize("second", [
    ("Harbour Bank card payments fail", "Harbour Bank customers could not make card payments on Friday."),
    ("HARBOUR BANK card payments fail ", "Harbour Bank customers could not make card payments  on Friday"),
], ids=["identical", "case_space_punctuation_only"])
def test_true_duplicate_from_same_publisher_is_still_hidden(second):
    first = ("Harbour Bank card payments fail", "Harbour Bank customers could not make card payments on Friday.")
    rows = _enrich([first, second])
    hidden = [r for r in rows if _hidden(r)]
    kept = [r for r in rows if not _hidden(r)]
    assert len(hidden) == 1 and len(kept) == 1
    assert hidden[0][0]["canonical_signal_id"] == kept[0][1]


# ─── 2. Same address, changed content ────────────────────────────────────────

class _Db:
    """Just enough PostgREST: in/eq/ilike/gte/lt filters, and the dedup_hash upsert save_event relies on."""

    def __init__(self):
        self.tables = {}

    def post(self, table, payload, on_conflict=None):
        rows = self.tables.setdefault(table, [])
        if on_conflict:
            keys = on_conflict.split(",")
            for row in rows:
                if all(row.get(k) == payload.get(k) for k in keys):
                    row.update(payload)  # resolution=merge-duplicates overwrites in place
                    return dict(row)
        row = {"event_id": f"id-{len(rows)}", **payload}
        rows.append(row)
        return dict(row)

    def get(self, path, *args, **kwargs):
        table, _, query = path.partition("?")
        rows = list(self.tables.get(table, []))
        limit, offset = None, 0
        for part in filter(None, query.split("&")):
            key, _, value = part.partition("=")
            value = urllib.parse.unquote(value)
            if key == "select":
                continue
            if key == "limit":
                limit = int(value)
                continue
            if key == "offset":
                offset = int(value)
                continue
            if key == "order":
                column, _, direction = value.partition(".")
                rows.sort(key=lambda r: r.get(column) or "", reverse=direction.startswith("desc"))
                continue
            op, _, arg = value.partition(".")
            if op == "in":
                wanted = {v.replace('\\"', '"').replace("\\\\", "\\") for v in arg[2:-2].split('","')}
                rows = [r for r in rows if r.get(key) in wanted]
            elif op == "eq":
                rows = [r for r in rows if str(r.get(key)) == arg]
            elif op == "ilike":
                rows = [r for r in rows if str(r.get(key)).lower() == arg.lower()]
            elif op == "gte":
                rows = [r for r in rows if str(r.get(key)) >= arg]
            elif op == "lt":
                rows = [r for r in rows if str(r.get(key)) < arg]
            else:
                raise AssertionError(f"fake PostgREST does not support {part!r}")
        return [dict(r) for r in rows[offset:][:limit]]


@pytest.fixture
def db(monkeypatch):
    fake = _Db()
    monkeypatch.setattr(store, "_get", fake.get)
    monkeypatch.setattr(store, "_get_strict", fake.get)
    monkeypatch.setattr(store, "_post", fake.post)
    monkeypatch.setattr(store, "_publish_core_event", lambda *a, **k: None)
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda *a, **k: None)
    return fake


def _collect(*items):
    """The scheduler's order: classify, cross-run filter, rank, save. Returns what was saved."""
    fresh = store.filter_unpersisted_events([classify(i) for i in items])
    ranked = rank(fresh, period_start=DAY1 - timedelta(days=1))
    for event in ranked:
        assert store.save_event(event)
    return ranked


def _stored_summaries(db):
    return {v for rows in db.tables.values() for r in rows for k, v in r.items() if k == "raw_summary"}


URL = "https://publisher.example/incidents/42"
TITLE = "Kestrel Telecom mobile outage"
OLD = "Kestrel Telecom says emergency calls were not affected by the outage."
NEW = "Kestrel Telecom now says emergency calls were affected by the outage."
DAY2 = DAY1 + timedelta(days=1)

UPDATES = {
    "summary_corrected_same_title_and_date": (
        _item(TITLE, OLD, URL), _item(TITLE, NEW, URL, collected=DAY2)),
    "status_page_new_title": (
        _item(TITLE, OLD, URL),
        _item("Kestrel Telecom mobile outage: emergency calls affected", NEW, URL, published=DAY2, collected=DAY2)),
    "constant_url_page_without_date": (
        _item(TITLE, OLD, URL, published=None), _item(TITLE, NEW, URL, published=None, collected=DAY2)),
    "decimal_point_only": (
        _item(TITLE, "Penalty of $2.5 million.", URL), _item(TITLE, "Penalty of $25 million.", URL, collected=DAY2)),
}


@pytest.mark.parametrize("name", UPDATES)
def test_changed_content_at_known_url_is_recorded_without_losing_the_old_version(db, name):
    old, new = UPDATES[name]
    assert len(_collect(old)) == 1
    assert len(_collect(new)) == 1, "update dropped"
    assert {old.raw_summary, new.raw_summary} <= _stored_summaries(db), "a version was lost or overwritten"
    assert _collect(new) == [], "an already recorded update must not be recorded again"


UNCHANGED = {
    "identical_reread": _item(TITLE, OLD, URL, collected=DAY2),
    "undated_page_next_day": _item(TITLE, OLD, URL, published=None, collected=DAY2),
    "case_and_whitespace_only": _item(TITLE.upper(), "  " + OLD.replace(" ", "  "), URL, collected=DAY2),
}


@pytest.mark.parametrize("name", UNCHANGED)
def test_unchanged_content_at_known_url_is_still_dropped(db, name):
    first_published = None if name == "undated_page_next_day" else DAY1
    assert len(_collect(_item(TITLE, OLD, URL, published=first_published))) == 1
    assert _collect(UNCHANGED[name]) == []
    assert len(db.tables["intelligence_events"]) == 1
