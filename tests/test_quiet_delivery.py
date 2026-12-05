"""Quiet delivery: with the switch on, no Telegram or email send is attempted, for every brief type.

Isolation: every network entry point is replaced with a spy. urllib.request.urlopen records the call and raises, and
socket.create_connection raises, so a send that gets past the guard is caught as a recorded call, not a real request.
Brief generation, persistence and the Supabase reads are stubbed; the send layer (notify, send_email, _send_telegram)
is the real code under test.
"""

from __future__ import annotations

import socket
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

import intelligence.captains_brief as cb
from core.notifications import resend_email
from core.platform import notification_service as ns
from core.platform import quiet_delivery as qd

_TOKEN = "123456:TESTTOKEN_abcdefghijklmnopqrstuvwxyz"


class _Spy:
    def __init__(self):
        self.calls: list[str] = []

    def urlopen(self, req, timeout=None, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.calls.append(url)
        raise OSError("network disabled in test")

    def create_connection(self, *a, **k):
        self.calls.append(f"socket:{a[0] if a else k}")
        raise OSError("network disabled in test")


@pytest.fixture
def spy(monkeypatch):
    s = _Spy()
    monkeypatch.setattr(urllib.request, "urlopen", s.urlopen)
    monkeypatch.setattr(socket, "create_connection", s.create_connection)
    monkeypatch.setattr(ns.time, "sleep", lambda _s: None)  # no retry backoff in tests
    monkeypatch.setattr(
        qd, "SENTINEL", Path("/nonexistent/quiet-delivery-test-sentinel")
    )
    monkeypatch.delenv(qd.ENV_NAME, raising=False)
    qd.clear_suppressed_log()
    return s


@pytest.fixture
def senders_configured(monkeypatch):
    """Make Telegram and email fully configured, so that without quiet mode a real send would be attempted."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.delenv("TELEGRAM_ALLOWED_CHAT_IDS", raising=False)
    monkeypatch.setenv(
        "RESEND_EMAIL_ALLOW_IN_TESTS", "1"
    )  # bypass the test-runner refusal, so the email path reaches urlopen
    monkeypatch.setattr(resend_email, "_API_KEY", "re_test_key")
    monkeypatch.setattr(cb, "_TELEGRAM_TOKEN", _TOKEN)
    monkeypatch.setattr(cb, "_TELEGRAM_CHAT", "42")


# ----------------------------------------------------------------- the switch itself


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "anything", "", "  "])
def test_env_on_values_are_quiet(spy, monkeypatch, value):
    monkeypatch.setenv(qd.ENV_NAME, value)
    assert qd.is_quiet() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", " OFF "])
def test_env_explicit_off_values_are_not_quiet(spy, monkeypatch, value):
    monkeypatch.setenv(qd.ENV_NAME, value)
    assert qd.is_quiet() is False


def test_unset_and_no_sentinel_is_not_quiet(spy):
    assert qd.is_quiet() is False


def test_sentinel_file_makes_quiet_regardless_of_env(spy, monkeypatch, tmp_path):
    sentinel = tmp_path / "QUIET_DELIVERY"
    sentinel.write_text("")
    monkeypatch.setattr(qd, "SENTINEL", sentinel)
    monkeypatch.setenv(
        qd.ENV_NAME, "0"
    )  # an Infisical-style explicit off must not beat the file
    assert qd.is_quiet() is True


def test_unreadable_sentinel_fails_closed(spy, monkeypatch):
    class _Unreadable:
        def exists(self):
            raise PermissionError("EACCES")

    monkeypatch.setattr(qd, "SENTINEL", _Unreadable())
    assert qd.is_quiet() is True


def test_unreadable_env_fails_closed(spy, monkeypatch):
    class _BrokenEnviron(dict):
        def get(self, key, default=None):
            raise RuntimeError("environment unreadable")

    monkeypatch.setattr(qd.os, "environ", _BrokenEnviron())
    assert qd.is_quiet() is True


# ----------------------------------------------------------------- send layer


def test_notify_telegram_suppressed_without_network(
    spy, senders_configured, monkeypatch
):
    monkeypatch.setenv(qd.ENV_NAME, "1")
    result = ns.notify(
        "hello brief",
        template="raw",
        transport=ns.Transport.TELEGRAM,
        chunk=True,
        max_retries=3,
    )
    assert result.ok is False
    assert result.error == qd.SUPPRESSED_ERROR
    assert result.attempts == 0
    assert spy.calls == []
    assert [e["channel"] for e in qd.suppressed_log()] == ["telegram"]


def test_notify_strict_suppressed_marks_chunk_not_attempted(
    spy, senders_configured, monkeypatch
):
    monkeypatch.setenv(qd.ENV_NAME, "1")
    result = ns.notify(
        "x" * 9000,
        template="raw",
        transport=ns.Transport.TELEGRAM,
        chunk=True,
        strict=True,
    )
    assert result.delivery_outcome == ns.CHUNK_NOT_ATTEMPTED
    assert result.chunk_results[0].state == ns.CHUNK_NOT_ATTEMPTED
    assert spy.calls == []


def test_send_email_suppressed_without_network(spy, senders_configured, monkeypatch):
    monkeypatch.setenv(qd.ENV_NAME, "1")
    assert (
        resend_email.send_email("ops@example.test", "subject", "<p>body</p>") is False
    )
    assert resend_email.last_failure == qd.SUPPRESSED_ERROR
    assert spy.calls == []
    assert [e["channel"] for e in qd.suppressed_log()] == ["email"]


def test_deadmans_switch_telegram_suppressed(spy, senders_configured, monkeypatch):
    from core.platform import deadmans_switch

    monkeypatch.setenv(qd.ENV_NAME, "1")
    ok, error = deadmans_switch._send_telegram("heartbeat")
    assert ok is False and error == qd.SUPPRESSED_ERROR
    assert spy.calls == []


# ----------------------------------------------------------------- send_brief, every brief type

_BRIEF_TYPES = ["morning", "midday", "eod", "weekly", "knowledge_ops", "weekly_debrief"]


@pytest.fixture
def brief_pipeline(monkeypatch):
    """Stub brief generation and the Supabase-backed helpers; keep send_brief's own control flow and send calls real."""
    persisted: list[tuple[str, str]] = []

    def _gen(kind):
        return lambda *a, **k: (
            f"BRIEF-TEXT-{kind} generated for quiet test\nPlain body line."
        )

    monkeypatch.setattr(cb, "generate_morning_brief", _gen("morning"))
    monkeypatch.setattr(cb, "generate_midday_update", _gen("midday"))
    monkeypatch.setattr(cb, "generate_eod_summary", _gen("eod"))
    monkeypatch.setattr(cb, "generate_weekly_report", _gen("weekly"))
    monkeypatch.setattr(cb, "generate_knowledge_ops_brief", _gen("knowledge_ops"))
    monkeypatch.setattr(cb, "generate_weekly_debrief_digest", _gen("weekly_debrief"))
    monkeypatch.setattr(cb, "_morning_gap", lambda: SimpleNamespace(lookback_hours=24))
    monkeypatch.setattr(cb, "_collection_coverage_caveat", lambda *a, **k: None)
    monkeypatch.setattr(cb, "_get_recent_signals", lambda *a, **k: [])
    monkeypatch.setattr(cb, "_collection_notice", lambda: None)
    monkeypatch.setattr(cb, "_get_capacity_today", lambda *a, **k: None)
    monkeypatch.setattr(cb, "_storage_withheld_for", lambda *a, **k: None)
    monkeypatch.setattr(cb, "_layered_shadow_health", lambda health, *a, **k: health)
    monkeypatch.setattr(cb, "_status_or_delivery_enabled", lambda: False)
    monkeypatch.setattr(cb, "_record_brief_events", lambda *a, **k: None)
    monkeypatch.setattr(
        cb,
        "_persist_brief",
        lambda brief_type, text, **k: (
            persisted.append((brief_type, text)),
            "brief-id-1",
        )[1],
    )
    monkeypatch.setattr(cb, "_last_stored_brief_text", lambda: None)
    from intelligence import db_size

    monkeypatch.setattr(db_size, "check_and_warn", lambda *a, **k: None)
    return persisted


def _run_send_brief(brief_type):
    kwargs = {"signals": [{"title": "signal one"}]} if brief_type == "midday" else {}
    return cb.send_brief(brief_type, **kwargs)


@pytest.mark.parametrize("brief_type", _BRIEF_TYPES)
def test_quiet_send_brief_attempts_no_send_and_records_suppression(
    brief_type, spy, senders_configured, brief_pipeline, monkeypatch
):
    monkeypatch.setenv(qd.ENV_NAME, "1")
    delivered = _run_send_brief(brief_type)

    assert delivered is False  # nothing was delivered
    assert spy.calls == [], (
        f"network attempted during quiet {brief_type} brief: {spy.calls}"
    )

    # the brief text was still generated and persisted
    assert [bt for bt, _ in brief_pipeline] == [brief_type]
    assert f"BRIEF-TEXT-{brief_type}" in brief_pipeline[0][1]

    # and the suppression is recorded
    channels = [e["channel"] for e in qd.suppressed_log()]
    assert "telegram" in channels
    if brief_type == "morning":
        assert "email" in channels  # the morning brief also has an email copy


def test_quiet_off_control_run_does_attempt_sends(
    spy, senders_configured, brief_pipeline, monkeypatch
):
    """Control: the same harness with quiet OFF must reach the network, proving the spy and config would catch a leak."""
    monkeypatch.setenv(qd.ENV_NAME, "0")
    _run_send_brief("morning")
    assert any("api.telegram.org" in c for c in spy.calls)
    assert any("api.resend.com" in c for c in spy.calls)
    assert qd.suppressed_log() == []
