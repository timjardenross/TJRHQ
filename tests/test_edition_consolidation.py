"""EDITION_CONSOLIDATION_V1 in the delivered edition's regulation section: off = unchanged; on = story-level joins and
significance-led order. Synthetic events only."""
from datetime import UTC, datetime, timedelta

from intelligence import eod_assessment as ea

NOW = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)
SINCE = NOW - timedelta(hours=24)


def ev(i, title, source="ASIC News Centre", rank=50.0, minutes=60, summary=""):
    return {"id": f"{i:08d}-0000", "title": title, "source": source, "summary": summary, "rank_score": rank,
            "collected_at": (NOW - timedelta(minutes=minutes)).isoformat(), "url": f"https://asic.example/{i}"}


DISTINCT = [ev(1, "ASIC bans former director John Smith from managing companies"),
            ev(2, "ASIC bans financial adviser Jane Doe for five years", minutes=50)]


def test_flag_off_keeps_legacy_merge_and_order(monkeypatch):
    monkeypatch.delenv(ea.CONSOLIDATION_FLAG, raising=False)
    items = ea.policy_items(DISTINCT, SINCE, NOW)
    assert len(items) == 1 and items[0].story is None           # legacy: one shared word ("bans") joined two actions


def test_flag_on_keeps_distinct_actions_by_one_regulator_apart(monkeypatch):
    monkeypatch.setenv(ea.CONSOLIDATION_FLAG, "1")
    items = ea.policy_items(DISTINCT, SINCE, NOW)
    assert len(items) == 2


def test_flag_on_joins_the_same_development_and_keeps_corroboration(monkeypatch):
    monkeypatch.setenv(ea.CONSOLIDATION_FLAG, "1")
    events = [ev(3, "ASIC sues Example Super over member fee overcharging"),
              ev(4, "ASIC sues Example Super over member fee overcharging - Outlet B", source="Google News", minutes=30)]
    [item] = ea.policy_items(events, SINCE, NOW)
    assert len(item.outlets) == 2 and item.story.relations == ["corroboration"]
    assert "REPORTED" not in item.line() and "FACT" in item.line()


def test_flag_on_shows_escalation_in_the_line(monkeypatch):
    monkeypatch.setenv(ea.CONSOLIDATION_FLAG, "1")
    events = [ev(5, "ASIC sues Example Super over member fee overcharging"),
              ev(6, "ASIC sues Example Super over member fee overcharging, class action expected", minutes=20)]
    [item] = ea.policy_items(events, SINCE, NOW)
    assert "escalated in later reporting" in item.line()


def test_flag_on_orders_by_significance_within_a_kind_so_the_limit_cuts_least_significant(monkeypatch):
    monkeypatch.setenv(ea.CONSOLIDATION_FLAG, "1")
    titles = ["Alpha crypto exchange licensing", "Bravo insurance claims handling", "Charlie superannuation fees review",
              "Delta cyber resilience survey", "Echo greenwashing guide", "Foxtrot payday lending study", "Golf audit quality findings",
              "Hotel market integrity rules"]
    events = [ev(10 + n, f"ASIC releases {t}", rank=40.0 + n, minutes=100 - n) for n, t in enumerate(titles)]
    items = ea.policy_items(events, SINCE, NOW)
    shown = items[:ea.POLICY_LIMIT]
    assert [round(p.significance) for p in shown] == [47, 46, 45, 44, 43, 42]


def test_flag_off_orders_by_title_as_before(monkeypatch):
    monkeypatch.delenv(ea.CONSOLIDATION_FLAG, raising=False)
    titles = ["Hotel market integrity rules", "Alpha crypto exchange licensing"]
    events = [ev(20 + n, f"ASIC releases {t}", rank=90.0 - 50 * n, minutes=10 + n) for n, t in enumerate(titles)]
    items = ea.policy_items(events, SINCE, NOW)
    assert [p.title.split()[2] for p in items] == ["Alpha", "Hotel"]


def _getter(seen):
    def get(table, query):
        seen.append(query)
        if "collected_at=gte." in query and "canonical_url=in." not in query and not seen[1:]:
            return [{"event_id": "e1", "raw_title": "T", "raw_summary": "", "geography": "AU", "collected_at": "2026-12-06T10:00:00Z",
                     "published_at": None, "canonical_url": "https://x.example/1", "suppressed": False, "rank_score": 61.5,
                     "intelligence_source_registry": {"source_name": "ABC News", "url": "https://abc.example", "rss_url": None}}]
        return []
    return get


def test_significance_is_read_only_when_the_flag_is_on(monkeypatch):
    from intelligence import brief_evidence as be
    monkeypatch.delenv(ea.CONSOLIDATION_FLAG, raising=False)
    seen = []
    off = be.load_events(_getter(seen), hours=24, now=NOW)
    assert "rank_score" not in seen[0] and all("rank_score" not in r for r in off)    # production query unchanged
    monkeypatch.setenv(ea.CONSOLIDATION_FLAG, "1")
    seen = []
    on = be.load_events(_getter(seen), hours=24, now=NOW)
    assert ",rank_score" in seen[0] and on[0]["rank_score"] == 61.5


def test_register_entries_carry_significance_so_ordering_is_not_distorted(monkeypatch):
    monkeypatch.setenv(ea.CONSOLIDATION_FLAG, "1")
    reg = {"id": "00000099-0000", "title": "Example Amendment Rules 2026", "source": "Federal Register of Legislation", "rank_score": 54.0,
           "summary": f"registered {(NOW - timedelta(days=1)).date()}; commencement {(NOW + timedelta(days=30)).date()}",
           "collected_at": (NOW - timedelta(minutes=30)).isoformat(), "url": "https://legislation.example/1"}
    low = ev(98, "ASIC quarterly market bulletin for December", rank=32.0)
    items = ea.policy_items([reg, low], SINCE, NOW)
    assert [round(p.significance) for p in items] == [54, 32]
