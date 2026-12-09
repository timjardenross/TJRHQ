"""
Content Intelligence Service (USS-TJR-MSN-0202)

Interpretation layer over existing intelligence and communications architecture.
Asks: "Given what we collected today, what should the Captain write about?"

This module:
  1. Reads recent intelligence_events from Supabase (already collected by ORI pipeline)
  2. Scores each event for content relevance via content_classifier
  3. Ranks with type-adjusted recency decay via content_ranker
  4. Persists content_signals overlay rows (idempotent — safe to re-run)
  5. Returns structured ContentSignalBundle for the portal API

NOT a new ingestion system. No new HTTP calls. Pure interpretation.

Usage:
    from intelligence.content_intelligence_service import ContentIntelligenceService
    svc = ContentIntelligenceService()
    bundle = svc.get_ranked_signals(days=7, limit=10)
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from intelligence import collection_permissions as permissions
from intelligence.classification.content_classifier import (
    ContentScore,
    score_for_content,
)
from intelligence.ranking.content_ranker import rank_batch

log = logging.getLogger(__name__)

# ── Supabase client (mirrors intelligence_store.py pattern) ──────────────────

_SUPABASE_URL = os.getenv("SUPABASE_URL", "")
_SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")


def _headers() -> dict:
    return {
        "apikey": _SUPABASE_KEY,
        "Authorization": f"Bearer {_SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _get(path: str) -> list:
    if not _SUPABASE_URL or not _SUPABASE_KEY:
        log.warning("Supabase not configured — content_intelligence_service returning empty")
        return []
    url = f"{_SUPABASE_URL}/rest/v1/{path}"
    req = urllib.request.Request(url, headers=_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
            return json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001 - generic Supabase GET wrapper — caller sees [] and handles it; already logged
        log.error("Supabase query failed (%s): %s", path, exc)
        return []


def _post(table: str, payload: dict, on_conflict: str | None = None, insert_only: bool = False) -> dict | None:
    """insert_only: INSERT ... ON CONFLICT DO NOTHING. Needs INSERT on the table only (no UPDATE, no DELETE). A row that already
    exists is left as it is: a re-score of an event already scored does not rewrite it. Returns the row, {} for a duplicate
    (written as no-op), None for a failure."""
    if not _SUPABASE_URL or not _SUPABASE_KEY:
        return None
    url = f"{_SUPABASE_URL}/rest/v1/{table}"
    if on_conflict:
        url += f"?on_conflict={urllib.parse.quote(on_conflict)}"
    headers = _headers()
    resolution = "ignore-duplicates" if insert_only else "merge-duplicates"
    headers["Prefer"] = f"return=representation,resolution={resolution}"
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
            result = json.loads(resp.read())
            if insert_only and isinstance(result, list) and not result:
                return {}          # duplicate (ON CONFLICT DO NOTHING): distinct from a failure (None)
            return result[0] if isinstance(result, list) else result
    except Exception as exc:  # noqa: BLE001 - generic Supabase POST wrapper — caller sees None and handles it; already logged
        log.error("Supabase insert failed (%s): %s", table, exc)
        return None


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class ContentSignal:
    """A single ranked content signal for portal display."""
    event_id: str
    raw_title: str
    source_name: str
    canonical_url: str | None
    pillar_key: str
    pillar_name: str
    content_relevance: float
    rank_score: float
    captain_focus: bool
    suggested_angle: str
    collected_at: str
    useful_life_days: int


@dataclass
class PillarSummary:
    pillar_key: str
    pillar_name: str
    signal_count: int
    top_signal_title: str
    avg_relevance: float


@dataclass
class ContentSignalBundle:
    """Full response for the portal Content Signals tab."""
    generated_at: str
    period_days: int
    total_events_evaluated: int
    total_signals_scored: int
    signals: list[ContentSignal]               # top N, sorted by rank_score
    by_pillar: list[PillarSummary]             # grouped by pillar, for the pillar cards
    captain_focus_count: int


# ── Source registry lookup ────────────────────────────────────────────────────

def _load_source_metadata() -> dict[str, dict]:
    """Returns {source_id: {useful_life, category, source_name}} from intelligence_source_registry."""
    rows = _get(
        "intelligence_source_registry"
        "?select=source_id,source_name,useful_life_days,category,terms_reviewed,content_source"
        "&active=eq.true"
    )
    result: dict[str, dict] = {}
    for r in rows:
        life = r.get("useful_life_days")
        result[r["source_id"]] = {
            "useful_life": int(life) if life else 14,
            "category": r.get("category") or "",
            "source_name": r.get("source_name") or "",
        }
    return result


def _load_approved_source_ids() -> set[str]:
    """Returns source_ids where terms_reviewed=true (source governance gate)."""
    rows = _get(
        "intelligence_source_registry"
        "?select=source_id"
        "&active=eq.true"
        "&terms_reviewed=eq.true"
    )
    return {r["source_id"] for r in rows}


def _load_approved_source_ids_strict() -> set[str]:
    """terms_reviewed=true sources. Raises if the list cannot be read: an unreadable governance gate must not open scoring."""
    rows = _get_strict("intelligence_source_registry?select=source_id&active=eq.true&terms_reviewed=eq.true")
    return {str(r["source_id"]) for r in rows if r.get("source_id")}


def _get_strict(path: str) -> list:
    """Like _get, but raises on any failure so a governance read cannot silently return an empty approved list."""
    if not _SUPABASE_URL or not _SUPABASE_KEY:
        raise RuntimeError("content scoring: store not configured")
    req = urllib.request.Request(f"{_SUPABASE_URL}/rest/v1/{path}", headers=_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310 - url from SUPABASE_URL env var (https)
        return json.loads(resp.read())


_EVENT_FETCH_LIMIT = 500
_SOURCE_CHUNK = 50


def _fetch_reviewed_events(since_encoded: str, approved: set[str]) -> list[dict]:
    """Newest unsuppressed events from terms-reviewed sources only. The gate is part of the read (source_id=in.(...)), so the row cap
    applies to reviewed events and cannot be consumed by unreviewed ones. Source ids are fetched in chunks to bound URL length."""
    ids = sorted(approved)
    merged: list[dict] = []
    for i in range(0, len(ids), _SOURCE_CHUNK):
        in_list = ",".join(urllib.parse.quote(x, safe="") for x in ids[i:i + _SOURCE_CHUNK])
        merged.extend(_get(
            f"intelligence_events"
            f"?collected_at=gte.{since_encoded}"
            f"&suppressed=eq.false"
            f"&source_id=in.({in_list})"
            f"&order=collected_at.desc"
            f"&limit={_EVENT_FETCH_LIMIT}"
        ))
    merged.sort(key=lambda e: str(e.get("collected_at") or ""), reverse=True)
    return merged[:_EVENT_FETCH_LIMIT]


def _load_active_mission_keywords() -> list[str]:
    """
    Pulls mission titles and tags from Supabase missions table.
    Returns a flat list of keywords for captain_focus scoring.
    Falls back to empty list gracefully.
    """
    rows = _get("missions?select=title&status=eq.active&limit=20")
    keywords: list[str] = []
    for r in rows:
        if r.get("title"):
            import re
            words = re.findall(r"\w{4,}", r["title"].lower())
            keywords.extend(words)
    return list(set(keywords))


# ── Core service ──────────────────────────────────────────────────────────────

class ContentIntelligenceService:
    """
    Scores recent intelligence_events for content relevance and
    returns a ranked ContentSignalBundle for the portal.

    All Supabase calls are non-blocking — if the DB is unavailable,
    returns an empty bundle rather than raising.
    """

    def __init__(self) -> None:
        self.last_counts: dict = {"written": 0, "already_present": 0, "failed": 0}

    def score_and_persist(self, days: int = 7, apply: bool = True) -> int:
        """
        Score recent intelligence_events from terms-reviewed sources and persist content_signals overlay rows.
        Insert-only and idempotent: an existing event_id_text row is left as it is (ON CONFLICT DO NOTHING).
        apply=False scores and counts but sends nothing (dry run).

        Returns count of signals written. Full counts are in self.last_counts.
        """
        self.last_counts = {"written": 0, "already_present": 0, "failed": 0}
        since = urllib.parse.quote((datetime.now(timezone.utc) - timedelta(days=days)).isoformat())
        # Publisher and processing permission first: only sources whose terms are reviewed are scored, and the gate is applied in the
        # read itself. An unreadable governance list stops scoring (fail closed); nothing is implicitly authorised.
        approved_sources = _load_approved_source_ids_strict()
        if not approved_sources:
            log.info("content_intelligence_service: no terms-reviewed sources; nothing scored")
            return 0
        events = _fetch_reviewed_events(since, approved_sources)
        if not events:
            log.info("content_intelligence_service: no events from terms-reviewed sources for last %d days", days)
            return 0

        source_meta = _load_source_metadata()
        mission_keywords = _load_active_mission_keywords()

        ori_rank_map: dict[str, float] = {}
        scoreable: list[ContentScore] = []

        for event in events:
            source_id = event.get("source_id", "")
            meta = source_meta.get(source_id, {})
            useful_life = meta.get("useful_life", 14)
            source_category = meta.get("category", "")
            # intelligence_events has no source_name column — inject from registry
            if not event.get("source_name") and meta.get("source_name"):
                event = {**event, "source_name": meta["source_name"]}
            result = score_for_content(event, mission_keywords, useful_life, source_category=source_category)
            if result is not None:
                scoreable.append(result)
                ori_rank_map[result.event_id_text] = float(event.get("rank_score") or 0.0)

        if not scoreable:
            return 0

        ranked = rank_batch(scoreable, ori_rank_map)
        written = duplicate = failed = 0
        for cs, rs in ranked:
            row = {
                "event_id": cs.event_id_text,  # actual intelligence_events.event_id (cast to uuid by PG)
                "event_id_text": cs.event_id_text,
                "source_name": cs.source_name,
                "pillar_key": cs.pillar_key,
                "pillar_name": cs.pillar_name,
                "content_relevance": cs.content_relevance,
                "captain_focus": cs.captain_focus,
                "rank_score": rs,
                "suggested_angle": cs.suggested_angle,
                "raw_title": cs.raw_title or None,
                "raw_summary": cs.raw_summary or None,
                "canonical_url": cs.canonical_url or None,
                "collected_at": cs.collected_at or None,
            }
            if not apply:
                written += 1          # dry run: counted as would-write, nothing sent
                continue
            result = _post("content_signals", row, on_conflict="event_id_text", insert_only=True)
            if result is None:
                failed += 1
            elif result:
                written += 1
            else:
                duplicate += 1

        self.last_counts = {"written": written, "already_present": duplicate, "failed": failed}
        summary = (
            f"content_intelligence_service: scored {len(events)} events -> "
            f"{written} written, {duplicate} already present, {failed} failed"
        )
        if failed:
            log.error("%s: CONTENT SCORING WRITES FAILED (check store permissions and router scope)", summary)
        else:
            log.info(summary)
        return written

    def get_ranked_signals(
        self,
        days: int = 7,
        pillar: str | None = None,
        limit: int = 10,
    ) -> ContentSignalBundle:
        """
        Return a ranked ContentSignalBundle for the portal Content Signals tab.

        Joins content_signals with intelligence_events for title/url/source.
        Falls back gracefully if DB unavailable.
        """
        since = urllib.parse.quote((datetime.now(timezone.utc) - timedelta(days=days)).isoformat())

        # Build filter
        filters = (
            f"scored_at=gte.{since}"
            f"&suppressed=eq.false"
            f"&order=rank_score.desc"
            f"&limit={limit * 3}"  # fetch extra for pillar filtering
        )
        if pillar:
            encoded_pillar = urllib.parse.quote(pillar)
            filters += f"&pillar_key=eq.{encoded_pillar}"

        signal_rows = permissions.mask_rows(_get(f"content_signals?{filters}"))

        if not signal_rows:
            return ContentSignalBundle(
                generated_at=datetime.now(timezone.utc).isoformat(),
                period_days=days,
                total_events_evaluated=0,
                total_signals_scored=0,
                signals=[],
                by_pillar=[],
                captain_focus_count=0,
            )

        # Fetch corresponding intelligence_events for title/summary/url
        event_ids = [r["event_id_text"] for r in signal_rows if r.get("event_id_text")]
        event_map: dict[str, dict] = {}
        if event_ids:
            # Supabase IN filter with text array
            id_list = ",".join(event_ids)
            events = _get(
                f"intelligence_events"
                f"?event_id=in.({id_list})"
                f"&select=event_id,source_id,raw_title,raw_summary,canonical_url,collected_at"
            )
            for e in permissions.mask_rows(events):
                event_map[e["event_id"]] = e

        # Total events evaluated this period (for the summary header)
        total_rows = _get(
            f"intelligence_events"
            f"?collected_at=gte.{since}"
            f"&suppressed=eq.false"
            f"&select=event_id"
            f"&limit=1000"
        )  # since is already URL-encoded
        total_evaluated = len(total_rows)

        # Build signal objects — prefer live join data, fall back to stored copies
        signals: list[ContentSignal] = []
        for r in signal_rows:
            eid = r.get("event_id_text", "")
            ev = event_map.get(eid, {})
            signals.append(ContentSignal(
                event_id=eid,
                raw_title=ev.get("raw_title") or r.get("raw_title") or "(no title)",
                source_name=r.get("source_name", ""),
                canonical_url=ev.get("canonical_url") or r.get("canonical_url"),
                pillar_key=r.get("pillar_key", ""),
                pillar_name=r.get("pillar_name", ""),
                content_relevance=float(r.get("content_relevance") or 0.0),
                rank_score=float(r.get("rank_score") or 0.0),
                captain_focus=bool(r.get("captain_focus", False)),
                suggested_angle=r.get("suggested_angle", ""),
                collected_at=ev.get("collected_at") or r.get("collected_at") or r.get("scored_at", ""),
                useful_life_days=14,
            ))

        signals = signals[:limit]

        # Build pillar summary
        by_pillar = _summarise_by_pillar(signal_rows, event_map)

        return ContentSignalBundle(
            generated_at=datetime.now(timezone.utc).isoformat(),
            period_days=days,
            total_events_evaluated=total_evaluated,
            total_signals_scored=len(signal_rows),
            signals=signals,
            by_pillar=by_pillar,
            captain_focus_count=sum(1 for s in signals if s.captain_focus),
        )


def _summarise_by_pillar(
    signal_rows: list[dict],
    event_map: dict[str, dict],
) -> list[PillarSummary]:
    pillar_groups: dict[str, list[dict]] = {}
    for r in signal_rows:
        pk = r.get("pillar_key", "unknown")
        pillar_groups.setdefault(pk, []).append(r)

    summaries: list[PillarSummary] = []
    for pk, rows in pillar_groups.items():
        top = max(rows, key=lambda r: float(r.get("rank_score") or 0.0))
        top_ev = event_map.get(top.get("event_id_text", ""), {})
        summaries.append(PillarSummary(
            pillar_key=pk,
            pillar_name=rows[0].get("pillar_name", pk),
            signal_count=len(rows),
            top_signal_title=top_ev.get("raw_title") or top.get("raw_title") or top.get("event_id_text", "") or "",
            avg_relevance=round(
                sum(float(r.get("content_relevance") or 0.0) for r in rows) / len(rows), 3
            ),
        ))

    summaries.sort(key=lambda s: s.signal_count, reverse=True)
    return summaries
