"""Emergency alert sources the platform must not collect (publisher prohibits or refuses automated collection).

A blocked source is never fetched, none of its stored alerts is expired and nothing is emailed about it.
EMERGENCY_ALERTS_BLOCKED_SOURCES replaces the default list (comma-separated source keys); unset or empty = the
default, "none" = nothing blocked. Read per run.
"""

from __future__ import annotations

import os

DEFAULT_BLOCKED_SOURCES = frozenset({
    "bom_act", "bom_nsw", "bom_nt", "bom_qld", "bom_sa", "bom_tas", "bom_vic", "bom_wa",
    "sa_cfs", "wa_dfes",
})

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
    return frozenset(key.strip() for key in raw.split(",") if key.strip())
