"""One source's bad item does not stop other sources' reporting being processed. Made-up items; no database or network."""
import urllib.error
from datetime import datetime, timezone

import pytest

from intelligence.ingestion.collection_engine import process_collected
from intelligence.models import IntelligenceItem

NOW = datetime.now(timezone.utc)


def item(source, n):
    return IntelligenceItem(source_id=source, source_name=source, source_priority=2, source_confidence_weight=0.9,
                            source_category="regulatory", raw_title=f"Made-up payment system outage notice {source} {n}", collected_at=NOW,
                            published_at=NOW, canonical_url=f"https://example.invalid/{source}/{n}")


class Store:
    def __init__(self, bad=()):
        self.bad, self.calls = set(bad), 0

    def dedup_in_run(self, events):
        return events

    def filter_unpersisted_events(self, events):
        self.calls += 1
        if self.bad & {e.source_name for e in events}:
            raise TypeError("made-up bad row")
        return events


ITEMS = [item("Good A", 1), item("Bad", 1), item("Good B", 1), item("Good A", 2)]


def test_a_healthy_run_is_processed_once_as_a_whole():
    store = Store()
    classified, ranked = process_collected(ITEMS, store, NOW)
    assert (store.calls, len(classified), len(ranked)) == (1, 4, 4)


def test_only_the_failing_source_is_left_out_and_it_is_named(caplog):
    classified, ranked = process_collected(ITEMS, Store({"Bad"}), NOW)
    assert sorted(e.source_name for e in ranked) == ["Good A", "Good A", "Good B"] and len(classified) == 3
    assert "Source left out of this run: Bad" in caplog.text
    assert [e.rank_score for e in ranked] == sorted((e.rank_score for e in ranked), reverse=True)


def test_when_every_source_fails_the_error_is_raised_after_trying_each():
    names = [f"S{i}" for i in range(9)]
    store = Store(names)
    with pytest.raises(TypeError):
        process_collected([item(n, 1) for n in names], store, NOW)
    assert store.calls == 10                     # the whole run, then every source
    with pytest.raises(TypeError):
        process_collected([item("Bad", 1)], Store({"Bad"}), NOW)


@pytest.mark.parametrize("healthy_first", [True, False])
def test_a_healthy_source_survives_many_failing_ones_in_any_order(healthy_first):
    bad = [f"Bad{i}" for i in range(7)]
    names = ["Healthy", *bad] if healthy_first else [*bad, "Healthy"]
    _, ranked = process_collected([item(n, 1) for n in names], Store(bad), NOW)
    assert [e.source_name for e in ranked] == ["Healthy"]


@pytest.mark.parametrize("fault", [TimeoutError("made up"), ConnectionError("made up"), urllib.error.URLError("made up")])
def test_a_lost_connection_is_raised_at_once(fault):
    class Down(Store):
        def filter_unpersisted_events(self, events):
            self.calls += 1
            raise fault

    store = Down()
    with pytest.raises(type(fault)):
        process_collected(ITEMS, store, NOW)
    assert store.calls == 1


def test_an_item_that_cannot_be_classified_costs_only_its_source():
    from intelligence.classification.classifier import classify

    def strict(i):
        if i.source_name == "Bad":
            raise ValueError("made-up unreadable item")
        return classify(i)

    _, ranked = process_collected(ITEMS, Store(), NOW, classify=strict)
    assert {e.source_name for e in ranked} == {"Good A", "Good B"}
