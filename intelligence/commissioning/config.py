"""Flags, locations and numbers. No ceiling, floor, balance or depth limit has a default: unset means refuse (D7: not yet approved).

Configuration is one JSON file named by ``PDB_P3_COMMISSIONING_CONFIG``:

    {"accounts": {"<provider>/<account>": {"kind": "model"|"search", "portfolio": "core"|"strategic"|"exploration"|"reserve",
                  "balance": N, "balance_as_of": "ISO time with zone", "balance_max_age_hours": N, "reserve_floor": N,
                  "max_mandate_units": N, "per_call": N, "per_investigation_units": N (optional)}},
     "depth_presets": {"targeted"|"standard"|"deep": {"model_calls": N, "searches": N}}}

Units are the provider's own (credits; US dollars for a model account) and are never converted between accounts. ``balance`` is a
dated reading of the provider's remaining figure, entered by a person.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

FLAG = "PDB_P3_COMMISSIONING"
CAPS_FLAG = "PDB_P3_SPEND_CAPS"                 # per-call, per-run and monthly limits refused before the call
STANDING_FLAG = "PDB_P3_STANDING_LIMITS"        # longest mandate; limits fixed at approval
CONFIG_ENV = "PDB_P3_COMMISSIONING_CONFIG"
DIR_ENV = "PDB_P3_COMMISSIONING_DIR"
DEFAULT_DIR = "/var/lib/tjrhq/commissioning"
KINDS = ("model", "search")
PORTFOLIOS = ("core", "strategic", "exploration", "reserve")
DEPTHS = ("targeted", "standard", "deep")
_NUMBERS = ("balance", "balance_max_age_hours", "reserve_floor", "max_mandate_units", "per_call")
_CAPS = (("per_run", "per_run_units"), ("monthly", "monthly_units"))      # required with PDB_P3_SPEND_CAPS


class Refused(RuntimeError):
    """Not authorised, or authority cannot be established. Nothing may be spent."""


def flag(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in ("1", "true", "yes", "on")


def require_on() -> None:
    if not flag(FLAG):
        raise Refused("commissioning is off")


def directory() -> Path:
    return Path(os.environ.get(DIR_ENV) or DEFAULT_DIR)


def number(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise Refused(f"{what} is not set to a usable number")
    return float(value)


def load() -> dict:
    path = os.environ.get(CONFIG_ENV, "").strip()
    if not path:
        raise Refused("no commissioning configuration is set: ceilings and floors are unapproved")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"commissioning configuration cannot be read ({type(exc).__name__})") from None
    if not isinstance(data, dict):
        raise Refused("commissioning configuration is not an object")
    return data


def account(name: str, now: datetime | None = None) -> dict:
    """One account's settings, complete and current, or a refusal."""
    held = (load().get("accounts") or {}).get(name)
    if not isinstance(held, dict):
        raise Refused(f"account {name} is not configured")
    out = {key: number(held.get(key), f"{name} {key}") for key in _NUMBERS}
    if held.get("kind") not in KINDS:
        raise Refused(f"{name} kind is not set")
    if held.get("portfolio") not in PORTFOLIOS:
        raise Refused(f"{name} portfolio tag is not set")
    try:
        as_of = datetime.fromisoformat(str(held.get("balance_as_of")))
        if as_of.tzinfo is None:
            raise ValueError
    except ValueError:
        raise Refused(f"{name} balance_as_of is not a time with a zone") from None
    now = now or datetime.now(timezone.utc)
    if as_of > now:
        raise Refused(f"{name} balance reading is dated in the future")
    if now - as_of > timedelta(hours=out["balance_max_age_hours"]):
        raise Refused(f"{name} balance reading is out of date: reconcile it with the provider")
    if out["per_call"] <= 0:
        raise Refused(f"{name} per_call must be above zero")
    if "per_investigation_units" in held:       # optional: one individual investigation, or one run of a standing mandate
        out["per_investigation"] = number(held["per_investigation_units"], f"{name} per_investigation_units")
    if flag(CAPS_FLAG):
        for key, field in _CAPS:
            out[key] = number(held.get(field), f"{name} {field}")
    return {**out, "kind": held["kind"], "portfolio": held["portfolio"], "as_of": as_of}


def max_mandate_days() -> int:
    return int(number(load().get("max_mandate_days"), "max_mandate_days"))


def depth(name: str) -> dict:
    held = (load().get("depth_presets") or {}).get(name)
    if not isinstance(held, dict):
        raise Refused(f"depth preset {name} is not configured")
    return {kind: number(held.get(key), f"{name} {key}") for kind, key in (("model", "model_calls"), ("search", "searches"))}
