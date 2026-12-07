"""End-to-end selection over persisted evidence: store rows -> candidates -> selection -> RankedEvent for rendering, with
publication state taken from confirmed deliveries only. Fake store; no network."""
from datetime import UTC, datetime

from intelligence.brief import publication_window as pw

T0 = datetime(2026, 12, 6, 8, tzinfo=UTC)


def row(eid, url, rank=70.0, collected="2026-12-06T10:00:00+00:00", **kw):
    base = {"event_id": eid, "source_id": "src-1", "source_name": "Src One", "raw_title": f"Title {eid}", "canonical_url": url,
            "rank_score": rank, "collected_at": collected, "suppressed": False, "disposition": "WATCH", "retained_change": False,
            "event_type": "outage", "geography": "AU", "sector": "telecom", "confidence": 0.8, "raw_summary": "s", "dedup_hash": eid}
    base.update(kw)
    return base


class FakeStore:
    def __init__(self, rows, cycles):
        self.rows, self.cycles = rows, cycles

    def fetch_window_events(self, period_start):
        return list(self.rows)

    def fetch_confirmed_cycles(self, period_start):
        return list(self.cycles)


def test_unbriefed_persisted_event_reaches_rendering_model():
    store = FakeStore([row("e1", "https://a.example/1", rank=80)], cycles=[])
    chosen, _s, _u = pw.select_top(store, T0, limit=5)
    assert [c.event_id for c in chosen] == ["e1"]
    assert chosen[0].raw_title == "Title e1" and chosen[0].rank_score == 80.0


def test_delivered_cycle_suppresses_repeat_and_keeps_consequential_update():
    rows = [row("old", "https://a.example/1", rank=80, collected="2026-12-05T10:00:00+00:00"),
            row("same", "https://a.example/2", rank=80, collected="2026-12-06T10:00:00+00:00"),
            row("upd", "https://a.example/3", rank=60, collected="2026-12-06T11:00:00+00:00", retained_change=False)]
    # cycle delivered: contained "old" revision-1 of identity /1 and "upd" identity /3 at revision 1
    delivered = {"delivered": True, "rows": [rows[0], rows[2]]}
    # new version of /3 that is consequential
    rows.append(row("upd2", "https://a.example/3", rank=60, collected="2026-12-06T12:00:00+00:00", retained_change=True))
    chosen, _s, _u = pw.select_top(FakeStore(rows, [delivered]), T0, limit=5)
    ids = [c.event_id for c in chosen]
    assert "same" in ids                      # never delivered: included
    assert "old" not in ids                   # delivered and unchanged: not repeated
    assert "upd2" in ids                      # consequential update to a delivered item: eligible


def test_failed_delivery_cycle_does_not_count_as_communicated():
    rows = [row("e1", "https://a.example/1", rank=80)]
    failed = {"delivered": False, "rows": rows}
    chosen, _s, _u = pw.select_top(FakeStore(rows, [failed]), T0, limit=5)
    assert [c.event_id for c in chosen] == ["e1"]


def test_below_significance_and_suppressed_stay_out_of_the_brief():
    rows = [row("low", "https://a.example/4", rank=10), row("sup", "https://a.example/5", rank=95, suppressed=True),
            row("ok", "https://a.example/6", rank=70)]
    chosen, _s, _u = pw.select_top(FakeStore(rows, []), T0, limit=5)
    assert [c.event_id for c in chosen] == ["ok"]


def test_limit_applies_after_ranking():
    rows = [row(f"e{i}", f"https://a.example/{i}", rank=50 + i) for i in range(8)]
    chosen, _s, _u = pw.select_top(FakeStore(rows, []), T0, limit=3)
    assert [c.event_id for c in chosen] == ["e7", "e6", "e5"]


def test_quiet_window_is_an_honest_empty_selection():
    chosen, sel, _u = pw.select_top(FakeStore([], []), T0, limit=5)
    assert chosen == [] and sel.included == []


def test_flag_default_is_off(monkeypatch):
    monkeypatch.delenv(pw.FLAG, raising=False)
    assert pw.enabled() is False


def test_selected_persisted_event_renders_through_the_brief_event_model():
    from intelligence.brief.brief_generator import BriefGenerator
    store = FakeStore([row("e9", "https://a.example/9", rank=77)], cycles=[])
    chosen, _s, _u = pw.select_top(store, T0, limit=5)
    gen = BriefGenerator.__new__(BriefGenerator)
    be = gen._to_brief_event(chosen[0])
    assert be.event_id == "e9" and be.title == "Title e9" and be.rank_score == 77.0
