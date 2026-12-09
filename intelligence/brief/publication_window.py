"""Morning selection wired to the persisted store (behind BRIEF_PUBLICATION_SELECTION_V2, default OFF).

The brief used to choose from events that were not yet stored. Persisted rows are now the candidate set, and publication state
decides what the reader has already received. Pure core: publication_selection.select_for_publication. This module only adapts
store rows and delivery state to that core, so the store functions can be faked in tests.

Publication state (per morning cycle): a cycle counts as delivered only when its Captain's brief row has telegram_status
CONFIRMED. Events linked to an intelligence brief whose cycle was not confirmed are NOT treated as communicated.
"""
from __future__ import annotations

import dataclasses
import logging
import os

from intelligence.brief.publication_selection import (
    delivered_history,
    select_for_publication,
)
from intelligence.models import RankedEvent

log = logging.getLogger(__name__)

FLAG = "BRIEF_PUBLICATION_SELECTION_V2"
CONFIRMED = "CONFIRMED"


def enabled() -> bool:
    return os.getenv(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def identity_of(row: dict) -> str:
    """A stored item's identity: its source and address (or title when it has none). Revisions share it."""
    address = (row.get("canonical_url") or "").strip().lower()
    if address:
        return f"{row.get('source_id')}|{address}"
    return f"{row.get('source_id')}|t|{' '.join((row.get('raw_title') or '').casefold().split())}"


def to_selection_candidates(rows: list[dict]) -> list[dict]:
    """Store rows -> selection candidates. Revision numbers follow collected_at order within an identity."""
    ordered = sorted(rows, key=lambda r: str(r.get("collected_at") or ""))
    counter: dict[str, int] = {}
    out = []
    for r in ordered:
        key = identity_of(r)
        counter[key] = counter.get(key, 0) + 1
        out.append({
            "event_id": str(r["event_id"]),
            "identity": key,
            "revision": counter[key],
            "rank_score": float(r.get("rank_score") or 0.0),
            "suppressed": bool(r.get("suppressed")),
            # a further version that changes consequence (escalation, status or retained change) is consequential
            "consequential": bool(r.get("retained_change")) or str(r.get("disposition") or "").upper() == "ESCALATE",
            "collected_at": str(r.get("collected_at") or ""),
        })
    return out


_FIELDS = {f.name for f in dataclasses.fields(RankedEvent)}


def to_ranked(row: dict) -> RankedEvent:
    """A stored row as a RankedEvent, for the existing brief rendering. Missing fields get neutral defaults."""
    values = {}
    for f in dataclasses.fields(RankedEvent):
        if f.name in row and row[f.name] is not None:
            values[f.name] = row[f.name]
    defaults = {"source_priority": 0, "source_confidence_weight": 0.0, "source_category": "", "raw_title": "", "raw_summary": "",
                "canonical_url": None, "published_at": None, "collected_at": None, "dedup_hash": "", "event_type": "",
                "geography": "", "sector": "", "operational_relevance": 0.0, "customer_impact": 0.0, "banking_relevance": 0.0,
                "cps230_relevance": 0.0, "dependency_risk": 0.0, "confidence": 0.0}
    for name, value in defaults.items():
        values.setdefault(name, value)
    values["event_id"] = str(row["event_id"])
    values["source_id"] = str(row.get("source_id") or "")
    values["source_name"] = str(row.get("source_name") or row.get("source_id") or "")
    values["rank_score"] = float(row.get("rank_score") or 0.0)
    return RankedEvent(**{k: v for k, v in values.items() if k in _FIELDS})


def select_top(store, period_start, limit: int, *, window_rows=None, briefs=None):
    """Return (chosen RankedEvent list, selection, unlinked event ids). window_rows/briefs may be passed by tests; else read from store."""
    rows = window_rows if window_rows is not None else store.fetch_window_events(period_start)
    cycles = briefs if briefs is not None else store.fetch_confirmed_cycles(period_start)
    # Revisions are numbered once over every known version (delivered rows and window rows together). Numbering each set on its own
    # made a story's first version in today's window "revision 1" again, so a consequential update to yesterday's delivered story
    # read as "already delivered" and was dropped.
    known = {}
    for c in cycles:
        for r in c.get("rows") or []:
            known.setdefault(str(r["event_id"]), r)
    for r in rows:
        known.setdefault(str(r["event_id"]), r)
    numbered = {e["event_id"]: e for e in to_selection_candidates(list(known.values()))}
    # each confirmed cycle carries the rows that were linked to it: their identities and revisions are what the reader received
    history = delivered_history([{"delivered": c.get("delivered") is True,
                                  "items": [numbered[str(r["event_id"])] for r in c.get("rows") or []]} for c in cycles])
    selection = select_for_publication([numbered[str(r["event_id"])] for r in rows], history)
    by_id = {str(r["event_id"]): r for r in rows}
    picked = [by_id[e["event_id"]] for e in selection.included[:limit] if e["event_id"] in by_id]
    chosen = [to_ranked(r) for r in picked]
    # only rows not yet linked to any brief are linked now: re-linking would erase which brief the reader already received
    unlinked = [str(r["event_id"]) for r in picked if not r.get("brief_id")]
    log.info("publication selection: window=%d delivered_cycles=%d included=%d excluded=%d",
             len(rows), len(cycles), len(selection.included), len(selection.excluded))
    return chosen, selection, unlinked


EVENING_REASSESS_DELTA = 10.0


def _reader_key(row: dict) -> str:
    address = (row.get("canonical_url") or "").strip().lower()
    return address or "t|" + " ".join((row.get("raw_title") or row.get("title") or "").casefold().split())


def _new_evidence(signal: dict, morning: dict) -> bool:
    """Consequential new evidence, regardless of score: a later stored version whose content differs from the morning one."""
    later = str(signal.get("collected_at") or "") > str(morning.get("collected_at") or "") and bool(morning.get("collected_at"))
    changed = (signal.get("raw_summary") or "").strip() != (morning.get("raw_summary") or "").strip()
    return later and changed


def evening_filter(signals: list[dict], morning_rows: list[dict], reassess_delta: float = EVENING_REASSESS_DELTA):
    """Evening publication state: drop what the morning edition already carried unless something legitimately changed.

    Kept: items the morning did not carry; items with consequential new evidence (a later version with changed content, whatever
    its score); items whose score rose by at least reassess_delta (analytical reassessment, never the sole test); items newly ESCALATE. Dropped: unchanged repeats of morning content. Returns (kept, dropped_reasons).
    Fail-open is the caller's decision (if the morning state cannot be read, the caller keeps every signal and says so).
    """
    morning: dict[str, dict] = {}
    for r in morning_rows:
        key = _reader_key(r)
        cur = morning.get(key)
        if cur is None or float(r.get("rank_score") or 0) > float(cur.get("rank_score") or 0):
            morning[key] = r
    kept, dropped = [], []
    for s in signals:
        key = _reader_key(s)
        m = morning.get(key)
        if m is None:
            kept.append(dict(s, evening_reason="new since morning"))
        elif _new_evidence(s, m):
            kept.append(dict(s, evening_reason="new evidence since morning"))
        elif float(s.get("rank_score") or 0) - float(m.get("rank_score") or 0) >= reassess_delta:
            kept.append(dict(s, evening_reason="reassessed since morning"))
        elif str(s.get("disposition") or "").upper() == "ESCALATE" and str(m.get("disposition") or "").upper() != "ESCALATE":
            kept.append(dict(s, evening_reason="escalated since morning"))
        else:
            dropped.append((key, "in morning edition, unchanged"))
    return kept, dropped
