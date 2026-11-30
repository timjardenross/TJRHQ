"""Emergency alert sources the platform must not collect (publisher prohibits or refuses automated collection).

A blocked source is never fetched, none of its stored alerts is expired and nothing is emailed about it.
EMERGENCY_ALERTS_BLOCKED_SOURCES replaces the default list (comma-separated source keys); unset or empty = the
default, "none" = nothing blocked. A key that is not a known source fails closed: the default list stays blocked.
Read per run.

alert_currency() is the one rule for whether a stored alert may be presented as current. The portal's copy of these
lists and the limit is lcars-portal/src/lib/alertSourceControls.ts (tests/test_alert_currency.py keeps them equal).
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

KNOWN_SOURCES = frozenset({
    "act_esa", "bom_act", "bom_nsw", "bom_nt", "bom_qld", "bom_sa", "bom_tas", "bom_vic", "bom_wa",
    "nsw_rfs", "nt_securent", "qld_fire", "sa_cfs", "tas_fire", "vic_emergency", "wa_dfes",
})

# Collection runs every 15 minutes; three missed runs and the stored alert can no longer be vouched for.
STALE_AFTER = timedelta(minutes=45)
# A last-seen time further ahead than this was not observed by our clock and proves nothing.
CLOCK_SKEW = timedelta(minutes=5)

# wa_dfes left on 2026-11-30: only the designated Emergency WA feeds, as its Terms of Use allow (wa_dfes.py).
# bom_* left this list on 2026-11-30: read from the Bureau's anonymous FTP service (bom_ftp.py), not its website.
# sa_cfs left on 2026-11-30: read from Alert SA's combined feed (sa_cfs.py), not the host that bars automated clients.
DEFAULT_BLOCKED_SOURCES: frozenset[str] = frozenset()

NOT_COLLECTED_DETAIL = (
    "Not collected: this publisher does not permit automated collection. Nothing here says whether its warnings are "
    "current or over - use the official warning services."
)


def blocked_sources() -> frozenset[str]:
    raw = os.environ.get("EMERGENCY_ALERTS_BLOCKED_SOURCES", "").strip().lower()
    if not raw:
        return DEFAULT_BLOCKED_SOURCES
    if raw == "none":
        return frozenset()
    keys = frozenset(key.strip() for key in raw.split(",") if key.strip())
    unknown = keys - KNOWN_SOURCES
    if unknown or not keys:
        log.error("EMERGENCY_ALERTS_BLOCKED_SOURCES has unknown source key(s) %s - keeping the default list blocked",
                  ", ".join(sorted(unknown)) or repr(raw))
        return DEFAULT_BLOCKED_SOURCES | (keys & KNOWN_SOURCES)
    return keys


def _when(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def alert_currency(row: dict, now: datetime | None = None, blocked: frozenset[str] | None = None) -> str:
    """"current", or why a stored is_active alert must not be shown as current: "blocked" (source not collected),
    "expired" (past its own expiry) or "unverified" (source missing or unknown, not seen within STALE_AFTER, seen in
    the future, or a time that cannot be read)."""
    now = now or datetime.now(timezone.utc)
    if row.get("source_key") in (blocked_sources() if blocked is None else blocked):
        return "blocked"
    if row.get("source_key") not in KNOWN_SOURCES:
        return "unverified"
    if row.get("expiry"):
        expiry = _when(row["expiry"])
        if expiry is None:
            return "unverified"
        if expiry <= now:
            return "expired"
    seen = _when(row.get("last_seen_at"))
    return "current" if seen is not None and -CLOCK_SKEW <= now - seen <= STALE_AFTER else "unverified"


def current_alerts(rows: list[dict], now: datetime | None = None) -> tuple[list[dict], int]:
    """(the current rows, how many of collected sources were left out as expired or unverified)."""
    now = now or datetime.now(timezone.utc)
    blocked = blocked_sources()
    verdicts = [(row, alert_currency(row, now, blocked)) for row in rows]
    return [r for r, v in verdicts if v == "current"], sum(v in ("expired", "unverified") for _r, v in verdicts)


def current_filter(now: datetime | None = None) -> str:
    """The same rule (minus blocked sources) as PostgREST query parameters."""
    now = now or datetime.now(timezone.utc)

    def stamp(when):
        return when.strftime("%Y-%m-%dT%H:%M:%SZ")

    return (f"&last_seen_at=gte.{stamp(now - STALE_AFTER)}&last_seen_at=lte.{stamp(now + CLOCK_SKEW)}"
            f"&source_key=in.({','.join(sorted(KNOWN_SOURCES))})&or=(expiry.is.null,expiry.gt.{stamp(now)})")


def not_collected_text() -> str | None:
    """Plain words for which official sources are not collected, or None when all are."""
    blocked = blocked_sources()
    if not blocked:
        return None
    names = []
    bom = sorted(key[4:].upper() for key in blocked if key.startswith("bom_"))
    if bom:
        names.append(f"BOM weather warnings ({', '.join(bom)})")
    names += sorted(key.replace("_", " ").upper() for key in blocked if not key.startswith("bom_"))
    return f"Not collected: {', '.join(names)}. This is not an all-clear for them: check the official warning services."


def unverified_text(count: int) -> str | None:
    if not count:
        return None
    noun = "alert is" if count == 1 else "alerts are"
    return (f"{count} stored {noun} past expiry or not recently verified and not shown as current. "
            "This is not an all-clear: check the official warning services.")
