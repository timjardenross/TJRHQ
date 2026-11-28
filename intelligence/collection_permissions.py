"""Metadata-only collection: title, link, dates and source identity. No summary or body is kept or processed.

Configured like the temporary source pause: INTELLIGENCE_METADATA_ONLY_SOURCES="Name A,Name B" (source names or ids), with no registry
or schema change. Enforced where an item is created, again before storage, before any page fetch, and when earlier rows are read for a
product or an AI call. Where a row's source cannot be identified, its text is withheld.
"""

import logging
import os
from collections.abc import Iterable

log = logging.getLogger(__name__)

ENV = "INTELLIGENCE_METADATA_ONLY_SOURCES"
MAX_TITLE = 300
TEXT_FIELDS = ("raw_summary", "enriched_summary", "summary")
_names_cache: dict[str, str] = {}


def _norm(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def configured() -> frozenset[str]:
    return frozenset(_norm(n) for n in (os.environ.get(ENV) or "").split(",") if _norm(n) not in ("", "none"))


def is_metadata_only(source_name=None, source_id=None) -> bool:
    entries = configured()
    return bool(entries) and (_norm(source_name) in entries - {""} or _norm(source_id) in entries - {""})


def metadata_provenance(provenance: dict | None) -> dict | None:
    """Only the dating and publisher fields: anything else an adapter attached may carry the publisher's text."""
    from intelligence.provenance import COLUMNS
    return {k: v for k, v in provenance.items() if k in COLUMNS} if provenance else provenance


def restrict(item):
    """Strip an item or event in place when its source is metadata-only. Returns it."""
    if is_metadata_only(getattr(item, "source_name", None), getattr(item, "source_id", None)):
        item.raw_summary = None
        item.raw_title = (item.raw_title or "")[:MAX_TITLE]
        item.provenance = metadata_provenance(getattr(item, "provenance", None))
    return item


def check_configured(sources: Iterable) -> None:
    """A mistyped entry would silently collect in full: say so."""
    known = {_norm(v) for s in sources for v in (s.source_name, s.source_id)}
    if unmatched := sorted(configured() - known):
        log.error("%s entries match no source: %s", ENV, ", ".join(unmatched))


def _registry() -> list:
    from intelligence.persistence import intelligence_store as store
    return store.load_source_registry()


def _source_names() -> dict[str, str]:
    if not _names_cache:
        try:
            _names_cache.update({str(s.source_id): s.source_name for s in _registry()})
        except Exception:
            log.warning("source names unavailable; earlier text is withheld", exc_info=True)
    return _names_cache


def restricted_urls() -> frozenset[str] | None:
    """Addresses registered to metadata-only sources, or None when that cannot be told."""
    try:
        return frozenset(u for s in _registry() if is_metadata_only(s.source_name, s.source_id)
                         for u in (s.url, s.rss_url, s.api_endpoint) if u) or None
    except Exception:  # noqa: BLE001 - cannot tell: the caller strips
        return None


def mask_rows(rows):
    """Stored rows with a metadata-only (or unidentifiable) source lose their text, in copies. Other rows are returned as read."""
    if not configured() or not rows:
        return rows
    out = []
    for row in rows:
        source_id = row.get("source_id")
        name = ((row.get("intelligence_source_registry") or {}).get("source_name") or row.get("source_name")
                or (_source_names().get(str(source_id)) if source_id else None))
        if not name or is_metadata_only(name, source_id):
            row = {k: (None if k in TEXT_FIELDS else v) for k, v in row.items()}
        out.append(row)
    if isinstance(rows, list) and type(rows) is not list:          # keep a paged read's completeness status
        masked = type(rows)(out)
        masked.__dict__.update(getattr(rows, "__dict__", {}))
        return masked
    return out
