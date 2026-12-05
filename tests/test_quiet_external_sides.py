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
def tts_configured(monkeypatch):
    monkeypatch.setenv("KOKORO_SERVICE_URL", "http://tts.invalid:8894")
    monkeypatch.setenv("KOKORO_SERVICE_SECRET", "test-secret")
    # the scheduler imports heartbeat.py by putting core/platform on sys.path, so the same module is patched here
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "core" / "platform")
    )
    import heartbeat

    monkeypatch.setattr(
        heartbeat,
        "supabase_get",
        lambda path: [
            {
                "id": "brief-1",
                "brief_text": "Morning brief body",
                "health_snapshot": None,
            }
        ],
    )


@pytest.fixture
def tasks_configured(monkeypatch):
    monkeypatch.setenv("LCARS_PORTAL_URL", "http://portal.invalid")
    monkeypatch.setenv("BOT_API_SECRET", "test-secret")


def test_kokoro_tts_quiet_makes_no_post(post_spy, tts_configured, monkeypatch):
    monkeypatch.setenv(qd.ENV_NAME, "1")
    scheduler._pregenerate_brief_audio("morning")
    assert post_spy.calls == []
    entries = qd.suppressed_log()
    assert [e["channel"] for e in entries] == ["tts-kokoro"]
    assert "Morning brief body" not in str(entries)  # length only, never the body


def test_kokoro_tts_quiet_by_sentinel_makes_no_post(
    post_spy, tts_configured, monkeypatch, tmp_path
):
    sentinel = tmp_path / "QUIET_DELIVERY"
    sentinel.write_text("")
    monkeypatch.setattr(qd, "SENTINEL", sentinel)
    scheduler._pregenerate_brief_audio("eod")
    assert post_spy.calls == []


def test_kokoro_tts_quiet_fails_closed_when_switch_unreadable(
    post_spy, tts_configured, monkeypatch
):
    class _Broken:
        def exists(self):
            raise PermissionError("sentinel unreadable")

    monkeypatch.setattr(qd, "SENTINEL", _Broken())
    scheduler._pregenerate_brief_audio("midday")
    assert post_spy.calls == []


def test_kokoro_tts_quiet_off_still_posts(post_spy, tts_configured):
    # control: with quiet OFF the same path reaches requests.post (the spy raises, which the job swallows)
    scheduler._pregenerate_brief_audio("morning")
    assert len(post_spy.calls) == 1
    assert post_spy.calls[0].endswith("/api/tts/generate")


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
