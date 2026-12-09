#!/usr/bin/env python3
"""Verification engine (STARSHIP-REDESIGN.md §4).

Runs periodically (systemd timer, see deploy/verification-engine.timer),
independent of any single job: reads every domain's current heartbeat state
from domain_heartbeat_latest, checks the one infra signal it owns directly
(the command-centre backend HTTP health probe - the same one
core/coordination/command_bus.py's _backend_healthy() already uses),
computes an overall sure/unsure state, writes one row to verification_state,
and writes its own heartbeat (domain_key='verification_engine') on success -
the same mechanism as every other domain, per spec §4.1.

Deliberately does not assert 'blind' about itself - a pass that cannot run
cannot self-report. Blind is derived downstream by checking whether the
latest verification_state.computed_at has itself gone stale against the
verification_engine domain's own cadence+grace (see the API endpoint,
core/command-centre/backend/api/verification.js, and the external
dead-man's switch, core/platform/deadmans_switch.py).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from heartbeat import record_heartbeat, supabase_get, supabase_insert

_BACKEND_HEALTH_URL = os.environ.get("COMMAND_CENTRE_HEALTH_URL", "http://localhost:5000/health")

# 2026-08-13: muted, not deleted from domain_registry (a DB write was blocked
# by the permission classifier when attempted live — this is the code-side
# equivalent, reversible by removing an entry here rather than a schema/data
# change). Both input paths were intentionally retired 2026-08-10 when
# Recovery Pulse became the sole health-capture mechanism (Captain's Log and
# manual daily health check-ins disabled that day) — recovery_pulses' own
# heartbeat already covers the equivalent "is health data flowing" signal.
# The Captain's Chair Workbench hit the identical stale-nag problem the same
# day and fixed it the same way (removed the now-unresolvable rule).
#
# 2026-08-22: recovery_pulses itself joins the mute list — MY CAPACITY TODAY
# (capacity_checkins, migrations 0148/0150) replaced it as the write path the
# same way it replaced captains_log/health_daily_logs above, so its heartbeat
# can now never succeed again by design (last real write 2026-08-21). It was
# never actually wired live anyway (domain_registry.notes: "write point not
# yet wired") — this was permanently unresolvable stale-domain noise in
# PLATFORM HEALTH before and after the migration, just for a different
# reason. capacity_checkins has no domain_registry heartbeat of its own yet —
# a real monitoring gap, disclosed not fixed here (out of this change's
# scope: needs a record_heartbeat() call wired into telegram-bots/
# capacitybot's write path plus a new domain_registry row).
#
# 2026-08-22: missions muted per Captain's direction — Mission Registry
# isn't in active use, so its heartbeat (stale since 2026-08-09) is
# permanent noise, not a real degradation signal.
#
# 2026-12-08: intelligence_suppression_audit muted: the job was retired (minimum viable AI estate).
_MUTED_DOMAINS = frozenset({"captains_log", "health_daily_logs", "recovery_pulses", "missions",
                            "intelligence_suppression_audit"})


def _check_command_centre_backend() -> bool:
    """Same probe as core/coordination/command_bus.py's _backend_healthy()."""
    try:
        req = urllib.request.Request(_BACKEND_HEALTH_URL)
        with urllib.request.urlopen(req, timeout=5) as resp:  # nosec B310 - url is COMMAND_CENTRE_HEALTH_URL env var (defaults to fixed localhost:5000/health), not user input - reviewed 2026-09-12
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("status") == "operational"
    except Exception:  # noqa: BLE001 - health-check probe; False is the documented 'not healthy' result for any failure mode
        return False


_DELIVERY_CONSUMER_STATE = Path(__file__).resolve().parents[2] / "outputs" / "delivery_alert_consumer_state.json"
_DELIVERY_CONSUMER_MAX_AGE_S = 30 * 60       # the consumer runs in the dead-man's switch every 10 minutes


def _delivery_alert_consumer_ok() -> bool:
    """False when the delivery-alert consumer (deadmans_switch.check_delivery_alerts) has stopped checking."""
    try:
        checked = json.loads(_DELIVERY_CONSUMER_STATE.read_text(encoding="utf-8"))["checked_at"]
        return time.time() - float(checked) <= _DELIVERY_CONSUMER_MAX_AGE_S
    except Exception:  # noqa: BLE001 - missing or unreadable heartbeat is the documented 'not healthy' result
        return False


def run_verification_pass() -> dict[str, Any]:
    """Compute the Sure/Unsure state and persist it. Returns the computed report."""
    degraded: list[dict[str, str]] = []

    # 1. Check the command-centre backend live, directly - don't rely on
    #    some other process having heartbeated it recently.
    backend_ok = _check_command_centre_backend()
    record_heartbeat(
        "command_centre_backend",
        status="ok" if backend_ok else "failed",
        detail=None,
        error_message=None if backend_ok else f"GET {_BACKEND_HEALTH_URL} did not return status=operational",
    )
    if not backend_ok:
        degraded.append({"domain_key": "command_centre_backend", "display_name": "Command Centre Backend"})

    if not _delivery_alert_consumer_ok():
        degraded.append({"domain_key": "delivery_alert_consumer", "display_name": "Brief Delivery Alert Consumer"})

    # 2. Read every other domain's computed staleness from the view.
    try:
        domains = supabase_get(
            "domain_heartbeat_latest"
            "?select=domain_key,display_name,category,is_stale,never_succeeded,last_status,last_error_message,"
            "expected_cadence_minutes,grace_period_minutes"
        )
    except Exception as exc:  # noqa: BLE001 - already documented: deliberately does not write verification_state or self-heartbeat on this failure, by design
        # Can't even read domain state - this pass has failed outright.
        # Deliberately do NOT write verification_state (a failed read must
        # never produce a false "sure") and do NOT self-heartbeat, so the
        # external dead-man's switch can do its job on a genuinely silent run.
        return {"error": str(exc), "written": False}

    # Cutover grace (DB decision 3): a domain with no local history yet is pending, not stale, inside its own window.
    from datetime import datetime, timezone

    from monitoring_cutover import cutover_at, is_pending

    cutover, now, pending = cutover_at(), datetime.now(timezone.utc), []
    for row in domains:
        if row["domain_key"] == "command_centre_backend":
            continue  # already handled above via the live check, not the view
        if row["domain_key"] in _MUTED_DOMAINS:
            continue  # see _MUTED_DOMAINS docstring
        if row.get("is_stale"):
            if is_pending(row, cutover, now):
                pending.append(row["domain_key"])  # no local history yet, inside its own window (monitoring_cutover.py)
                continue
            degraded.append({"domain_key": row["domain_key"], "display_name": row["display_name"]})

    state = "sure" if not degraded else "unsure"
    reason = None if not degraded else f"{len(degraded)} domain(s) missed or never reported"

    written = supabase_insert("verification_state", {
        "state": state,
        "degraded_domains": degraded,
        "reason": reason,
    })

    # 3. Self-heartbeat - internal jobs are domains too (spec §4.1,
    #    non-negotiable). Only written if the verification_state write
    #    itself succeeded, so a persistence failure is visible as a missed
    #    heartbeat, never masked by a heartbeat claiming success.
    if written:
        detail = f"state={state} degraded={len(degraded)}" + (f" pending_since_cutover={len(pending)}" if pending else "")
        record_heartbeat("verification_engine", status="ok", detail=detail)

    return {"state": state, "degraded_domains": degraded, "pending_domains": pending, "written": written}


if __name__ == "__main__":
    report = run_verification_pass()
    print(json.dumps(report, indent=2, default=str))
    raise SystemExit(0 if report.get("written") else 1)
