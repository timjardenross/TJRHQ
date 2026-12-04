"""Metadata-only collection: title, link, dates and source identity. No summary or body is kept or processed.

Configured like the temporary source pause: INTELLIGENCE_METADATA_ONLY_SOURCES="Name A,Name B=metadata" (source names or ids), with no
registry or schema change. Any mode other than "full" means metadata only.

Headlines of a restricted source may enter AI processing only under the mode "metadata+ai". Without it the source is not collected or
stored at all, and its earlier rows are left out of every reader that feeds a product or a prompt: a headline once stored spreads into
copies that cannot each be checked.

Fails closed. While the setting cannot be trusted (an entry matching no registered source, conflicting modes, a mistyped variable, an
unreadable registry) nothing is collected from any source. A restricted source is fetched only as an RSS feed, only when its access
rules can be read and permit it, and without following redirects; every other collector type is refused until it is covered.
"""

import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from types import SimpleNamespace

log = logging.getLogger(__name__)

ENV = "INTELLIGENCE_METADATA_ONLY_SOURCES"
MAX_TITLE = 300
USER_AGENT = "USS-TJR-Intelligence-Agent/1.0"
# a collector whose text reaches AI processing treats a bar on any of these as a bar on itself
AI_AGENTS = ("GPTBot", "ClaudeBot", "CCBot", "anthropic-ai", "Claude-Web", "Claude-User", "Claude-SearchBot", "Google-Extended",
             "PerplexityBot", "OAI-SearchBot", "ChatGPT-User", "Applebot-Extended", "Bytespider", "Meta-ExternalAgent", "cohere-ai",
             "Amazonbot", "Diffbot", "omgili", "FacebookBot")
TEXT_FIELDS = ("raw_summary", "enriched_summary", "analysis_summary", "summary")
# Publishers whose terms bar AI use and aggregation. Excluded from collection and from every reader that uses this module,
# whatever a service's settings say. Stored copies are not deleted here.
EXCLUDED_NAMES = frozenset({"guardian australia"})
EXCLUDED_IDS = frozenset({"50fa87bd-3c34-4148-87af-0f7ce1a94b9c"})
EXCLUDED_HOSTS = ("theguardian.com",)
_names_cache: dict[str, str] = {}
_known_cache: set[str] = set()
_sources_cache: list = []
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


AI_MODE = "metadata+ai"


def excluded_publisher(source_name=None, source_id=None, url=None) -> bool:
    """True for a publisher excluded outright, told by registered name, registry id or web address."""
    if _norm(source_name) in EXCLUDED_NAMES or _norm(source_id) in EXCLUDED_IDS:
        return True
    host = urllib.parse.urlsplit(str(url or "").strip()).hostname or ""
    return any(host == h or host.endswith("." + h) for h in EXCLUDED_HOSTS)


_EXCLUDED_HOST_RX = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(h) for h in EXCLUDED_HOSTS) + r")(?![\w-])", re.IGNORECASE)


def excluded_record(record) -> bool:
    """True when a stored register record, at any depth, names or links an excluded publisher. Evidence held only as a report id
    cannot be told from here."""
    if isinstance(record, dict):
        if excluded_publisher(record.get("source_name") or record.get("source") or record.get("publisher"), record.get("source_id"),
                              record.get("canonical_url") or record.get("url")):
            return True
        return any(excluded_record(v) for v in record.values())
    if isinstance(record, (list, tuple)):
        return any(excluded_record(v) for v in record)
    if isinstance(record, str):
        words = " ".join(record.casefold().split())
        return bool(_EXCLUDED_HOST_RX.search(words)) or any(name in words for name in EXCLUDED_NAMES)
    return False


def _excluded_row(row) -> bool:
    registry = row.get("intelligence_source_registry") or {}
    return excluded_publisher(registry.get("source_name") or row.get("source_name"), row.get("source_id"), row.get("canonical_url") or row.get("url"))


def ai_permitted(source_name=None, source_id=None) -> bool:
    """False for a restricted source without the explicit AI mode, and whenever the setting cannot be trusted."""
    if excluded_publisher(source_name, source_id) or unmatched():
        return False
    if not is_metadata_only(source_name, source_id):
        return True
    granted = set()
    for part in (os.environ.get(ENV) or "").split(","):
        name, _separator, mode = part.partition("=")
        if _norm(mode) == AI_MODE:
            granted.add(_norm(name))
    return bool(granted & ({_norm(source_name), _norm(source_id)} - {""}))


def _misspelled_variables() -> list[str]:
    return sorted(k for k in os.environ if k != ENV and k.strip().upper().startswith("INTELLIGENCE_METADATA"))


def _conflicting_entries() -> list[str]:
    modes: dict[str, set[str]] = {}
    for part in (os.environ.get(ENV) or "").split(","):
        name, separator, mode = part.partition("=")
        if _norm(name) not in ("", "none"):
            kind = _norm(mode) if separator and _norm(mode) in ("full", AI_MODE) else "metadata"
            modes.setdefault(_norm(name), set()).add(kind)
    return sorted(f"{name}: conflicting modes" for name, seen in modes.items() if len(seen) > 1)


def _modes() -> dict[str, str]:
    modes = {}
    for part in (os.environ.get(ENV) or "").split(","):
        name, separator, mode = part.partition("=")
        if _norm(name) not in ("", "none"):
            modes[_norm(name)] = _norm(mode) if separator and _norm(mode) in ("full", AI_MODE) else "metadata"
    return modes


def _ambiguous(named: set[str]) -> list[str]:
    """An entry meaning more than one source, or one source named two ways with different modes: neither can be trusted."""
    modes, problems = _modes(), []
    for entry in sorted(named):
        if len({str(s.source_id) for s in _sources_cache if entry in (_norm(s.source_name), _norm(s.source_id))}) > 1:
            problems.append(f"{entry}: means more than one source")
    for s in _sources_cache:
        given = {modes[k] for k in (_norm(s.source_name), _norm(s.source_id)) if k in modes}
        if len(given) > 1:
            problems.append(f"{_norm(s.source_name)}: named by both name and id with different modes")
    return problems


def configured() -> frozenset[str]:
    """Non-empty when any restriction applies: the restricted entries, or a marker when the setting cannot be trusted."""
    restricted = _entries()[0]
    return frozenset(restricted or (["*"] if unmatched() else []))


def forget_registry() -> None:
    _names_cache.clear()
    _known_cache.clear()
    _sources_cache.clear()
    _reported.clear()


def unmatched() -> list[str]:
    """Why the setting cannot be trusted: entries matching no registered source, a mistyped variable, or no registry to check."""
    named = _entries()[1]
    problems = _misspelled_variables() + _conflicting_entries()
    if named:
        if not named <= _known_cache:
            try:
                _sources_cache[:] = _registry()
                _known_cache.update(_norm(v) for src in _sources_cache for v in (src.source_name, src.source_id))
            except Exception:
                log.warning("source registry unavailable", exc_info=True)
        problems += sorted(named - _known_cache) + _ambiguous(named)
    if problems and (key := ", ".join(problems)) not in _reported:
        _reported.add(key)
        log.error("%s cannot be trusted (%s): nothing is collected until it is corrected", ENV, key)
    return problems


def is_metadata_only(source_name=None, source_id=None) -> bool:
    if unmatched():
        return True
    restricted = _entries()[0]
    return bool(restricted) and (_norm(source_name) in restricted - {""} or _norm(source_id) in restricted - {""})


def metadata_provenance(provenance: dict | None) -> dict | None:
    """Only the dating and publisher fields: anything else an adapter attached may carry the publisher's text."""
    from intelligence.provenance import COLUMNS
    # event windows are read out of the report's text, so they are not metadata
    return {k: v for k, v in provenance.items() if k in COLUMNS and not k.startswith("event_window")} if provenance else provenance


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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect leads somewhere whose access rules were not read."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused for a restricted source", headers, fp)


def open_restricted(request, timeout: float):
    """The only way a restricted source or its access rules are fetched."""
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)  # nosec B310 - callers check the scheme


def _read_robots(url: str) -> tuple[int | None, str]:
    """(status, body) of the host's robots.txt, under our own name. (None, "") when it cannot be read."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return None, ""
    request = urllib.request.Request(f"{parts.scheme}://{parts.netloc}/robots.txt", headers={"User-Agent": USER_AGENT})
    try:
        with open_restricted(request, 10) as response:
            if "html" in (response.headers.get("Content-Type") or "").lower():
                return None, ""
            body = response.read(500_001)
            return (None, "") if len(body) > 500_000 else (response.status, body.decode("utf-8-sig", "replace"))
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception:  # noqa: BLE001 - unreadable robots.txt: the caller refuses
        return None, ""


def _groups(body: str) -> list[tuple[set[str], list[tuple[bool, str]]]] | None:
    """[(agent tokens, [(allow, pattern)])], or None when any line is not a rule file line (so the file cannot be relied on)."""
    groups: list[tuple[set[str], list]] = []
    collecting_agents = False
    for raw in body.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        found = re.fullmatch(r"([A-Za-z][A-Za-z_-]*)\s*:\s*(.*)", line)
        if not found:
            return None
        field, value = found.group(1).lower(), found.group(2).strip()
        if field == "user-agent":
            if not collecting_agents:
                groups.append((set(), []))
            groups[-1][0].add(value.split("/")[0].strip().casefold())
            collecting_agents = True
            continue
        if field in ("allow", "disallow"):                # only a rule ends a group's agent lines
            collecting_agents = False
            if not groups:
                return None
            if value:
                groups[-1][1].append((field == "allow", value))
    return groups


def _allowed(rules: list[tuple[bool, str]], path: str) -> bool:
    """The longest matching rule decides, allow winning a tie; "*" matches any run and a final "$" anchors the end."""
    best = (-1, True)
    for allow, pattern in rules:
        anchored = pattern.endswith("$")
        expression = ".*".join(re.escape(urllib.parse.unquote(piece)) for piece in (pattern[:-1] if anchored else pattern).split("*"))
        if re.match(expression + ("$" if anchored else ""), urllib.parse.unquote(path)):
            best = max(best, (len(pattern), allow))
    return best[1]


def robots_refusal(status: int | None, body: str, url: str) -> str:
    """Why the address must not be fetched, or ""."""
    if status in (404, 410):
        return ""
    if status != 200:
        return f"robots: unreadable (status {status}); not fetched"
    groups = _groups(body)
    if groups is None:
        return "robots: the file cannot be read as access rules; not fetched"
    parts = urllib.parse.urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    for agent in (USER_AGENT.split("/")[0], *AI_AGENTS):
        own = [r for tokens, rules in groups if any(t and t != "*" and t in agent.casefold() for t in tokens) for r in rules]
        named = any(t and t != "*" and t in agent.casefold() for tokens, _ in groups for t in tokens)
        if not named:
            if agent in AI_AGENTS:
                continue
            own = [r for tokens, rules in groups if "*" in tokens for r in rules]
        if not _allowed(own, path):
            return f"robots: disallowed for {agent}; not fetched"
    return ""


def feed_url(source) -> str:
    """The address an RSS collector fetches: the one rule both the collector and the access check use."""
    return (source.rss_url or source.api_endpoint or source.url or "").split("#", 1)[0]


def refusal(source) -> str:
    """Why a source must not be fetched, or "". With a trusted setting, unrestricted sources are not examined."""
    if excluded_publisher(source.source_name, source.source_id, feed_url(source)):
        return "publisher excluded: terms bar AI use and aggregation; not collected"
    if problems := unmatched():
        return f"metadata setting cannot be trusted ({', '.join(problems)}); nothing is collected"
    if not is_metadata_only(source.source_name, source.source_id):
        return ""
    if not ai_permitted(source.source_name, source.source_id):
        return f"AI processing of headlines is not permitted without the mode {AI_MODE}; not collected"
    if source.source_type != "rss":
        return f"metadata only is covered for rss, not {source.source_type}; not fetched"
    url = feed_url(source)
    return robots_refusal(*_robots(url), url)


ROBOTS_TTL = 4 * 3600
_robots_cache: dict[str, tuple[float, tuple]] = {}


def _robots(url: str) -> tuple[int | None, str]:
    """``_read_robots``, held for a few hours per host under continuous collection so that frequent polling does not double the requests.
    Only a readable answer (rules, or none exist) is held; anything else is read again next time."""
    if os.environ.get("COLLECTION_CONTINUOUS_V1", "").strip() != "1":
        return _read_robots(url)
    parts = urllib.parse.urlsplit(url)
    key, now = f"{parts.scheme}://{parts.netloc}", time.monotonic()
    held = _robots_cache.get(key)
    if held and now - held[0] < ROBOTS_TTL:
        return held[1]
    answer = _read_robots(url)
    if answer[0] in (200, 404, 410):
        _robots_cache[key] = (now, answer)
    return answer


def detail_pages_allowed(source) -> bool:
    return not is_metadata_only(source.source_name, source.source_id)


def check_configured(sources: Iterable = ()) -> None:
    """At the start of a collection run: read the registry afresh, so a rename or a typo is seen at once."""
    forget_registry()
    unmatched()


def _registry() -> list:
    """Every registered source, active or not: a paused source may be named."""
    from intelligence.persistence import intelligence_store as store
    return [SimpleNamespace(source_id=r.get("source_id"), source_name=r.get("source_name"), url=r.get("url"), rss_url=r.get("rss_url"),
                            api_endpoint=r.get("api_endpoint")) for r in store.load_source_registry_all()]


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


def barred_urls() -> frozenset[str]:
    """Addresses of registered sources without AI permission."""
    if not configured():
        return frozenset()
    try:
        return frozenset(u for s in _registry() if not ai_permitted(s.source_name, s.source_id) for u in (s.url, s.rss_url, s.api_endpoint) if u)
    except Exception:  # noqa: BLE001 - restricted_urls() already refuses when the registry cannot be read
        return frozenset()


def mask_rows(rows):
    """Stored rows as a product or an AI call may see them, in copies. A row of a source without AI permission, or of an unidentifiable
    source, is left out whole; a metadata-only source with permission keeps its headline and loses its text."""
    if not rows:
        return rows
    kept = [row for row in rows if not _excluded_row(row)]
    if len(kept) != len(rows) and type(rows) is not list and isinstance(rows, list):
        masked = type(rows)(kept)
        masked.__dict__.update(getattr(rows, "__dict__", {}))
        kept = masked
    if len(kept) != len(rows):
        rows = kept
    if not configured() or not rows:
        return rows
    out = []
    for row in rows:
        source_id = row.get("source_id")
        name = ((row.get("intelligence_source_registry") or {}).get("source_name") or row.get("source_name")
                or (_source_names().get(str(source_id)) if source_id else None))
        ids = [i for i, n in _source_names().items() if _norm(n) == _norm(name)] if name else []
        if name and not ids and not source_id:                  # a name the registry does not know cannot be checked against ids
            continue
        ids = [source_id] if source_id else ids
        # judged with every id it may have: asking by name alone would pass a source that is listed by id
        if not name or not (all(ai_permitted(name, i) for i in ids) if ids else ai_permitted(name, None)):
            continue
        if is_metadata_only(name) or any(is_metadata_only(name, i) for i in ids):
            row = {k: (None if k in TEXT_FIELDS else v) for k, v in row.items()}
        out.append(row)
    if isinstance(rows, list) and type(rows) is not list:          # keep a paged read's completeness status
        masked = type(rows)(out)
        masked.__dict__.update(getattr(rows, "__dict__", {}))
        return masked
    return out
