"""Metadata-only collection: title, link, dates and source identity. No summary or body is kept or processed.

Configured like the temporary source pause: INTELLIGENCE_METADATA_ONLY_SOURCES="Name A,Name B=metadata" (source names or ids), with no
registry or schema change. Any mode other than "full" means metadata only.

Fails closed: while a setting exists that cannot be matched exactly to the registry (a mistyped name or variable, an unreadable
registry), EVERY source is metadata only. Enforced where an item is created, again before storage, before any page fetch, and when earlier rows are read for a
product or an AI call. Where a row's source cannot be identified, its text is withheld.
"""

import logging
import os
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections.abc import Iterable

log = logging.getLogger(__name__)

ENV = "INTELLIGENCE_METADATA_ONLY_SOURCES"
MAX_TITLE = 300
USER_AGENT = "USS-TJR-Intelligence-Agent/1.0"
# a collector whose text reaches AI processing treats a bar on any of these as a bar on itself
AI_AGENTS = ("GPTBot", "ClaudeBot", "CCBot", "anthropic-ai", "Claude-Web", "Google-Extended", "PerplexityBot")
TEXT_FIELDS = ("raw_summary", "enriched_summary", "summary")
_names_cache: dict[str, str] = {}
_known_cache: set[str] = set()
_reported: set[str] = set()


def _norm(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def _entries() -> tuple[set[str], set[str]]:
    """(entries restricted to metadata, every entry named). Every mode but exactly "full" restricts; the strictest repeat wins."""
    restricted, named = set(), set()
    for part in (os.environ.get(ENV) or "").split(","):
        name, separator, mode = part.partition("=")
        if _norm(name) in ("", "none"):
            continue
        named.add(_norm(name))
        if not (separator and _norm(mode) == "full"):
            restricted.add(_norm(name))
    return restricted, named


def _misspelled_variables() -> list[str]:
    return sorted(k for k in os.environ if k != ENV and k.startswith("INTELLIGENCE_METADATA"))


def configured() -> frozenset[str]:
    """Non-empty when any restriction applies: the restricted entries, or a marker when the setting cannot be trusted."""
    restricted = _entries()[0]
    return frozenset(restricted or (["*"] if unmatched() else []))


def forget_registry() -> None:
    _names_cache.clear()
    _known_cache.clear()
    _reported.clear()


def unmatched() -> list[str]:
    """Why the setting cannot be trusted: entries matching no registered source, a mistyped variable, or no registry to check."""
    named = _entries()[1]
    problems = _misspelled_variables()
    if named and not named <= _known_cache:
        try:
            _known_cache.update(_norm(v) for s in _registry() for v in (s.source_name, s.source_id))
        except Exception:
            log.warning("source registry unavailable", exc_info=True)
        problems += sorted(named - _known_cache)
    if problems and (key := ", ".join(problems)) not in _reported:
        _reported.add(key)
        log.error("%s cannot be matched (%s): every source is collected as metadata only", ENV, key)
    return problems


def is_metadata_only(source_name=None, source_id=None) -> bool:
    if unmatched():
        return True
    restricted = _entries()[0]
    return bool(restricted) and (_norm(source_name) in restricted - {""} or _norm(source_id) in restricted - {""})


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


def independent_fetch_allowed() -> bool:
    """Page fetches whose destination is not a registered source (original publishers, article enrichment) cannot be checked
    against the setting, so they stay off while any restriction applies."""
    return not configured()


def _read_robots(url: str) -> tuple[int | None, str]:
    """(status, body) of the host's robots.txt, under our own name. (None, "") when it cannot be read."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return None, ""
    request = urllib.request.Request(f"{parts.scheme}://{parts.netloc}/robots.txt", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # nosec B310 - scheme checked above
            return response.status, response.read(500_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception:  # noqa: BLE001 - unreadable robots.txt: the caller refuses
        return None, ""


def refusal(source) -> str:
    """Why a metadata-only source must not be fetched, or "". Sources with no restriction are not examined."""
    if not is_metadata_only(source.source_name, source.source_id):
        return ""
    if source.source_type == "browser":
        return "robots: a headless browser does not identify the platform; not fetched"
    url = (source.rss_url if source.source_type == "rss" else source.api_endpoint if source.source_type == "api" else None) or source.url
    status, body = _read_robots(url or "")
    if status in (404, 410):
        return ""
    if status != 200:
        return f"robots: unreadable (status {status}); not fetched"
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(body.splitlines())
    named = {line.split(":", 1)[1].strip().casefold() for line in body.splitlines() if line.strip().casefold().startswith("user-agent:")}
    for agent in (USER_AGENT, *(a for a in AI_AGENTS if a.casefold() in named)):
        if not rules.can_fetch(agent, url):
            return f"robots: disallowed for {agent}; not fetched"
    return ""


def detail_pages_allowed(source) -> bool:
    return not is_metadata_only(source.source_name, source.source_id)


def check_configured(sources: Iterable = ()) -> None:
    """At the start of a collection run: read the registry afresh, so a rename or a typo is seen at once."""
    forget_registry()
    unmatched()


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
