"""Paid-model authority, external eligibility and stage routing (flag ``PDB_P3_PAID_AUTHORITY_REQUIRED``, default OFF).

A deployment safeguard, meant to be ON at activation. With it on, nothing is paid for without a live mandate that grants a paid
ceiling or an operator allowance for that task, and a free key never makes a task eligible. Configuration is the commissioning file
(``PDB_P3_COMMISSIONING_CONFIG``); anything unset or unreadable refuses.

    "accounts": {"gemini/paid": {"reserve_floor": N, "per_call": N, ...}}     US dollars: protected reserve, most one call may cost
    "paid_authority": {"task_allowance_usd": {"<router task>": N},            month to date per task; absent means zero
                       "approved_for_internal": ["<external provider>"],       may be sent internal data; none is approved
                       "stage_routes": {"<research stage>": {"route": "deterministic"|"local"|"free"|"paid",
                                                             "model": "<local model>", "max_chars": N}}}

The monthly ceiling stays ``GEMINI_MONTHLY_CEILING_USD``. Choosing a local route says nothing about its quality.
"""
from __future__ import annotations

import os

FLAG = "PDB_P3_PAID_AUTHORITY_REQUIRED"
CAPS_FLAG = "PDB_P3_SPEND_CAPS"              # worst case reserved before the call; implies paid authority
CLOSE_FLAG = "PDB_P3_CLOSE_BYPASSES"         # default-refuse the bypasses; implies paid authority
PUBLIC = "public-source"
INTERNAL = "internal-records"          # internal records and the owner's priorities; also anything unclassified
ROUTES = ("deterministic", "local", "free", "paid")
LOCAL_MODEL = "qwen3:8b"  # 8 Dec 2026: gemma3:4b retired (two core local models)
LOCAL_MAX_CHARS = 12000                # longer prompts are deferred: the local runtime would truncate them silently


class PaidRefused(RuntimeError):
    """Not sent: deferred or refused. The message always starts "paid authority:" so callers do not retry."""

    outcome = "not_sent"

    def __init__(self, why: str):
        super().__init__(f"paid authority: {why}")


def _on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def caps() -> bool:
    return _on(CAPS_FLAG)


def closed() -> bool:
    return _on(CLOSE_FLAG)


def required() -> bool:
    return _on(FLAG) or caps() or closed()


def _config() -> dict:
    from intelligence.commissioning import config
    try:
        return config.load()
    except config.Refused as exc:
        raise PaidRefused(str(exc)) from None


def _section() -> dict:
    held = _config().get("paid_authority")
    return held if isinstance(held, dict) else {}


def may_send(provider: str, data_class: str) -> bool:
    """Whether a free external provider may receive this class of data. Fails closed."""
    if data_class == PUBLIC:
        return True
    try:
        approved = _section().get("approved_for_internal")
    except PaidRefused:
        return False
    return isinstance(approved, list) and provider in approved


def limits(task: str) -> tuple[float, float, float]:
    """(most one call may cost, protected reserve, this task's operator allowance), US dollars."""
    from intelligence.commissioning import config
    data = _config()
    account = (data.get("accounts") or {}).get("gemini/paid") or {}
    allowances = (data.get("paid_authority") or {}).get("task_allowance_usd") or {}
    try:
        per_call = config.number(account.get("per_call"), "gemini/paid per_call")
        reserve = config.number(account.get("reserve_floor"), "gemini/paid reserve_floor")
        allowance = config.number(allowances.get(task, 0), f"{task} allowance")
    except config.Refused as exc:
        raise PaidRefused(str(exc)) from None
    return per_call, reserve, allowance


def stage_route(stage: str) -> dict:
    """The configured route for one research stage; "paid" (still needing authority) when none is set."""
    held = (_section().get("stage_routes") or {}).get(stage) or {"route": "paid"}
    if not isinstance(held, dict) or held.get("route") not in ROUTES:
        raise PaidRefused(f"stage {stage} has no usable route")
    return {"model": LOCAL_MODEL, "max_chars": LOCAL_MAX_CHARS, **held}
