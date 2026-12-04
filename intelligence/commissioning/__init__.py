"""Commissioned investigation: proposal -> approval -> bounded reservations -> outcome (flag ``PDB_P3_COMMISSIONING``, default OFF).

For other builders:

    reservation = authorise(mandate_id, purpose=..., provider=..., account=..., units=...)   # raises Refused
    settle(reservation.id, actual_units, outcome)      # outcome: "ok" | "failed" | "payment_stop"; actual None = unknown, counted in full
    release(reservation.id)                            # only if nothing was sent
    check(mandate_id, purpose=..., provider=..., account=...)         # same refusals, books nothing: for a caller of an enforcing service
    check_new_run(mandate_id)                          # before a run's first call: the last run's outcome must be recorded

``settle`` and ``release`` accept the Reservation or its id. Never retry on Refused and never try another account."""
from __future__ import annotations

from intelligence.commissioning import ledger
from intelligence.commissioning.config import Refused, flag
from intelligence.commissioning.ledger import (
    Reservation,
    authorise,
    check,
    check_new_run,
)

__all__ = ["Refused", "Reservation", "authorise", "check", "check_new_run", "flag", "release", "settle"]


def settle(reservation_id, actual_units: float | None, outcome: str = "ok") -> None:
    ledger.settle(getattr(reservation_id, "id", reservation_id), actual_units, outcome)


def release(reservation_id) -> None:
    ledger.release(getattr(reservation_id, "id", reservation_id))
