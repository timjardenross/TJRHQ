"""Continuous collection: each source on its own interval, spread across the day, processing only what changed.

One scheduler tick takes the sources that are due and sends them through the ordinary pipeline (collect, classify, de-duplicate, filter,
rank, save). State is a local SQLite file: when each source is next due, its HTTP validators, and for every item the first and last time
it was seen. It holds no article text. It survives restarts, so a deploy does not set off a burst of requests.

Nothing is marked as processed until it has been saved: after a failed run the same items are fetched and processed again. A source whose
items are all unchanged is not processed; a source with any change is processed whole, because de-duplication reads a poll as a unit.
"""

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta

log = logging.getLogger(__name__)

FLAG = "COLLECTION_CONTINUOUS_V1"
STATE_DIR_ENV = "COLLECTION_STATE_DIR"
DEFAULT_STATE_DIR = "/var/lib/tjrhq/collection"
TICK_MINUTES = 10
MAX_SOURCES_PER_TICK = 25
FULL_FETCH_EVERY = 24 * 3600          # a validator is never trusted for longer than this
MAX_BACKOFF = 24 * 3600

# minutes between collections
STATUS, LIVE, NEWS, OFFICIAL, PAGE, SLOW = 60, 60, 90, 180, 360, 720
_BY_CATEGORY = {"cloud_technology": STATUS, "critical_infrastructure": STATUS, "transport": LIVE, "emergency_management": LIVE,
                "media": NEWS, "cybersecurity": OFFICIAL, "regulatory": OFFICIAL, "banking_payments": OFFICIAL,
                "thought_leadership": SLOW, "wellness": SLOW}
_BY_NAME = {"iTnews": NEWS, "NTPFES Newsroom": OFFICIAL, "NCSC UK Threat Reports": OFFICIAL}


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip() == "1"


def interval_minutes(source) -> int:
    if source.source_name in _BY_NAME:
        return _BY_NAME[source.source_name]
    base = _BY_CATEGORY.get(source.category, OFFICIAL)
    return max(base, PAGE) if source.source_type == "scrape" else base


def _sha(*parts) -> str:
    return hashlib.sha256("\x1f".join(str(p or "") for p in parts).encode()).hexdigest()


class State:
    def __init__(self, directory: str | None = None):
        directory = directory or os.environ.get(STATE_DIR_ENV) or DEFAULT_STATE_DIR
        os.makedirs(directory, mode=0o700, exist_ok=True)
        self.directory = directory
        self.db = sqlite3.connect(os.path.join(directory, "state.db"), timeout=30, check_same_thread=False)
        self.db.executescript(
            "create table if not exists source(source_id text primary key, name text, next_due real default 0, last_ok real,"
            " last_change real, failures integer default 0, last_count integer default 0);"
            "create table if not exists validator(url text primary key, etag text, modified text, body text, full_at real, count integer);"
            "create table if not exists item(source_id text, ident text, content text, first_seen real, last_seen real,"
            " published real, versions integer default 1, primary key(source_id, ident));")

    def due(self, sources: list, now: float, most: int = MAX_SOURCES_PER_TICK) -> list:
        known = dict(self.db.execute("select source_id, next_due from source"))
        waiting = sorted((s for s in sources if known.get(str(s.source_id), 0) <= now), key=lambda s: known.get(str(s.source_id), 0))
        return waiting[:most]

    def classify(self, source_id: str, items: list) -> tuple[int, int, int]:
        """(new, updated, unchanged) against what has already been processed. Reads only."""
        new = updated = same = 0
        for ident, content, _published in _keys(items):
            row = self.db.execute("select content from item where source_id=? and ident=?", (source_id, ident)).fetchone()
            if row is None:
                new += 1
            elif row[0] != content:
                updated += 1
            else:
                same += 1
        return new, updated, same

    def remember(self, source_id: str, items: list, now: float) -> None:
        for ident, content, published in _keys(items):
            self.db.execute(
                "insert into item values(?,?,?,?,?,?,1) on conflict(source_id, ident) do update set last_seen=excluded.last_seen,"
                " versions=versions+(content<>excluded.content), content=excluded.content",
                (source_id, ident, content, now, now, published))

    def touch(self, source_id: str, now: float) -> None:
        """The source answered "not modified": everything it last listed is still there."""
        self.db.execute("update item set last_seen=? where source_id=? and last_seen=(select max(last_seen) from item where source_id=?)",
                        (now, source_id, source_id))

    def schedule(self, source, ok: bool, changed: bool, count: int, now: float, refused: bool = False) -> None:
        sid = str(source.source_id)
        row = self.db.execute("select failures from source where source_id=?", (sid,)).fetchone()
        failures = 0 if ok else (row[0] if row else 0) + 1
        wait = interval_minutes(source) * 60
        if not ok:      # a refusal is not retried for a day; any other failure backs off, doubling
            wait = MAX_BACKOFF if refused else min(MAX_BACKOFF, wait * 2 ** (failures - 1))
        wait += int(_sha(sid)[:4], 16) % 300 - 150          # keeps sources from bunching on one tick
        self.db.execute(
            "insert into source values(?,?,?,?,?,?,?) on conflict(source_id) do update set name=excluded.name, next_due=excluded.next_due,"
            " last_ok=coalesce(excluded.last_ok, last_ok), last_change=coalesce(excluded.last_change, last_change),"
            " failures=excluded.failures, last_count=case when ? then excluded.last_count else last_count end",
            (sid, source.source_name, now + wait, now if ok else None, now if changed else None, failures, count, ok))

    def commit(self) -> None:
        self.db.commit()


def _keys(items: list):
    for item in items:
        title = " ".join(str(item.raw_title or "").split()).casefold()
        published = item.published_at.timestamp() if item.published_at else None
        yield (_sha(item.canonical_url, title), _sha(item.raw_title, item.raw_summary, item.published_at), published)


# ── Conditional requests ─────────────────────────────────────────────────────
# Used only for the sources of the running tick. Validators seen in a response are held here and written only after its items are saved.

_lock = threading.Lock()
_active: dict[str, tuple] = {}          # url -> (etag, last_modified, body_hash, count) known from the last saved fetch
_seen: dict[str, tuple] = {}            # url -> (etag, last_modified, body_hash)


def request_headers(url: str) -> dict:
    known = _active.get(url)
    if not known:
        return {}
    return {k: v for k, v in (("If-None-Match", known[0]), ("If-Modified-Since", known[1])) if v}


def unchanged_count(url: str, status_304: bool, headers=None, body: bytes | None = None) -> int | None:
    """The item count last seen at ``url`` when this response says nothing changed, else None. Records the new validators."""
    if url not in _active:
        return None
    known = _active[url]
    if status_304:
        return known[3] if known else None
    digest = hashlib.sha256(body or b"").hexdigest()
    with _lock:
        _seen[url] = (headers.get("ETag") if headers else None, headers.get("Last-Modified") if headers else None, digest)
    return known[3] if known and known[2] == digest else None


def _arm(state: State, urls: list[str], now: float) -> None:
    _active.clear()
    _seen.clear()
    for url in urls:
        row = state.db.execute("select etag, modified, body, count, full_at from validator where url=?", (url,)).fetchone()
        _active[url] = row[:4] if row and now - row[4] < FULL_FETCH_EVERY else ()


def _save_validators(state: State, url: str, count: int, now: float) -> None:
    if url in _seen:
        etag, modified, body = _seen[url]
        state.db.execute("insert or replace into validator values(?,?,?,?,?,?)", (url, etag, modified, body, now, count))


# ── One tick ─────────────────────────────────────────────────────────────────

def run_tick(store, sources: list, save, *, collect=None, process=None, state: State | None = None, now: float | None = None) -> dict:
    """Collect the due sources and process what changed. Returns the measurements, which are also appended to ticks.jsonl."""
    from intelligence import collection_permissions as permissions
    from intelligence.ingestion import collection_engine as engine

    state = state or State()
    now = now or time.time()
    collect, process = collect or engine.collect_all, process or engine.process_collected
    due = state.due(sources, now)
    stats = {"at": datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds"), "due": len(due)}
    if not due:
        return stats
    started = time.monotonic()
    feeds = {str(s.source_id): permissions.feed_url(s) for s in due if s.source_type == "rss"}
    _arm(state, list(feeds.values()), now)
    try:
        items, health = collect(sources=due)
    finally:
        _active.clear()
    by_source: dict[str, list] = {}
    for item in items:
        by_source.setdefault(str(item.source_id), []).append(item)
    healthy = {str(h.source_id): h for h in health}
    changed, counts = [], {"items": len(items), "new": 0, "updated": 0, "unchanged": 0, "not_modified": 0, "failed": 0}
    changed_ids = set()
    for source in due:
        sid, found = str(source.source_id), by_source.get(str(source.source_id), [])
        record = healthy.get(sid)
        if record is not None and getattr(record, "not_modified", False):
            counts["not_modified"] += 1
        new, updated, same = state.classify(sid, found)
        counts["new"] += new
        counts["updated"] += updated
        counts["unchanged"] += same
        if new or updated:
            changed += found
            changed_ids.add(sid)

    left_out: list[str] = []
    saved, lost = 0, 0
    if changed:
        _, ranked = process(changed, store, datetime.now(UTC) - timedelta(days=1), failed=left_out)
        saved, lost = save(ranked, store)
        stats["processed"], stats["stored"] = len(changed), saved

    for source in due:
        sid, found = str(source.source_id), by_source.get(str(source.source_id), [])
        record = healthy.get(sid)
        ok = record is not None and record.status in ("ok", "stale", "skipped", "degraded")
        counts["failed"] += 0 if ok else 1
        error = str(getattr(record, "error_message", "") or "")
        refused = any(code in error for code in ("403", "401", "429", "robots", "not fetched"))
        processed = sid not in changed_ids or (not lost and source.source_name not in left_out)
        if ok and processed:
            if found:
                state.remember(sid, found, now)
            elif getattr(record, "not_modified", False):
                state.touch(sid, now)
            if sid in feeds and not getattr(record, "not_modified", False):
                _save_validators(state, feeds[sid], len(found), now)
        # items that were not saved are not remembered, and their source is retried with the same backoff as a failed fetch
        state.schedule(source, ok and processed, sid in changed_ids, getattr(record, "items_retrieved", len(found)) if record else 0, now,
                       refused)
    state.commit()
    _seen.clear()
    stats.update(counts, left_out=left_out, save_failures=lost, seconds=round(time.monotonic() - started, 1))
    try:
        with open(os.path.join(state.directory, "ticks.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(stats) + "\n")
    except OSError:
        log.warning("collection measurements not written", exc_info=True)
    return stats

