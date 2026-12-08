"""Quiet delivery covers the non-notification outbound calls on the brief path: Kokoro TTS pre-generation and the
LCARS Google Tasks sync POST (intelligence/scheduler.py).

Each entry point is run with requests.post replaced by a spy. In quiet mode the spy must record zero calls. The control
case runs the same entry point with quiet OFF and must record one call, which proves the spy is wired to the real path.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import requests

from core.platform import quiet_delivery as qd
from intelligence import scheduler


class _PostSpy:
    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, url, *args, **kwargs):
        self.calls.append(url)
        raise OSError("network disabled in test")


@pytest.fixture
def post_spy(monkeypatch):
    spy = _PostSpy()
    monkeypatch.setattr(requests, "post", spy)
    monkeypatch.setattr(
        qd, "SENTINEL", Path("/nonexistent/quiet-delivery-test-sentinel")
    )
    monkeypatch.delenv(qd.ENV_NAME, raising=False)
    monkeypatch.setattr(scheduler, "_record_heartbeat", lambda *a, **k: None)
    qd.clear_suppressed_log()
    return spy


@pytest.fixture
def tasks_configured(monkeypatch):
    monkeypatch.setenv("LCARS_PORTAL_URL", "http://portal.invalid")
    monkeypatch.setenv("BOT_API_SECRET", "test-secret")


def test_google_tasks_sync_quiet_makes_no_post(post_spy, tasks_configured, monkeypatch):
    monkeypatch.setenv(qd.ENV_NAME, "true")
    scheduler._google_tasks_sync_job()
    assert post_spy.calls == []
    assert [e["channel"] for e in qd.suppressed_log()] == ["google-tasks-sync"]


def test_google_tasks_sync_quiet_fails_closed_when_switch_unreadable(
    post_spy, tasks_configured, monkeypatch
):
    class _Broken:
        def exists(self):
            raise PermissionError("sentinel unreadable")

    monkeypatch.setattr(qd, "SENTINEL", _Broken())
    scheduler._google_tasks_sync_job()
    assert post_spy.calls == []


def test_google_tasks_sync_quiet_off_still_posts(post_spy, tasks_configured):
    # control: quiet OFF reaches requests.post
    scheduler._google_tasks_sync_job()
    assert len(post_spy.calls) == 1
    assert post_spy.calls[0].endswith("/api/google-tasks/sync")
