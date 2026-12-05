"""Read-only resolution of the event citations stored in a brief's ``top_events``.

Briefs written before the stored-key fix (brief_generator.persist_ranked_events) carry the classifier's in-memory ids, which
no row in ``intelligence_events`` has. This module links each such citation to a stored event without rewriting anything: the
original id is kept verbatim, and the link records how it was made. Matching is deliberately narrow and never manufactures a
link: an exact stored id, else one stored event with the same canonical URL (preferring the one the brief itself linked), else
unresolved with a reason. Title-only similarity is not a match. A citation whose publisher content is withheld is marked
``access_restricted`` (permitted provenance, withheld text) rather than dropped.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

METHOD_EVENT_ID = "event_id"
METHOD_BRIEF_LINK_URL = "brief_link_url"
METHOD_URL = "url"
METHOD_UNRESOLVED = "unresolved"


def _norm_url(url: str | None) -> str | None:
    return (url or "").strip() or None


def resolve_citations(
    refs: Iterable[Mapping],
    events: Iterable[Mapping],
    *,
    brief_id: str | None = None,
    restricted_sources: Iterable[str] = (),
) -> list[dict]:
    """Resolve each cited ref against stored events.

    refs: dicts with ``event_id``, ``canonical_url``, ``source_name`` (as written in top_events).
    events: dicts with ``event_id``, ``canonical_url``, ``brief_id`` (the stored event rows).
    Returns one dict per ref, in order: ``ref_event_id`` (the original, unchanged), ``resolved_event_id``, ``method``,
    ``access_restricted`` and ``reason``. Inputs are not mutated.
    """
    by_id: dict[str, Mapping] = {}
    by_url: dict[str, list[Mapping]] = {}
    for ev in events:
        by_id[str(ev["event_id"])] = ev
        url = _norm_url(ev.get("canonical_url"))
        if url:
            by_url.setdefault(url, []).append(ev)
    restricted = {s for s in restricted_sources if s}

    out: list[dict] = []
    for ref in refs:
        ref_id = str(ref.get("event_id") or "")
        url = _norm_url(ref.get("canonical_url"))
        resolved, method, reason = None, METHOD_UNRESOLVED, ""
        if ref_id and ref_id in by_id:
            resolved, method = ref_id, METHOD_EVENT_ID
        elif url and url in by_url:
            candidates = by_url[url]
            linked = [c for c in candidates if brief_id and c.get("brief_id") == brief_id]
            if len(linked) == 1:
                resolved, method = str(linked[0]["event_id"]), METHOD_BRIEF_LINK_URL
            elif len(candidates) == 1:
                resolved, method = str(candidates[0]["event_id"]), METHOD_URL
            else:
                reason = f"ambiguous: {len(candidates)} stored events share the URL"
        elif url:
            reason = "canonical URL not stored"
        else:
            reason = "no canonical URL recorded"
        if method == METHOD_UNRESOLVED and not reason:
            reason = "no stored event matches"
        access_restricted = method == METHOD_UNRESOLVED and bool(ref.get("source_name")) and ref.get("source_name") in restricted
        out.append({
            "ref_event_id": ref.get("event_id"),
            "resolved_event_id": resolved,
            "method": method,
            "access_restricted": access_restricted,
            "reason": reason if method == METHOD_UNRESOLVED else "",
        })
    return out


def summarise(resolutions: Iterable[Mapping]) -> dict:
    """Counts by method plus the restricted and unresolved totals, for the continuity report."""
    rows = list(resolutions)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["method"]] = counts.get(r["method"], 0) + 1
    return {
        "refs": len(rows),
        "by_method": counts,
        "resolved": sum(1 for r in rows if r["method"] != METHOD_UNRESOLVED),
        "access_restricted": sum(1 for r in rows if r["access_restricted"]),
        "unresolved": sum(1 for r in rows if r["method"] == METHOD_UNRESOLVED),
    }
