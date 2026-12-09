"""Publication selection: which persisted intelligence a brief should carry.

Separate from collection deduplication. Collection dedup decides what is new to the STORE (and is unchanged). This module decides
what is NEW TO THE READER, from the authoritative persisted event rows in the brief window.

Inputs are plain dicts so the rules can be tested without the store:
  event:    event_id, identity (source + address/title identity key), revision (int, higher = later version of the identity),
            rank_score (0-100), suppressed (bool), consequential (bool: escalation, status or consequence change for this identity),
            collected_at (ISO str)
  history:  {identity: {"last_delivered_revision": int | None}} from briefs whose DELIVERY succeeded only. A brief whose delivery
            failed is not in history, so its events are not treated as communicated.

Rules, in order (first match decides; each excluded event carries its reason):
  1. suppressed                                  -> excluded: suppressed
  2. rank_score < MIN_RANK                        -> excluded: below significance
  3. only the latest revision per identity is considered (duplicate versions are one item)
  4. no delivered history for the identity       -> included: unbriefed (also covers late arrivals inside the window)
  5. latest revision is newer than the delivered one:
       consequential                             -> included: consequential update
       otherwise                                 -> excluded: repeat of delivered content
  6. latest revision already delivered (not newer) -> excluded: already delivered (unless consequential, which is rule 5 only)
Selected events are ordered by rank_score, then collected_at, and capped by the caller.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MIN_RANK = 40.0          # significance floor; below this an event is not briefed whatever its history


@dataclass
class Selection:
    included: list[dict] = field(default_factory=list)
    excluded: list[tuple[str, str]] = field(default_factory=list)     # (event_id, reason)


def _latest_per_identity(events: list[dict]) -> tuple[dict[str, dict], list[tuple[str, str]]]:
    latest: dict[str, dict] = {}
    dropped: list[tuple[str, str]] = []
    for e in events:
        key = e["identity"]
        cur = latest.get(key)
        if cur is None or (e.get("revision") or 0) > (cur.get("revision") or 0) or (
                (e.get("revision") or 0) == (cur.get("revision") or 0) and str(e.get("collected_at")) > str(cur.get("collected_at"))):
            if cur is not None:
                dropped.append((cur["event_id"], "superseded by a later version in the window"))
            latest[key] = e
        else:
            dropped.append((e["event_id"], "superseded by a later version in the window"))
    return latest, dropped


def select_for_publication(events: list[dict], history: dict[str, dict] | None = None,
                           min_rank: float = MIN_RANK) -> Selection:
    history = history or {}
    out = Selection()
    eligible = []
    for e in events:
        if e.get("suppressed"):
            out.excluded.append((e["event_id"], "suppressed"))
        elif float(e.get("rank_score") or 0.0) < min_rank:
            out.excluded.append((e["event_id"], "below significance"))
        else:
            eligible.append(e)
    latest, dropped = _latest_per_identity(eligible)
    out.excluded.extend(dropped)
    for e in latest.values():
        delivered = (history.get(e["identity"]) or {}).get("last_delivered_revision")
        rev = e.get("revision") or 0
        if delivered is None:
            out.included.append(dict(e, reason="unbriefed"))
        elif rev > delivered:
            if e.get("consequential"):
                out.included.append(dict(e, reason="consequential update"))
            else:
                out.excluded.append((e["event_id"], "repeat of delivered content"))
        else:
            out.excluded.append((e["event_id"], "already delivered"))
    out.included.sort(key=lambda x: (-float(x.get("rank_score") or 0.0), str(x.get("collected_at"))))
    return out


def delivered_history(briefs: list[dict]) -> dict[str, dict]:
    """Build history from briefs with delivered=True only. A failed or unconfirmed delivery contributes nothing."""
    history: dict[str, dict] = {}
    for b in briefs:
        if b.get("delivered") is not True:
            continue
        for item in b.get("items", []):
            cur = history.setdefault(item["identity"], {"last_delivered_revision": None})
            rev = item.get("revision") or 0
            if cur["last_delivered_revision"] is None or rev > cur["last_delivered_revision"]:
                cur["last_delivered_revision"] = rev
    return history
