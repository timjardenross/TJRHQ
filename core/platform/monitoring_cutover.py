"""Cutover grace for the monitoring set (DB decision 3, 8 Dec 2026).

domain_heartbeats, domain_registry and verification_state move to the local store EMPTY: no hosted rows are copied. Right after
the cutover every domain therefore has no local proof of life, and domain_heartbeat_latest reports every one of them as
never_succeeded / is_stale, although the jobs are running normally. Without a grace the verification engine would report the
whole platform degraded until each domain next reports.

MONITORING_CUTOVER_AT (an ISO 8601 instant with a time zone, set by the routing drop-in when the move is installed) bounds that:
a domain with no local proof of life is *pending*, not stale, until its own expected_cadence_minutes + grace_period_minutes have
elapsed since the cutover. That is exactly the hosted rule applied as if each domain had last succeeded at the cutover instant,
so a domain that has not reported by the end of its own window is reported stale as usual. Once a domain has reported ok or
skipped locally the grace no longer applies to it. Unset, unparseable, naive or future values give no grace (fail loud: possible
false alarms, never hidden ones). The grace expires by itself; the variable can be removed once the longest window has passed.
"""
from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

ENV = "MONITORING_CUTOVER_AT"
log = logging.getLogger("monitoring-cutover")


def cutover_at(env: Mapping[str, str] | None = None) -> datetime | None:
    raw = ((os.environ if env is None else env).get(ENV) or "").strip()
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        log.warning("%s is not an ISO 8601 instant: no cutover grace applies", ENV)
        return None
    if value.tzinfo is None:
        log.warning("%s has no time zone: no cutover grace applies", ENV)
        return None
    return value


def window_end(cutover: datetime, cadence_minutes: Any, grace_minutes: Any) -> datetime:
    return cutover + timedelta(minutes=int(cadence_minutes) + int(grace_minutes))


def is_pending(row: Mapping[str, Any], cutover: datetime | None, now: datetime) -> bool:
    """True when this domain_heartbeat_latest row has no local proof of life yet and its own cadence+grace has not elapsed since
    the cutover. Needs expected_cadence_minutes and grace_period_minutes in the row; without them there is no grace."""
    if cutover is None or not row.get("never_succeeded") or now < cutover:
        return False
    try:
        return now < window_end(cutover, row["expected_cadence_minutes"], row["grace_period_minutes"])
    except (KeyError, TypeError, ValueError):
        return False
