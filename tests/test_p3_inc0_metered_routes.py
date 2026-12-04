"""No metered collection route (Firecrawl, Bright Data) can enter the continuous scheduler (intelligence/ingestion/continuous.py).

Offline: every network client is replaced. A new caller of a metered client, or a metered source that the continuous job would
select, fails here.
"""
import ast
import urllib.request
from pathlib import Path

import pytest

from intelligence import scheduler
from intelligence.ingestion import (
    brightdata_fetch,
    collection_engine,
    continuous,
    firecrawl_client,
    scrape_adapter,
)
from intelligence.models import SourceRecord
from intelligence.persistence import intelligence_store as store

ROOT = Path(__file__).resolve().parents[1]
METERED_CLIENTS = {"firecrawl_client", "brightdata_fetch"}


def source(name, kind="scrape", category="regulatory"):
    return SourceRecord(source_id=name, source_name=name, category=category, priority_rank=3, url="https://example.org/x",
                        source_type=kind, jurisdiction="AU", confidence_weight=0.7, active=True, rss_url="https://example.org/feed")


def registry():
    metered_names = sorted(scheduler._FIRECRAWL_FETCH_SOURCE_NAMES | scrape_adapter._FIRECRAWL_RENDER_SOURCE_NAMES)
    return ([source(n, category="cloud_technology") for n in metered_names]
            + [source("A Downdetector page", kind="downdetector"), source("An ordinary page"), source("An ordinary feed", "rss", "media")])


@pytest.fixture
def spent(monkeypatch):
    calls = []

    def metered(*args, **kwargs):
        calls.append(args)
        raise AssertionError("metered client called")

    def offline(*args, **kwargs):
        raise OSError("offline test")

    for module, name in ((firecrawl_client, "scrape"), (firecrawl_client, "fetch_html"), (firecrawl_client, "fetch_markdown"),
                         (brightdata_fetch, "fetch_html")):
        monkeypatch.setattr(module, name, metered)
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", offline)
    monkeypatch.setattr(store, "save_source_health_batch", lambda health: None)
    monkeypatch.setattr("core.platform.event_bus.publish_event", lambda *a, **k: None)
    return calls


def selected_by_continuous_job(monkeypatch):
    """The sources and save step the real continuous job hands to a tick."""
    seen = {}

    def run_tick(db, sources, save, **kwargs):
        seen.update(sources=sources, save=save)
        return {"due": 0}

    monkeypatch.setattr(store, "load_source_registry", registry)
    monkeypatch.setattr(continuous, "run_tick", run_tick)
    monkeypatch.setattr(scheduler, "_continuous_paused_until", None)
    monkeypatch.setenv("INTELLIGENCE_PAUSED_SOURCES", "none")
    scheduler._continuous_collection_job()
    return seen


def test_no_metered_source_reaches_a_continuous_tick_and_collecting_them_spends_nothing(monkeypatch, spent):
    chosen = selected_by_continuous_job(monkeypatch)["sources"]
    assert sorted(s.source_name for s in chosen) == ["An ordinary feed", "An ordinary page"]
    collection_engine.collect_all(sources=chosen)
    assert spent == []


def test_the_guard_above_is_not_vacuous(spent):
    collection_engine.collect_all(sources=[s for s in registry() if s.source_name == "ASIC News Centre"])
    assert len(spent) == 1


def test_every_render_path_source_is_excluded_from_continuous_collection():
    assert scrape_adapter._FIRECRAWL_RENDER_SOURCE_NAMES <= scheduler._FIRECRAWL_FETCH_SOURCE_NAMES


def test_only_known_modules_import_a_metered_client():
    found = set()
    for path in (ROOT / "intelligence").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names = {a.name for a in node.names} | set((node.module or "").split("."))
            elif isinstance(node, ast.Import):
                names = {part for a in node.names for part in a.name.split(".")}
            else:
                continue
            if names & METERED_CLIENTS and path.stem not in METERED_CLIENTS:
                found.add(path.relative_to(ROOT).as_posix())
    # scrape_adapter: render-path names only (excluded above). publisher_verification: see the save-step test below.
    assert found == {"intelligence/ingestion/scrape_adapter.py", "intelligence/ingestion/publisher_verification.py"}


@pytest.mark.parametrize("flag, expected", [(None, 1), ("1", 0)])
def test_publisher_verification_in_the_continuous_save_step(monkeypatch, spent, flag, expected):
    """Flag off: unchanged (the save step calls it; it is itself off unless INTEL_ORIGINAL_PUBLISHER_VERIFY=1). Flag on: never called."""
    if flag:
        monkeypatch.setenv("PDB_P3_CONTINUOUS_UNMETERED", flag)
    else:
        monkeypatch.delenv("PDB_P3_CONTINUOUS_UNMETERED", raising=False)
    annotated = []
    monkeypatch.setattr(scheduler, "_annotate_publisher_verification", annotated.append)
    monkeypatch.setattr("intelligence.ingestion.phase_a_enrichment.enrich_and_save",
                        lambda ranked, target, **k: {"canonical": 0, "duplicate": 0, "failed": 0})
    selected_by_continuous_job(monkeypatch)["save"]([], store)
    assert len(annotated) == expected
