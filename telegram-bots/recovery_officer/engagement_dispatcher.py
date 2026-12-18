#!/usr/bin/env python3
"""D-055 Recovery Officer — recovery status model and message builders.

Imported by telegram-bots/xo/app.py (get_recovery_status, RecoveryStatus).

Usage:
    from telegram_bots.recovery_officer.engagement_dispatcher import (
        get_recovery_status,
        build_pulse_reminder,
        build_daily_summary,
    )

Standalone status preview (never sends):
    python -m telegram_bots.recovery_officer.engagement_dispatcher

2026-08-13: the automatic reminder timer was retired (platform-runtime's
human_systems_scheduler.py became the sole automated recovery messenger).
8 Dec 2026: the dispatch path that remained (run_dispatch_check, its
de-dup ledger helpers, the standalone Telegram sender and the core_events
publish) had no caller and was removed, so core_events moves to the local
store with only its retained readers and writers (DB decision 3).

Environment variables required (set in bot's .env):
    SUPABASE_URL       — Supabase project URL
    SUPABASE_KEY       — Supabase anon or service-role key
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone


def _local_today() -> str:
    """Return today's date string in Australia/Melbourne time."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Australia/Melbourne")).date().isoformat()
    except Exception as exc:  # noqa: BLE001 - zoneinfo lookup failure is an environment quirk; falls back to aware UTC rather than crashing a reminder-dispatch job
        log.debug("Melbourne zoneinfo lookup failed, falling back to UTC date: %s", exc)
        return datetime.now(timezone.utc).date().isoformat()
from typing import Any

log = logging.getLogger(__name__)

# ── Supabase ──────────────────────────────────────────────────────────────────

def _get_supabase_client():
    """Return a supabase-py client using env vars directly (no CommanderSupabaseClient dependency)."""
    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_KEY", "")
    if not url or not key:
        log.warning("[recovery-dispatcher] SUPABASE_URL or SUPABASE_KEY not set")
        return None
    try:
        from supabase import create_client
        return create_client(url, key)
    except ImportError:
        log.error("[recovery-dispatcher] supabase-py not installed. Run: pip install supabase")
        return None
    except Exception as exc:  # noqa: BLE001 - client init surface (network/auth) is unpredictable, already logged
        log.error("[recovery-dispatcher] Supabase client error: %s", exc)
        return None


# ── Recovery status model ─────────────────────────────────────────────────────

@dataclass
class RecoveryStatus:
    recovery_confidence: int       # 0–100
    pulses_completed: int          # 0–3 (Captain directive 2026-08-10: reduced from 4)
    pulses_missing: int            # 0–3
    morning_done: bool
    midday_done: bool
    evening_done: bool
    confidence_label: str
    latest_energy: str | None
    latest_nervous_system: str | None
    latest_body_signals: str | None
    latest_readiness: str | None
    last_pulse_at: str | None

    @property
    def escalation_level(self) -> int:
        """0=none, 1=friendly reminder, 2=RO notification, 3=critical.

        MSN-0305: delegates to the canonical implementation in
        wellness_officer/intelligence.py — was one of 3 independent copies
        of this exact logic (MSN-0302 finding).
        """
        from telegram_bots.wellness_officer.intelligence import (
            escalation_level as _escalation_level,
        )
        return _escalation_level(self.recovery_confidence, self.pulses_completed)

    @property
    def next_suggested_pulse(self) -> str | None:
        """Return the type of the next pulse not yet completed."""
        if not self.morning_done: return "morning"
        if not self.midday_done:  return "midday"
        if not self.evening_done: return "evening"
        return None


_STATUS_DEFAULTS = RecoveryStatus(
    recovery_confidence=0,
    pulses_completed=0,
    pulses_missing=3,
    morning_done=False,
    midday_done=False,
    evening_done=False,
    confidence_label="No telemetry today",
    latest_energy=None,
    latest_nervous_system=None,
    latest_body_signals=None,
    latest_readiness=None,
    last_pulse_at=None,
)


def get_recovery_status(supabase_client: Any | None = None) -> RecoveryStatus:
    """Fetch today's recovery status from Supabase.

    recovery_confidence_today (a view over the retired recovery_pulses
    table) has had zero real writes since 2026-08-21 — capacity_checkins is
    the sole capture path since the 2026-08-22 MY CAPACITY TODAY migration
    (core/infrastructure/supabase/migrations/0150, 0181 retired the old
    domain). Reads capacity_checkins_today instead, the same live view
    lcars-portal/src/lib/useRecoveryConfidence.ts was fixed to read this
    session. No fixed daily pulse quota or 4-slot morning/midday/evening
    model exists under the free-form check-in model, so those fields are
    honestly collapsed rather than kept as fabricated precision:
    pulses_completed is the real check-in count (no /3 quota),
    morning_done means "checked in today at all", midday_done maps to the
    real has_midday_checkin column, evening_done has no live equivalent and
    stays False. Fields with no live equivalent (latest_energy,
    latest_body_signals, latest_readiness) are left None rather than
    guessed — same convention as the TS hook above.
    """
    client = supabase_client or _get_supabase_client()
    if client is None:
        return _STATUS_DEFAULTS
    try:
        result = client.table("capacity_checkins_today").select("*").execute()
        if result.data:
            row = result.data[0]
            checkins = row.get("checkins_today", 0) or 0
            has_midday = bool(row.get("has_midday_checkin", False))
            return RecoveryStatus(
                # Kept on a 0-100 scale for downstream compatibility
                # (escalation_level, the LLM system-prompt bar) — real
                # binary signal (checked in today or not), not the old
                # weighted formula, whose inputs no longer exist.
                recovery_confidence=100 if checkins > 0 else 0,
                pulses_completed=checkins,
                pulses_missing=0,
                morning_done=checkins > 0,
                midday_done=has_midday,
                evening_done=False,
                confidence_label=row.get("checkin_label", "Unknown"),
                latest_energy=None,
                latest_nervous_system=row.get("latest_regulation_state"),
                latest_body_signals=None,
                latest_readiness=None,
                last_pulse_at=row.get("last_checkin_at"),
            )
    except Exception as exc:  # noqa: BLE001 - Supabase query surface is unpredictable, already logged, falls back to safe defaults
        log.error("[recovery-dispatcher] get_recovery_status failed: %s", exc)
    return _STATUS_DEFAULTS


# ── Message builders ──────────────────────────────────────────────────────────

_PULSE_LABELS = {
    "morning": "🌅 Morning Readiness",
    "midday":  "🌤 Midday Status",
    "evening": "🌃 Evening Recovery",
}

_PULSE_HINTS = {
    "morning": "Sets the posture for today's missions. Takes under 60 seconds.",
    "midday":  "Course correction checkpoint. How is capacity holding?",
    "evening": "Recovery completion loop. Close the day with intention.",
}


def _bar(pct: int) -> str:
    filled = int(pct / 10)
    return "█" * filled + "░" * (10 - filled)


def build_pulse_reminder(status: RecoveryStatus, pulse_type: str | None = None) -> str:
    """Build a calm, caring L1 pulse reminder message."""
    target = pulse_type or status.next_suggested_pulse or "morning"
    label  = _PULSE_LABELS.get(target, target.replace("_", " ").title())
    hint   = _PULSE_HINTS.get(target, "")

    done_str = " ".join([
        "🟣" if status.morning_done else "⚪",
        "🟣" if status.midday_done  else "⚪",
        "🟣" if status.evening_done else "⚪",
    ])

    lines = [
        f"📡 *Recovery Pulse — {_local_today()}*",
        "",
        f"Confidence: `{_bar(status.recovery_confidence)}` {status.recovery_confidence}%",
        f"Pulses: {done_str}  ({status.pulses_completed}/3 complete)",
        "",
        f"⏰ *Next up: {label}*",
        f"_{hint}_",
        "",
        "Log your pulse in the LCARS portal → Medical Bay → Recovery Pulse",
        "or use `/recovery-pulse` in Slack.",
        "",
        "_Missed pulses are information, not failure._",
    ]
    return "\n".join(lines)


def build_daily_summary(status: RecoveryStatus) -> str:
    """Build an end-of-day confidence summary message."""
    today = _local_today()
    done_str = " ".join([
        "✅" if status.morning_done else "❌",
        "✅" if status.midday_done  else "❌",
        "✅" if status.evening_done else "❌",
    ])
    lines = [
        f"📊 *Recovery Summary — {today}*",
        "",
        f"Confidence: `{_bar(status.recovery_confidence)}` {status.recovery_confidence}%",
        f"Pulses:  {done_str}",
        "         AM · Mid · PM",
        "",
        f"_{status.confidence_label}_",
    ]
    if status.latest_energy or status.latest_nervous_system or status.latest_body_signals:
        lines.append("")
        lines.append("*Latest signals:*")
        if status.latest_energy:          lines.append(f"• Capacity: {status.latest_energy.capitalize()}")
        if status.latest_nervous_system:  lines.append(f"• NS: {status.latest_nervous_system.capitalize()}")
        if status.latest_body_signals:    lines.append(f"• Body: {status.latest_body_signals.capitalize()}")
        if status.latest_readiness:       lines.append(f"• Readiness: {status.latest_readiness.capitalize()}")

    return "\n".join(lines)


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    """Standalone status preview: never sends Telegram messages."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    from dotenv import load_dotenv
    load_dotenv()

    status = get_recovery_status()
    print(build_daily_summary(status))
    print(f"\nEscalation level: {status.escalation_level}")
    if status.next_suggested_pulse:
        print("\n--- L1 Reminder preview ---")
        print(build_pulse_reminder(status))
