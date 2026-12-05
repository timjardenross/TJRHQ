"""Reservations against each provider account, under one file lock, settled to actual units.

A reservation that is never settled stays counted (it may have been spent). A failed call counts and stops its mandate until a person
records why running again is not a blind rerun. A payment stop stops the mandate for good and the account until a newer balance reading:
nothing is retried and no other account is tried. A missing or unreadable ledger refuses; it is never recreated silently."""
from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from intelligence.commissioning import config
from intelligence.commissioning.config import Refused

log = logging.getLogger("commissioning")

OUTCOMES = ("ok", "failed", "payment_stop")
_EPSILON = 1e-9
_KEYS = ("reservations", "stops", "halted", "unreviewed", "runs")


@dataclass(frozen=True)
class Reservation:
    id: str
    mandate_id: str
    provider: str
    account: str
    units: float
    purpose: str
    portfolio: str


def _path():
    return config.directory() / "ledger.json"


@contextlib.contextmanager
def locked():
    """The one lock for reservations and approvals. Not re-entrant."""
    folder = config.directory()
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(folder / "lock", os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise Refused(f"commissioning lock unavailable ({type(exc).__name__})") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if not all(isinstance(data[key], dict) for key in _KEYS):
            raise ValueError("shape")
        for row in data["reservations"].values():
            config.number(row["units"], "reserved units")
            if row["state"] not in ("held", "settled", "released"):
                raise ValueError("state")
            if row["state"] == "settled":
                config.number(row["actual"], "settled units")
            str(row["mandate"]), str(row["account"]), str(row["kind"]), int(row["run"])
    except FileNotFoundError:
        raise Refused("commissioning ledger is missing: restore it, or initialise it before the first mandate") from None
    except (OSError, ValueError, KeyError, TypeError, Refused) as exc:
        raise Refused(f"commissioning ledger cannot be read ({type(exc).__name__}): restore it") from None
    return data


def save(data: dict) -> None:
    temporary = _path().with_suffix(".tmp")
    try:
        fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, _path())
    except OSError as exc:
        raise Refused(f"commissioning ledger cannot be written ({type(exc).__name__})") from None


def init() -> None:
    """First use only. Refused once any mandate exists: a lost ledger is restored, never started again from nothing."""
    from intelligence.commissioning import records
    config.require_on()
    with locked():
        if _path().exists():
            raise Refused("the ledger already exists")
        if records.of_type("mandate"):
            raise Refused("mandates exist: restore the ledger instead of starting an empty one")
        save({key: {} for key in _KEYS})


def counted(row: dict) -> float:
    return 0.0 if row["state"] == "released" else float(row["actual"] if row["state"] == "settled" else row["units"])


def used(data: dict, mandate_id: str, account: str, run: int | None = None) -> float:
    return sum(counted(r) for r in data["reservations"].values()
               if r["mandate"] == mandate_id and r["account"] == account and (run is None or r["run"] == run))


def available(data: dict, name: str, settings: dict) -> float:
    """What research may still commit on an account: the balance reading, less everything committed since it, less the reserve floor."""
    committed = sum(counted(r) for r in data["reservations"].values() if r["account"] == name
                    and (r["state"] == "held" or datetime.fromisoformat(r.get("settled_at") or r["at"]) >= settings["as_of"]))
    return settings["balance"] - committed - settings["reserve_floor"]


def stopped(data: dict, name: str, settings: dict) -> bool:
    at = data["stops"].get(name)
    return bool(at) and settings["as_of"] <= datetime.fromisoformat(at)


def blocked(data: dict, mandate_id: str) -> str:
    if why := data["halted"].get(mandate_id):
        return f"mandate halted: {why}"
    if mandate_id in data["unreviewed"]:
        return "a failed call has not been reviewed: no blind rerun"
    return ""


def month_used(data: dict, name: str, now: datetime) -> float:
    """Everything counted on an account this calendar month (UTC), whoever booked it. A held reservation always counts."""
    month = now.astimezone(timezone.utc).strftime("%Y-%m")
    return sum(counted(r) for r in data["reservations"].values()
               if r["account"] == name and (r["state"] == "held" or str(r.get("at", ""))[:7] == month))


def fixed_limits(mandate: dict, name: str, settings: dict) -> dict:
    """PDB_P3_STANDING_LIMITS: the configuration may tighten an approved mandate's limits, never widen them."""
    if not config.flag(config.STANDING_FLAG):
        return settings
    out = dict(settings)
    for key, value in mandate["limits"]["accounts"].get(name, {}).items():
        out[key] = min(out.get(key, value), config.number(value, f"approved {key}"))
    return out


def per_call(mandate_id: str, name: str, now: datetime | None = None) -> float:
    """The most one call under this mandate may reserve on the account."""
    from intelligence.commissioning import records
    settings = config.account(name, now)
    if not config.flag(config.STANDING_FLAG):
        return settings["per_call"]
    return fixed_limits(records.live_mandate(mandate_id, now=now), name, settings)["per_call"]


def _permit_month(data: dict, name: str, settings: dict, units: float, now: datetime) -> None:
    if config.flag(config.CAPS_FLAG) and month_used(data, name, now) + units > settings["monthly"] + _EPSILON:
        raise Refused(f"over the monthly limit of {settings['monthly']:g} on {name}")


def _permit(data: dict | None, mandate_id: str, purpose: str, name: str, units: float, now: datetime) -> tuple[dict, dict, int]:
    """(ledger, account settings, run) when ``units`` may be committed now, else Refused. Books nothing. Call under ``locked``."""
    from intelligence.commissioning import records
    mandate = records.live_mandate(mandate_id, now=now)
    if purpose not in mandate["purposes"]:
        raise Refused(f"out of scope: purpose {purpose!r} is not in the mandate")
    if name not in mandate["ceilings"]:
        raise Refused(f"out of scope: account {name} is not in the mandate")
    settings = fixed_limits(mandate, name, config.account(name, now))
    data = load() if data is None else data
    if (config.flag(config.CAPS_FLAG) or config.flag(config.STANDING_FLAG)) and units > settings["per_call"] + _EPSILON:
        raise Refused(f"over the per-call limit of {settings['per_call']:g} on {name}")
    if why := blocked(data, mandate_id):
        raise Refused(why)
    if stopped(data, name, settings):
        raise Refused(f"{name} is stopped after a payment refusal: reconcile its balance first")
    ceiling = min(config.number(mandate["ceilings"][name], "mandate ceiling"), settings["max_mandate_units"])
    if used(data, mandate_id, name) + units > ceiling + _EPSILON:
        raise Refused(f"over ceiling: {used(data, mandate_id, name):g} used of {ceiling:g} on {name}")
    run = int(data["runs"].get(mandate_id, 0))
    if (cap := settings.get("per_investigation")) is not None:
        spent = used(data, mandate_id, name, None if mandate["kind"] == "individual" else run)
        if spent + units > cap + _EPSILON:
            raise Refused(f"over the investigation limit of {cap:g} on {name}")
    if config.flag(config.CAPS_FLAG) and used(data, mandate_id, name, run) + units > settings["per_run"] + _EPSILON:
        raise Refused(f"over the per-run limit of {settings['per_run']:g} on {name}")
    _permit_month(data, name, settings, units, now)
    free = available(data, name, settings)
    if units > free + _EPSILON:
        raise Refused(f"insufficient balance on {name} above the reserve floor ({max(free, 0):g} free)")
    depth = config.depth(mandate["depth"])[settings["kind"]]
    if config.flag(config.STANDING_FLAG):
        depth = min(depth, mandate["limits"]["depth"][settings["kind"]])
    calls = sum(1 for r in data["reservations"].values()
                if r["mandate"] == mandate_id and r["run"] == run and r["kind"] == settings["kind"] and r["state"] != "released")
    if calls + 1 > depth:
        raise Refused(f"over the {mandate['depth']} depth limit of {settings['kind']} calls for one run")
    return data, settings, run


def check(mandate_id: str, *, purpose: str, provider: str, account: str, units: float = 0.0, now: datetime | None = None) -> None:
    """Whether the next call (at least the account's ``per_call``) would be authorised. NON-BOOKING: only the enforcement point reserves.
    Stricter than ``authorise`` for a caller that sends one call at a time: a reservation still held in this run is an unknown outcome."""
    config.require_on()
    now = now or datetime.now(timezone.utc)
    name = f"{provider}/{account}"
    units = max(config.number(units, "units"), per_call(mandate_id, name, now))
    with locked():
        data, _, run = _permit(None, mandate_id, purpose, name, units, now)
        if any(r["mandate"] == mandate_id and r["run"] == run and r["state"] == "held" for r in data["reservations"].values()):
            raise Refused("an earlier call is not settled: its outcome is unknown")


def check_new_run(mandate_id: str) -> None:
    """Refuses to start a run while the last one has booked use and no recorded outcome. Without this the next run would share its
    depth limits and stop part-way, after spending. Books nothing."""
    config.require_on()
    with locked():
        data = load()
        run = int(data["runs"].get(mandate_id, 0))
        if any(r["mandate"] == mandate_id and r["run"] == run and r["state"] != "released" for r in data["reservations"].values()):
            raise Refused("the last run has no recorded outcome: record what changed before another")


def authorise(mandate_id: str, *, purpose: str, provider: str, account: str, units: float, now: datetime | None = None) -> Reservation:
    config.require_on()
    now = now or datetime.now(timezone.utc)
    name = f"{provider}/{account}"
    units = config.number(units, "units")
    if units <= 0:
        raise Refused("units must be above zero")
    with locked():
        data, settings, run = _permit(None, mandate_id, purpose, name, units, now)
        key = f"RES-{uuid.uuid4().hex[:16]}"
        data["reservations"][key] = {"mandate": mandate_id, "account": name, "units": units, "purpose": purpose, "kind": settings["kind"],
                                     "portfolio": settings["portfolio"], "run": run, "state": "held", "at": now.isoformat()}
        save(data)
    return Reservation(key, mandate_id, provider, account, units, purpose, settings["portfolio"])


def draw(provider: str, account: str, *, units: float | None = None, purpose: str = "collection",
         now: datetime | None = None) -> Reservation:
    """A metered call that belongs to no mandate (platform collection), held to the account's reading, reserve floor and per-call limit
    in the same ledger as research. Units default to the configured per-call worst case. Confers no research authority."""
    now = now or datetime.now(timezone.utc)
    name = f"{provider}/{account}"
    with locked():
        settings = config.account(name, now)
        units = settings["per_call"] if units is None else config.number(units, "units")
        if units <= 0 or units > settings["per_call"] + _EPSILON:
            raise Refused(f"over the per-call limit of {settings['per_call']:g} on {name}")
        data = load()
        if stopped(data, name, settings):
            raise Refused(f"{name} is stopped after a payment refusal: reconcile its balance first")
        _permit_month(data, name, settings, units, now)
        free = available(data, name, settings)
        if units > free + _EPSILON:
            raise Refused(f"insufficient balance on {name} above the reserve floor ({max(free, 0):g} free)")
        key = f"RES-{uuid.uuid4().hex[:16]}"
        data["reservations"][key] = {"mandate": purpose, "account": name, "units": units, "purpose": purpose, "kind": settings["kind"],
                                     "portfolio": settings["portfolio"], "run": 0, "state": "held", "at": now.isoformat()}
        save(data)
    return Reservation(key, purpose, provider, account, units, purpose, settings["portfolio"])


def held() -> dict[str, dict]:
    """Reservations with no recorded outcome. Each stays counted in full until a person settles it."""
    return {key: row for key, row in load()["reservations"].items() if row["state"] == "held"}


def _held(data: dict, reservation_id: str) -> dict:
    row = data["reservations"].get(reservation_id)
    if not row or row["state"] != "held":
        raise Refused("no held reservation by that id")
    return row


def settle(reservation_id: str, actual_units: float | None, outcome: str = "ok", *, now: datetime | None = None) -> None:
    """Book what was used. ``None`` means unknown: the whole reservation counts. Never depends on flags or configuration."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome is one of {OUTCOMES}")
    now = now or datetime.now(timezone.utc)
    with locked():
        data = load()
        row = _held(data, reservation_id)
        actual = row["units"] if actual_units is None else config.number(actual_units, "actual units")
        row.update(state="settled", actual=actual, outcome=outcome, settled_at=now.isoformat(), estimated=actual_units is None)
        mandate_id = row["mandate"]
        if actual > row["units"] + _EPSILON:
            data["halted"][mandate_id] = f"{row['account']} used {actual:g} against a reservation of {row['units']:g}"
        if outcome == "payment_stop":
            data["halted"][mandate_id] = f"payment stop on {row['account']}"
            data["stops"][row["account"]] = now.isoformat()
        elif outcome == "failed":
            data["unreviewed"][mandate_id] = reservation_id
        save(data)


def release(reservation_id: str) -> None:
    """Only for a call that was never sent."""
    with locked():
        data = load()
        _held(data, reservation_id)["state"] = "released"
        save(data)


def reconcile(name: str, provider_remaining: float, *, now: datetime | None = None) -> dict:
    """The provider's own remaining figure against what the configured reading less booked use predicts. A report; changes nothing."""
    settings = config.account(name, now)
    data = load()
    expected = available(data, name, {**settings, "reserve_floor": 0.0})
    remaining = config.number(provider_remaining, "provider figure")
    return {"account": name, "expected_remaining": round(expected, 6), "provider_remaining": remaining,
            "unexplained": round(expected - remaining, 6)}
