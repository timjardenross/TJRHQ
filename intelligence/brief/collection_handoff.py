"""Hand the 06:00 sweep to the morning brief so the same sources are not collected twice (PDB_P3_SINGLE_MORNING_COLLECTION, OFF).

Both jobs run in the scheduler process, so the hand-over is in memory. Anything that leaves no completed sweep to hand over (a
restart, a failed or unfinished sweep, another day, too old) makes the brief collect for itself, as it does with the flag off.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from intelligence.brief import morning_cycle
from intelligence.ingestion import continuous

FLAG = "PDB_P3_SINGLE_MORNING_COLLECTION"
MAX_AGE = timedelta(hours=3)
# a failure that asking again would not fix, or that would spend against an exhausted account
_FINAL = re.compile(r"safe ceiling|exhausted|HTTP (?:Error )?402\b")


@dataclass
class Collected:
    cycle_id: str
    finished_at: datetime
    items: list
    health: list
    classified: list
    ranked: list
    saved: dict          # id(event) -> stored event id; an event not in it was not saved and is saved by the brief


_lock = threading.Lock()
_running: str | None = None
_last: Collected | None = None


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def in_progress(cycle_id: str) -> bool:
    return _running == cycle_id


def get(cycle_id: str, now: datetime | None = None) -> Collected | None:
    held = _last
    if held is None or held.cycle_id != cycle_id or (now or datetime.now(UTC)) - held.finished_at > MAX_AGE:
        return None
    return held


def retryable(health: list) -> set[str]:
    """Source ids worth asking again: failed, and neither refused by the publisher nor by a spending limit."""
    out = set()
    for record in health:
        message = str(record.error_message or "")
        if record.status == "failed" and not (_FINAL.search(message) or continuous._REFUSAL.search(message)):
            out.add(str(record.source_id))
    return out


class _Recording:
    """The event store, noting the id each saved event was given."""

    def __init__(self, store, saved: dict):
        self._store, self._saved = store, saved

    def save_event(self, event, *args, **kwargs):
        event_id = self._store.save_event(event, *args, **kwargs)
        if event_id:
            self._saved[id(event)] = event_id
        return event_id

    def __getattr__(self, name):
        return getattr(self._store, name)


class Sweep:
    """One run of the daily collection job. With the flag off every method does nothing and the store is passed through."""

    def __init__(self):
        global _running, _last
        self.cycle_id = morning_cycle.cycle_id_for() if enabled() else None
        self.saved: dict = {}
        if self.cycle_id:
            with _lock:
                _running, _last = self.cycle_id, None

    def recording(self, store):
        return _Recording(store, self.saved) if self.cycle_id else store

    def completed(self, items: list, health: list, classified: list, ranked: list) -> None:
        global _last
        if self.cycle_id:
            with _lock:
                _last = Collected(self.cycle_id, datetime.now(UTC), items, health, classified, ranked, self.saved)

    def close(self) -> None:
        global _running
        if self.cycle_id:
            with _lock:
                _running = None
