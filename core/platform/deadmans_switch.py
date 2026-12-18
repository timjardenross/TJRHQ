#!/usr/bin/env python3
"""External dead-man's switch (STARSHIP-REDESIGN.md §4.2 - "the watcher's
watcher").

Closes the "who watches the heartbeat monitor" hole: if
core/platform/verification_engine.py itself goes silent, nothing inside the
platform can be trusted to notice, because the thing that would normally
notice is the thing that's broken. This script is therefore deliberately
NOT part of the verification engine's own process or scheduler - it is a
separate systemd timer (deploy/deadmans-switch.timer), reads Supabase
directly (bypassing the command-centre backend entirely, so an app-tier
outage doesn't mask a verification-engine outage), and sends Telegram
directly via raw HTTP (no bot process, no shared library with the rest of
the platform) - the same minimal-dependency idiom already used by
core/coordination/command_bus.py's _telegram() and
core/platform/notification_service.py's _send_telegram(), copied here
rather than imported, so this script has the fewest possible failure modes
in common with whatever it might be alerting about.

Debounced via a small local state file (outputs/deadmans_switch_state.json)
so a prolonged outage sends one alert per cooldown window, not one per run.

Fail safe (DB decision 3, 8 Dec 2026): since the monitoring tables moved to
the local store, this switch reads them through the same router listener
mechanism the rest of the platform uses, so a router or local-store outage is
a common-mode failure for the verification engine and for this switch. A
failed read is therefore BLIND and alerts (debounced like any other blind
verdict); it used to return without alerting. Telegram is still sent
directly, never through the router. The only non-alerting gap is an EMPTY
verification_state inside the cutover window (MONITORING_CUTOVER_AT plus the
verification_engine domain's cadence+grace, 20 min): the local table starts
empty and the engine's first pass has not written yet. A failed read is never
covered by that window.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_STATE_FILE = _REPO_ROOT / "outputs" / "deadmans_switch_state.json"
_COOLDOWN_MINUTES = int(os.environ.get("DEADMANS_SWITCH_ALERT_COOLDOWN_MINUTES", "60"))


def _load_dotenv() -> None:
    env_path = _REPO_ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv()

_SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
_SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")


def _supabase_get(path: str, timeout: int = 10) -> list[dict[str, Any]]:
    if not _SUPABASE_URL or not _SUPABASE_KEY:
        raise RuntimeError("Supabase credentials not configured")
    url = f"{_SUPABASE_URL.rstrip('/')}/rest/v1/{path}"
    req = urllib.request.Request(
        url,
        headers={
            "apikey": _SUPABASE_KEY,
            "Authorization": f"Bearer {_SUPABASE_KEY}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
        parsed = json.loads(resp.read().decode("utf-8"))
    return parsed if isinstance(parsed, list) else [parsed]


def _send_telegram(text: str) -> tuple[bool, str | None]:
    try:
        from core.platform import quiet_delivery
    except Exception as exc:  # noqa: BLE001 - fail closed: without the quiet-delivery guard nothing is sent
        return False, f"quiet delivery guard unavailable, not sending: {type(exc).__name__}"
    if quiet_delivery.is_quiet():
        quiet_delivery.record_suppressed("telegram", len(text), "deadmans_switch")
        return False, quiet_delivery.SUPPRESSED_ERROR
    """Copy of core/platform/notification_service.py's _send_telegram(),
    deliberately duplicated rather than imported - see module docstring.

    2026-08-22, corrected same day: had a Markdown-escaping helper here
    (matching an earlier fix in notification_service.py) for legacy
    Telegram "Markdown" parse_mode's HTTP-400-on-unescaped-underscore
    bug - but real-device verification showed that escaping approach
    renders literal visible backslashes instead of being consumed, so it
    was replaced platform-wide with HTML parse_mode elsewhere. This file
    never uses any intentional formatting (no *bold*/`code` anywhere in
    its one message) - simplest and most robust fix here is to drop
    parse_mode entirely: Telegram sends plain text by default, which
    needs no escaping at all regardless of what `reason` (the only
    dynamic content this file ever sends) happens to contain."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    raw_ids = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "")
    chat_id = raw_ids.split(",")[0].strip() if raw_ids else os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return False, "missing TELEGRAM_BOT_TOKEN or chat id"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10):  # nosec B310 - url is api.telegram.org with a fixed path template, TELEGRAM_BOT_TOKEN is a trusted env credential - reviewed 2026-09-12
            return True, None
    except Exception as exc:  # noqa: BLE001 - Telegram send failure; error surfaced to caller in the returned tuple, not swallowed
        return False, f"{type(exc).__name__}: {exc}"


def _read_state() -> dict[str, Any]:
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - state file read; documented degrade-to-empty-state on any read/parse failure
        return {}


def _write_state(state: dict[str, Any]) -> None:
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except Exception:  # noqa: BLE001,S110 - already documented best-effort: a failed debounce write must not crash the dead-man's switch
        pass  # best-effort - a failed debounce write must not crash the switch


_DELIVERY_STATE_FILE = _REPO_ROOT / "outputs" / "delivery_alert_consumer_state.json"
_DELIVERY_ALERT_PREFIX = "[brief-delivery-degraded]"      # intelligence/delivery_degraded.ALERT_PREFIX (duplicated on purpose: no shared code)
_DELIVERY_ALERT_UNIT = "intelligence-scheduler.service"


def _read_delivery_alerts(since_epoch: int) -> list[str]:
    """Journal lines carrying the degraded-delivery prefix since ``since_epoch``. Raises if the journal cannot be read."""
    out = subprocess.run(          # fixed argv, no shell
        ["/usr/bin/journalctl", "-u", _DELIVERY_ALERT_UNIT, f"--since=@{since_epoch}", "--no-pager", "-o", "cat"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout
    return [line for line in out.splitlines() if _DELIVERY_ALERT_PREFIX in line]


def check_delivery_alerts(read=_read_delivery_alerts, send=None, now_epoch: int | None = None) -> dict[str, Any]:
    """Consume the delivery audit-store failure alerts: one Telegram notice per batch of new alerts (count only, never content).
    ``checked_at`` is the consumer heartbeat that verification_engine watches; it is written only when the journal was read and any
    notice was delivered, so a broken consumer goes stale instead of looking healthy. Never raises."""
    from datetime import datetime, timezone

    send = send or _send_telegram
    now_epoch = now_epoch or int(datetime.now(timezone.utc).timestamp())
    try:
        state = json.loads(_DELIVERY_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - first run or unreadable state: look back one hour
        state = {}
    since = int(state.get("since_epoch") or now_epoch - 3600)
    try:
        alerts = read(since)
    except Exception as exc:  # noqa: BLE001 - reported to the caller; heartbeat is deliberately not advanced
        return {"ok": False, "alerts": 0, "reason": type(exc).__name__}
    if alerts:
        ok, err = send(f"Brief delivery assurance: {len(alerts)} degraded-delivery alert(s) from the scheduler. "
                       "Delivery records may be incomplete. Check: journalctl -u intelligence-scheduler | grep brief-delivery-degraded")
        if not ok:
            return {"ok": False, "alerts": len(alerts), "reason": f"notice not sent: {err}"}
    try:
        _DELIVERY_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _DELIVERY_STATE_FILE.write_text(json.dumps({"since_epoch": now_epoch, "checked_at": now_epoch}), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - heartbeat not written: verification_engine will report the consumer as stale
        return {"ok": False, "alerts": len(alerts), "reason": type(exc).__name__}
    return {"ok": True, "alerts": len(alerts), "reason": None}


def _in_cutover_window(now, max_age_seconds: float) -> bool:
    """True inside [MONITORING_CUTOVER_AT, + max_age_seconds). Same rule as core/platform/monitoring_cutover.py, copied rather
    than imported (see the module docstring). Unset, unparseable, naive or future values give no window (fail loud)."""
    from datetime import datetime

    raw = os.environ.get("MONITORING_CUTOVER_AT", "").strip()
    try:
        cutover = datetime.fromisoformat(raw.replace("Z", "+00:00")) if raw else None
    except ValueError:
        return False
    if cutover is None or cutover.tzinfo is None:
        return False
    return 0 <= (now - cutover).total_seconds() < max_age_seconds


def check() -> dict[str, Any]:
    """Returns a report dict. Never raises - a switch that crashes silently
    defeats its own purpose, so every failure path is an explicit 'blind'
    verdict with a reason, not an exception."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)

    try:
        registry = _supabase_get(
            "domain_registry?domain_key=eq.verification_engine"
            "&select=expected_cadence_minutes,grace_period_minutes"
        )
        state_rows = _supabase_get(
            "verification_state?select=computed_at&order=computed_at.desc&limit=1"
        )
        read_error = None
    except Exception as exc:  # noqa: BLE001 - a failed read is a 'blind' verdict and alerts below (fail safe), never swallowed
        registry, state_rows, read_error = [], [], exc

    reg = registry[0] if registry else {"expected_cadence_minutes": 5, "grace_period_minutes": 15}
    max_age_seconds = (reg["expected_cadence_minutes"] + reg["grace_period_minutes"]) * 60
    pending = False

    if read_error is not None:
        # Router, local store or credentials unavailable: the engine cannot be verified, so this is blind and alerts.
        blind, reason = True, f"could not read the monitoring store ({type(read_error).__name__})"
    elif not state_rows and _in_cutover_window(now, max_age_seconds):
        blind, reason, pending = False, "no verification pass since the monitoring cutover yet", True
    elif not state_rows:
        blind, reason = True, "verification_state has never been written"
    else:
        computed_at = datetime.fromisoformat(state_rows[0]["computed_at"].replace("Z", "+00:00"))
        age_seconds = (now - computed_at).total_seconds()
        if age_seconds > max_age_seconds:
            blind, reason = True, f"last verification pass was {int(age_seconds / 60)} min ago"
        else:
            blind, reason = False, None

    debounce_state = _read_state()
    alerted = False

    if blind:
        last_alert = debounce_state.get("last_alert_sent_at")
        cooldown_elapsed = True
        if last_alert:
            last_alert_dt = datetime.fromisoformat(last_alert)
            cooldown_elapsed = (now - last_alert_dt).total_seconds() > (_COOLDOWN_MINUTES * 60)
        if cooldown_elapsed:
            ok, _err = _send_telegram(
                "I can't verify anything right now. "
                f"{reason}. Treat silence as unknown, not as calm."
            )
            alerted = ok
            if ok:
                debounce_state["last_alert_sent_at"] = now.isoformat()
                _write_state(debounce_state)
    else:
        # Recovered - clear the debounce so the next outage alerts immediately.
        if debounce_state.get("last_alert_sent_at"):
            _write_state({})

    return {"blind": blind, "reason": reason, "alerted": alerted, "pending": pending}


if __name__ == "__main__":
    report = check()
    report["delivery_alerts"] = check_delivery_alerts()
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report.get("blind") else 0)
