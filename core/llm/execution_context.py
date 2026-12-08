"""Execution identity for the production model-call ledger (8 Dec 2026 test-log isolation).

core/model-router/call_log.jsonl is the production execution ledger. Test and development runs had been appending
fixture rows to it (1,007 rows since 12 Sep), which made the ledger unreliable as evidence. A process counts as
production only when BOTH hold:
- the kernel places it in a systemd service cgroup (/proc/self/cgroup ends in ".service"), which a test or shell
  process cannot claim without root and an explicit cgroup move; and
- systemd's INVOCATION_ID is present (set by systemd for every unit invocation).
An environment variable alone (which a test can set) is never sufficient. Any process running under pytest is never
production, whatever else holds. Every other process writes to the non-production ledger beside the production one, so
nothing is lost and nothing is mixed. Stdlib only; never raises.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PRODUCTION = "production"
NON_PRODUCTION = "non-production"
NON_PRODUCTION_NAME = "call_log.nonproduction.jsonl"


def _service_cgroup(cgroup_file: str = "/proc/self/cgroup") -> str:
    try:
        for line in Path(cgroup_file).read_text(encoding="utf-8").splitlines():
            path = line.split(":", 2)[-1].strip()
            if path.endswith(".service"):
                return path
    except Exception:  # noqa: BLE001 - unreadable identity: not production
        return ""
    return ""


def under_test() -> bool:
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def context(cgroup_file: str = "/proc/self/cgroup") -> str:
    if under_test():
        return NON_PRODUCTION
    if not os.environ.get("INVOCATION_ID"):
        return NON_PRODUCTION
    return PRODUCTION if _service_cgroup(cgroup_file) else NON_PRODUCTION


def ledger_path(production_path: Path) -> Path:
    """The ledger this process may write: the production file only for a production process."""
    return production_path if context() == PRODUCTION else production_path.with_name(NON_PRODUCTION_NAME)
