"""Per-host throttle in the RSS adapter (arXiv API terms: 1 request / 3 s, one connection)."""
from __future__ import annotations

import sys
import threading
import urllib.request
from itertools import pairwise
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_REPO), str(_REPO / "platform-runtime")]

pytest.importorskip("feedparser")

from intelligence.ingestion import rss_adapter as ra
from intelligence.models import SourceRecord

EMPTY = b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title></channel></rss>'


class FakeClock:
    def __init__(self):
        self.t, self.lock = 1000.0, threading.Lock()

    def now(self):
        with self.lock:
            return self.t

    def sleep(self, s):
        with self.lock:
            self.t += s


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(ra, "_clock", c.now)
    monkeypatch.setattr(ra, "_sleep", c.sleep)
    monkeypatch.setattr(ra.time, "sleep", c.sleep)
    monkeypatch.setattr(ra, "_host_locks", {})
    monkeypatch.setattr(ra, "_host_last_start", {})
    monkeypatch.delenv("COLLECTOR_HOST_MIN_INTERVAL_SECONDS", raising=False)
    return c


def src(url, n="x"):
    return SourceRecord(source_id=n, source_name=n, category="research", priority_rank=3, url=url, source_type="rss",
                        jurisdiction="GLOBAL", confidence_weight=0.8, active=True, rss_url=url)


class Resp:
    headers = None

    def read(self):
        return EMPTY

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run_all(urls, monkeypatch, clock, fail=False):
    starts, errs = [], []

    def _open(req, timeout=None):
        starts.append((req.full_url, clock.now()))
        if fail:
            raise OSError("boom")
        return Resp()
    monkeypatch.setattr(urllib.request, "urlopen", _open)

    def go(u):
        try:
            ra.RSSAdapter(src(u)).collect()
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=go, args=(u,)) for u in urls]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert not any(t.is_alive() for t in ts), "deadlock"
    return starts, errs


def test_same_host_spaced_with_many_workers(monkeypatch, clock):
    starts, _ = run_all([f"https://rss.arxiv.org/rss/cs.{i}" for i in range(8)], monkeypatch, clock)
    times = sorted(t for _, t in starts)
    assert len(times) == 8  # empty feeds, no fast retry on arXiv
    assert all(b - a >= 3.5 for a, b in pairwise(times))


def test_different_hosts_not_serialised(monkeypatch, clock):
    waits = []
    monkeypatch.setattr(ra, "_sleep", waits.append)
    starts, _ = run_all([f"https://h{i}.example.org/feed" for i in range(4)], monkeypatch, clock)
    assert waits == []                                  # the throttle never engaged
    assert len(starts) == 8                             # 4 hosts, each with its normal 2 s empty-feed retry


def test_empty_retry_skipped_for_arxiv_kept_for_others(monkeypatch, clock):
    a, _ = run_all(["https://rss.arxiv.org/rss/cs.AI"], monkeypatch, clock)
    assert len(a) == 1
    o, _ = run_all(["https://other.example.org/feed"], monkeypatch, clock)
    assert len(o) == 2


def test_failure_still_fails_and_does_not_deadlock(monkeypatch, clock):
    starts, errs = run_all([f"https://export.arxiv.org/api/{i}" for i in range(3)], monkeypatch, clock, fail=True)
    assert len(errs) == 3 and len(starts) == 3
    times = sorted(t for _, t in starts)
    assert all(b - a >= 3.5 for a, b in pairwise(times))


def test_interval_env_override(monkeypatch, clock):
    monkeypatch.setenv("COLLECTOR_HOST_MIN_INTERVAL_SECONDS", "0.5")
    starts, _ = run_all([f"https://arxiv.org/rss/{i}" for i in range(3)], monkeypatch, clock)
    times = sorted(t for _, t in starts)
    assert all(0.5 <= b - a < 3.5 for a, b in pairwise(times))
