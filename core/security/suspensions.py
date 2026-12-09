"""Principal-directed workload suspensions (8 Dec 2026 AI estate scope reduction).

A workload is suspended while its sentinel file exists under SUSPENSION_DIR. The location is fixed: no environment
variable or argument can move it or lift a suspension, so deploying code, restarting a service or changing configuration
does not reactivate anything. Lifting a suspension (deleting the file) is a Principal decision.

Fails closed: if the state cannot be established, the workload counts as suspended.
"""

from __future__ import annotations

import os

SUSPENSION_DIR = "/etc/tjrhq/suspensions"

# Known names, so a typo in a caller cannot silently check a file that will never exist.
WORKLOADS = frozenset({
    "health-signal-curation",
    "health-signal-synthesis",
    "commander-synthesis",
})


def is_suspended(workload: str) -> bool:
    if workload not in WORKLOADS:
        return True
    try:
        return os.path.lexists(os.path.join(SUSPENSION_DIR, workload))
    except Exception:  # noqa: BLE001 - cannot establish the state: treat as suspended
        return True


def suspended_message(workload: str) -> str:
    return f"Suspended: {workload} is suspended by Principal direction; nothing read, sent or classified"
