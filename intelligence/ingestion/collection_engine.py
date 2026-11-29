"""
Collection engine — orchestrates all source adapters in parallel.
Dispatches each source to the correct adapter based on source_type.
Returns all items and health records.
"""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from intelligence import collection_permissions as permissions
from intelligence import config
from intelligence.ingestion.api_adapter import APIAdapter
from intelligence.ingestion.browser_adapter import BrowserAdapter
from intelligence.ingestion.changedetection_adapter import ChangeDetectionAdapter
from intelligence.ingestion.downdetector_adapter import DowndetectorAdapter
from intelligence.ingestion.github_markdown_adapter import GitHubMarkdownAdapter
from intelligence.ingestion.rss_adapter import RSSAdapter
from intelligence.ingestion.scrape_adapter import ScrapeAdapter
from intelligence.ingestion.uptime_kuma_adapter import UptimeKumaAdapter
from intelligence.models import IntelligenceItem, SourceHealth, SourceRecord
from intelligence.persistence import intelligence_store as store

log = logging.getLogger(__name__)

_ADAPTER_MAP = {
    "rss":             RSSAdapter,
    "api":             APIAdapter,
    "scrape":          ScrapeAdapter,
    "github_markdown": GitHubMarkdownAdapter,
    # 2026-08-10: Downdetector Australia — crowdsourced report-volume outage
    # signal. Genuinely distinct collection mechanism from the other four
    # (HTML fetch + a purpose-built status/report-count regex extractor with
    # its own two-layer gate, not a JSON API and not generic article-list
    # scraping) — see intelligence/ingestion/downdetector_adapter.py.
    "downdetector":    DowndetectorAdapter,
    # 2026-09-12: sources with no RSS/API and no working plain-HTTP scrape
    # path (JS-rendered, or a server that just times out on urllib) — a
    # headless browser fetch via browser_adapter.py. Only ever selected for
    # a source explicitly registered with source_type="browser"; never a
    # silent second collection path for a source that already has rss/api/
    # scrape working (that would duplicate collection and skew
    # source_fidelity_report()'s signal-to-noise metrics).
    "browser":         BrowserAdapter,
    # 2026-09-12 (USS-TJR-MSN-0366 Stream 6, watchlist execution engine):
    # push-then-drain adapters — the real fetch/probe already happened in a
    # separate, persistent Docker container (deploy/docker-compose.watchlist.yml);
    # collect() only drains the on-disk queue their webhook receivers filled
    # (intelligence/watchlist/webhook_queue.py). Two distinct signal types
    # from two distinct mechanisms: changedetection.io diffs page content,
    # Uptime Kuma directly probes up/down — see each adapter's own
    # docstring for why neither duplicates downdetector_adapter.py's
    # crowdsourced-report-volume signal.
    "changedetection": ChangeDetectionAdapter,
    "uptime_kuma":     UptimeKumaAdapter,
}


def collect_all(
    sources: list[SourceRecord] | None = None,
    max_workers: int = 8,
) -> tuple[list[IntelligenceItem], list[SourceHealth]]:
    """
    Collect from all active sources in parallel.
    Returns (all_items, all_health_records).
    Source failures do not abort other sources.
    """
    if sources is None:
        sources = store.load_source_registry()

    permissions.check_configured(sources)
    paused = config.paused_source_names()
    if paused:
        skipped = [s.source_name for s in sources if s.source_name in paused]
        if skipped:
            log.info("Collection: %d source(s) temporarily paused (INTELLIGENCE_PAUSED_SOURCES): %s", len(skipped), skipped)
            sources = [s for s in sources if s.source_name not in paused]

    if not sources:
        log.warning("No active sources found in registry")
        return [], []

    all_items: list[IntelligenceItem] = []
    all_health: list[SourceHealth] = []

    def _run(source: SourceRecord):
        if permissions.unmatched():                      # a setting that cannot be trusted: no collector runs
            health = SourceHealth(source_id=source.source_id, source_name=source.source_name,
                                  checked_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                                  status="failed", error_message=permissions.refusal(source))
            return [], health
        adapter_cls = _ADAPTER_MAP.get(source.source_type)
        if not adapter_cls:
            # Manual source — skip programmatic collection
            health = SourceHealth(
                source_id=source.source_id,
                source_name=source.source_name,
                checked_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                status="skipped",
                error_message="Manual source type — no programmatic collection",
            )
            return [], health
        adapter = adapter_cls(source)
        return adapter.run()

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run, s): s for s in sources}
        for future in as_completed(futures):
            source = futures[future]
            try:
                items, health = future.result()
                all_items.extend(permissions.restrict(i) for i in items)     # whatever built them
                all_health.append(health)
            except Exception as exc:  # noqa: BLE001 - per-source future-result retrieval inside a ThreadPoolExecutor loop — one bad source must not abort the batch; already logged
                log.error("Unexpected error collecting %s: %s", source.source_name, exc)

    # Persist health records in one write (non-blocking; failures logged inside store)
    store.save_source_health_batch(all_health)

    ok     = sum(1 for h in all_health if h.status == "ok")
    failed = sum(1 for h in all_health if h.status == "failed")
    stale  = sum(1 for h in all_health if h.status in ("stale", "degraded"))
    log.info(
        "Collection complete: %d items from %d sources (%d ok, %d failed, %d degraded)",
        len(all_items), len(all_health), ok, failed, stale,
    )

    # ADR-024 second-pass audit fix: this run's own health summary was never
    # mirrored into the shared Event Bus (core_events), unlike the individual
    # intelligence items it collects (see intelligence_store.py's
    # _mirror_to_event_bus). Best-effort, non-blocking — never affects
    # collection itself, matching that module's existing pattern exactly.
    try:
        from core.platform.event_bus import publish_event
        publish_event(
            "intelligence.collection_run_completed",
            domain="operational-resilience-intelligence",
            source="intelligence:collection_engine",
            metrics={
                "items_collected": len(all_items),
                "sources_ok": ok,
                "sources_failed": failed,
                "sources_degraded": stale,
                "sources_total": len(all_health),
            },
        )
    except Exception as exc:  # noqa: BLE001 - best-effort event-bus publish; a bus outage must never block/fail the actual collection result
        log.debug("[collection_engine] Failed to publish collection_run_completed event: %s", exc)

    return all_items, all_health
