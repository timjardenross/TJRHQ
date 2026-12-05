"""Quiet delivery: one explicit, fail-closed switch that stops every outbound
notification (Telegram, Apprise, Resend email) at the send layer.

When quiet mode is ON, each sender logs that it suppressed the send and
returns WITHOUT any network call. The caller still gets a normal "not sent"
result, so the brief/alert text is still generated and persisted; only the
transmission is skipped.

Switch (quiet is ON when EITHER holds):
  1. Sentinel file ``<repo>/QUIET_DELIVERY`` exists. This is the mechanism of
     record. Production runs through Infisical wrappers that overwrite the
     process environment, so an environment variable set in a systemd drop-in
     (or before the wrapper) can be replaced by an Infisical value. A file on
     disk is not overwritten by any wrapper. The file is git-ignored.
  2. Environment ``QUIET_DELIVERY`` is set to anything other than
     0/false/no/off (case-insensitive, surrounding whitespace ignored). An
     empty value counts as ON. Convenient for scratch runs; NOT Infisical-proof
     (an Infisical ``QUIET_DELIVERY=0`` would turn it off, though the sentinel
     would still hold).

Fail closed: if either check cannot be performed (the environment or the
sentinel cannot be read, e.g. PermissionError), quiet is ON. Unset or explicitly
off in both places means normal delivery.
"""

from __future__ import annotations

import logging
import os
import threading
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("quiet-delivery")

ENV_NAME = "QUIET_DELIVERY"
SENTINEL = Path(__file__).resolve().parents[2] / "QUIET_DELIVERY"
SUPPRESSED_ERROR = "quiet_delivery: suppressed, no send attempted"
_OFF_VALUES = frozenset({"0", "false", "no", "off"})

_suppressed: deque = deque(maxlen=500)
_lock = threading.Lock()


def is_quiet() -> bool:
    """True when sends must be suppressed. Never raises; any read failure means True."""
    try:
        raw = os.environ.get(ENV_NAME)
        if raw is not None and raw.strip().lower() not in _OFF_VALUES:
            return True
        return bool(SENTINEL.exists())
    except Exception:  # noqa: BLE001 - fail closed: an unreadable switch suppresses sends
        return True


def record_suppressed(channel: str, chars: int, detail: str | None = None) -> None:
    """Log and remember one suppressed send. Records the channel and length only, never the body."""
    entry = {
        "channel": channel,
        "chars": int(chars),
        "detail": detail,
        "at": datetime.now(UTC).isoformat(),
    }
    with _lock:
        _suppressed.append(entry)
    log.warning(
        "[quiet-delivery] SUPPRESSED %s send (%d chars, no network call)%s",
        channel,
        chars,
        f": {detail}" if detail else "",
    )


def suppressed_log() -> list[dict]:
    """In-process record of suppressed sends, oldest first."""
    with _lock:
        return list(_suppressed)


def clear_suppressed_log() -> None:
    with _lock:
        _suppressed.clear()
