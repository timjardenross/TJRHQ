"""The weekly technology summary leaves out sources without permission from its list, its counts and its summary input. Made-up rows."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from intelligence import captains_brief as cb
from intelligence import collection_permissions as permissions

NOW = datetime.now(timezone.utc).isoformat()
REGISTRY = [SimpleNamespace(source_id="id-a", source_name="Made-up Wire", url=None, rss_url=None, api_endpoint=None),
            SimpleNamespace(source_id="id-b", source_name="Open Source", url=None, rss_url=None, api_endpoint=None)]


def row(n, source_id, name):
    return {"event_id": f"e{n}", "source_id": source_id, "raw_title": name, "rank_score": 90 - n, "collected_at": NOW,
            "published_at": NOW, "canonical_url": f"https://publisher.example/{n}", "osint_confidence_level": "HIGH",
            "intelligence_source_registry": {"source_name": name}}


ROWS = [row(1, "id-a", "Made-up Wire"), row(2, "id-b", "Open Source")]


@pytest.fixture(params=["Made-up Wire", "id-a", None])
def setting(request, monkeypatch):
    monkeypatch.setattr(permissions, "_registry", lambda: REGISTRY)
    if request.param:
        monkeypatch.setenv(permissions.ENV, request.param)
    else:
        monkeypatch.delenv(permissions.ENV, raising=False)
    permissions.forget_registry()
    yield ["Open Source"] if request.param else ["Made-up Wire", "Open Source"]
    permissions.forget_registry()


@pytest.mark.parametrize("complete", [True, False])
def test_the_weekly_technology_rows(setting, complete, monkeypatch):
    asked = []

    def read_all(_get, table, query, **_k):
        asked.append(query)
        return cb.paged_read.PagedRead([dict(r) for r in ROWS], complete=complete, reason="" if complete else "made up")

    monkeypatch.setattr(cb.paged_read, "read_all", read_all)
    rows = cb._get_weekly_tech_signals()
    assert [r["raw_title"] for r in rows] == setting
    assert (rows.complete, rows.reason) == (complete, "" if complete else "made up")
    assert "select=event_id,source_id," in asked[0]
    block = "\n".join(cb._format_weekly_osint_block("TECH OSINT", "x", rows, "osint_confidence_level", "raw_title"))
    assert ("Made-up Wire" in block) is ("Made-up Wire" in setting)


def _alerts(*ids):
    return [{"created_at": NOW, "outcome": "sent", "details": {"event_id": i, "event_title": f"headline {i}"}} for i in ids]


def test_the_weekly_outage_alert_titles_follow_the_same_exclusions(setting, monkeypatch):
    monkeypatch.setattr(cb, "_sb_get", lambda *_a: _alerts("e1", "e2", "e9", None))
    monkeypatch.setattr(cb, "_sb_request", lambda _t, _q: [dict(r) for r in ROWS])
    got = [a["details"]["event_id"] for a in cb._get_weekly_outage_alerts()]
    restricted = setting == ["Open Source"]
    assert got == (["e2"] if restricted else ["e1", "e2", "e9", None])
    block = "\n".join(cb._format_weekly_outage_alerts_block(cb._get_weekly_outage_alerts()))
    assert ("headline e1" in block) is not restricted


def test_alerts_are_left_out_when_their_source_cannot_be_read(setting, monkeypatch):
    def down(*_a):
        raise OSError("down")

    monkeypatch.setattr(cb, "_sb_get", lambda *_a: _alerts("e2"))
    monkeypatch.setattr(cb, "_sb_request", down)
    assert len(cb._get_weekly_outage_alerts()) == (0 if setting == ["Open Source"] else 1)
