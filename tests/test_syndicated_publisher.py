"""A bar on a publisher follows its content into other feeds, on source, link and attribution evidence only. SYNTHETIC; no network."""
from types import SimpleNamespace

import pytest

from intelligence import collection_permissions as permissions
from intelligence.ingestion import collection_engine
from intelligence.persistence import intelligence_store as store

REGISTRY = [SimpleNamespace(source_id="g", source_name="Guardian Australia", url=None, rss_url=None, api_endpoint=None),
            SimpleNamespace(source_id="n", source_name="Google News - Synthetic", url=None, rss_url=None, api_endpoint=None),
            SimpleNamespace(source_id="w", source_name="Synthetic Wire", url=None, rss_url=None, api_endpoint=None)]
AGG = "https://news.google.com/rss/articles/x"
WIRE = "https://wire.example/a"


def row(title, url=AGG, source="n", summary="", **more):
    return {"source_id": source, "raw_title": title, "raw_summary": summary, "canonical_url": url, **more}


SYNDICATED = [row("Synthetic outage - The Guardian"), row("Synthetic outage | Guardian Australia"), row("Synthetic outage - theguardian.com"),
              row("Synthetic outage (The Guardian)", WIRE, "w"), row("Anything", "https://www.theguardian.com/y", "w"),
              row("Anything", WIRE, "w", "This article originally appeared in the Guardian."), row("Anything", publisher_domain="theguardian.com")]
UNRESOLVED = [row("What the Guardian found"), row("Thread", WIRE, "w", "read it at https://www.theguardian.com/y"), row("The Guardian on the outage", "")]
KEPT = [row("Minister tells the Guardian a review is under way", WIRE, "w"),        # another outlet naming the publisher
        row("Court rules against the Guardian - Synthetic Wire"),                    # an aggregator item attributed to someone else
        row("Outage inquiry opens", WIRE, "w", "The Guardian first raised questions."),
        row("Guardian angel app fails - Synthetic Wire"), row("Outage - Trinidad Guardian"), row("Port named as guardian", WIRE, "w"),
        row("Regulator statement on outage", WIRE, "w", "The outage began before dawn and spread across three exchanges within an hour.")]


@pytest.fixture
def listed(monkeypatch):
    def use(value):
        monkeypatch.setattr(permissions, "_registry", lambda: REGISTRY)
        monkeypatch.setenv(permissions.ENV, value)
        permissions.forget_registry()
    yield use
    permissions.forget_registry()


@pytest.mark.parametrize("barred", SYNDICATED + UNRESOLVED)
def test_the_publishers_content_in_another_feed_is_left_out_and_not_collected(listed, barred):
    listed("Guardian Australia")
    assert permissions.mask_rows([dict(barred)]) == []
    assert permissions.withheld(SimpleNamespace(**barred, provenance=None))


@pytest.mark.parametrize("kept", KEPT)
def test_independent_reporting_and_references_stay(listed, kept):
    listed("Guardian Australia")
    assert [r["raw_title"] for r in permissions.mask_rows([dict(kept)])] == [kept["raw_title"]]
    assert not permissions.withheld(SimpleNamespace(**kept, provenance=None))


@pytest.mark.parametrize("value", ["Guardian Australia=metadata+ai", "Guardian Australia=full"])
def test_an_explicit_grant_for_the_publisher_lets_its_content_through(listed, value):
    listed(value)
    assert not permissions.withheld(dict(SYNDICATED[0]))
    assert len(permissions.mask_rows([dict(SYNDICATED[0])])) == 1


@pytest.mark.parametrize("value", ["Guardian Australia=metadata", "Synthetic Wire", ""])
def test_no_grant_for_the_publisher_fails_closed(listed, value):
    # Previously an unset setting (or one naming other sources) left the bar inert: the publisher's content passed.
    listed(value)
    assert permissions.withheld(dict(SYNDICATED[0]))
    assert permissions.mask_rows([dict(SYNDICATED[0])]) == []


def test_the_original_row_is_not_altered(listed):
    listed("Guardian Australia")
    original = dict(SYNDICATED[0])
    permissions.mask_rows([original])
    assert original == SYNDICATED[0]


def test_the_collection_run_drops_it_and_the_store_refuses_it(listed, monkeypatch):
    listed("Guardian Australia")
    items = [SimpleNamespace(source_id="n", source_name="Google News - Synthetic", raw_title=t, raw_summary=None, canonical_url=AGG, provenance=None)
             for t in ("Synthetic outage - The Guardian", "Synthetic outage - Synthetic Wire")]
    source = SimpleNamespace(source_id="n", source_name="Google News - Synthetic", source_type="rss")
    health = SimpleNamespace(status="ok")

    class Feed:
        def __init__(self, _source):
            pass

        def run(self):
            return list(items), health

    monkeypatch.setitem(collection_engine._ADAPTER_MAP, "rss", Feed)
    monkeypatch.setattr(store, "save_source_health_batch", lambda *_: None)
    monkeypatch.setattr(permissions, "restrict", lambda item: item)
    monkeypatch.setattr("core.platform.event_bus.publish_event", lambda *a, **k: None)
    monkeypatch.setenv("INTELLIGENCE_PAUSED_SOURCES", "")
    collected, _ = collection_engine.collect_all([source])
    assert [i.raw_title for i in collected] == ["Synthetic outage - Synthetic Wire"]
    assert permissions.withheld(items[0]) and not permissions.withheld(items[1])
