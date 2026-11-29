"""Capture integrity together with metadata-only collection: comparison and readers for a restricted source. SYNTHETIC; no network."""
import pytest

from intelligence import brief_evidence as be
from intelligence import collection_permissions as perm
from tests.test_intelligence_evidence_loss import (  # noqa: F401 - db is a fixture
    DAY1,
    _collect,
    _item,
    db,
)
from tests.test_metadata_only_collection import ENV, source

URL = "https://status.publisher.example/incidents/1"


def restrict_all_items(monkeypatch, item):
    monkeypatch.setattr(perm, "_registry", lambda: [source(item.source_name, source_id=item.source_id)])
    perm.forget_registry()
    monkeypatch.setenv(ENV, f"{item.source_name}=metadata+ai")


def polled(title, text, **kw):
    """The item as the adapter hands it on: restricted sources carry no text and a bounded title."""
    return perm.restrict(_item(title, text, URL, **kw))


@pytest.fixture(autouse=True)
def forgotten():
    yield
    perm.forget_registry()


@pytest.mark.parametrize("title", ["Mobile outage", "Mobile outage " + "very " * 80 + "long"])
def test_an_item_stored_with_text_is_not_a_change_once_its_source_is_restricted(db, monkeypatch, title):  # noqa: F811
    first = _item(title, "We are investigating.", URL)
    _collect(first)
    restrict_all_items(monkeypatch, first)
    assert _collect(polled(title, "We are investigating.")) == []
    assert _collect(polled(title, "Resolved.")) == []
    assert len(db.tables["intelligence_events"]) == 1


def test_a_changed_headline_from_a_restricted_source_is_kept_without_text(db, monkeypatch):  # noqa: F811
    first = _item("Mobile outage", "We are investigating.", "https://status.publisher.example/incidents/2")
    _collect(first)
    restrict_all_items(monkeypatch, first)
    changed = perm.restrict(_item("Mobile outage resolved", "All clear.", "https://status.publisher.example/incidents/2"))
    assert len(_collect(changed)) == 1
    assert _collect(changed) == []
    assert [r["raw_summary"] for r in db.tables["intelligence_events"]] == ["We are investigating.", None]


def test_readers_mask_then_show_one_version(monkeypatch):
    monkeypatch.setattr(perm, "_registry", lambda: [source("Example Wire")])
    perm.forget_registry()
    monkeypatch.setenv(ENV, "Example Wire=metadata+ai")

    def row(n, text, hour):
        return {"event_id": f"e{n}", "source_id": "src-1", "raw_title": "Harbour Bank outage", "raw_summary": text, "canonical_url": URL,
                "collected_at": f"2026-11-29T0{hour}:00:00+00:00", "published_at": None, "geography": "Australia",
                "intelligence_source_registry": {"source_name": "Example Wire"}}

    table = [row(2, "RESTRICTED later", 2), row(1, "RESTRICTED first", 1)]
    get = lambda _t, q="": [dict(r) for r in table] if "canonical_url=in." not in q and ("offset" not in q or "offset=0" in q) else []
    shown = be.load_events(get, hours=24, now=DAY1.replace(year=2026, month=11, day=29, hour=3))
    assert [(e["id"], e["summary"]) for e in shown] == [("e1", "")]
