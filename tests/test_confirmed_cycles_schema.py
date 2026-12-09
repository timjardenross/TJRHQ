"""fetch_confirmed_cycles reads delivery state from columns that exist.

captains_daily_briefs has no morning_cycle_id column (Prod Ops, 7 Dec). The Captain's morning row is linked to the ORI brief through
brief_date (local date) = intelligence_briefs.morning_cycle_id.
"""
from datetime import UTC, datetime

from intelligence.persistence import intelligence_store as store


def _fake(responses, calls):
    def get(path, timeout=10):
        calls.append(path)
        for prefix, rows in responses:
            if path.startswith(prefix):
                return rows
        return []
    return get


def test_uses_brief_date_not_missing_column(monkeypatch):
    calls = []
    monkeypatch.setattr(store, "_get_strict", _fake([
        ("captains_daily_briefs", [{"brief_date": "2026-12-06"}, {"brief_date": "2026-12-06"}, {"brief_date": "2026-12-05"}]),
        ("intelligence_briefs?select=brief_id&morning_cycle_id=eq.2026-12-06", [{"brief_id": "b6"}]),
        ("intelligence_briefs?select=brief_id&morning_cycle_id=eq.2026-12-05", []),
        ("intelligence_events", [{"event_id": "e1"}]),
    ], calls))
    cycles = store.fetch_confirmed_cycles(datetime(2026, 12, 4, tzinfo=UTC))
    head = calls[0]
    assert head.startswith("captains_daily_briefs?select=brief_date&") and "morning_cycle_id" not in head
    assert "telegram_status=eq.CONFIRMED" in head and "brief_type=eq.morning" in head
    assert [c["cycle"] for c in cycles] == ["2026-12-06", "2026-12-05"]        # one cycle per date, newest first
    assert cycles[0]["rows"] == [{"event_id": "e1"}] and cycles[1]["rows"] == []
    assert all(c["delivered"] is True for c in cycles)
    assert any("brief_id=in.(b6)" in c for c in calls)


def test_invalid_brief_date_is_skipped_not_queried(monkeypatch):
    calls = []
    monkeypatch.setattr(store, "_get_strict", _fake([("captains_daily_briefs", [{"brief_date": "x);drop"}, {"brief_date": None}])], calls))
    assert store.fetch_confirmed_cycles(datetime(2026, 12, 4, tzinfo=UTC)) == []
    assert len(calls) == 1


def test_unreadable_store_fails_closed(monkeypatch):
    def boom(path, timeout=10):
        raise OSError("refused")
    monkeypatch.setattr(store, "_get_strict", boom)
    try:
        store.fetch_confirmed_cycles(datetime(2026, 12, 4, tzinfo=UTC))
    except OSError:
        return
    raise AssertionError("an unreadable delivery record must not read as 'nothing delivered'")
