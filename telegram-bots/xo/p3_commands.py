"""Pull-only Priority 3 reading from XO. Nothing is sent unasked, nothing is scheduled, and silence records nothing.

  /sample   (PDB_P3_EVALUATION)   this week's rejected or suppressed items; ``/sample N wanted|not_needed [note]`` rates one
  /audit    (PDB_P3_EVALUATION)   this month's claims with their sources; ``/audit CLAIM_ID VERDICT [note]`` records a check
  /improvements (PDB_P3_EVALUATION) waiting improvement proposals; ``ID accept`` or ``ID reject REASON``; nothing is applied
  /learning (PDB_P3_LEARNING_V1)  overdue indicators, forecasts, coverage changes and recurring patterns (read only)

With a flag off its commands are not registered and the intelligence modules are not imported. No model or research is called.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timezone

from core.platform.telegram_access import is_allowed

log = logging.getLogger("p3_commands")

EVALUATION_FLAG = "PDB_P3_EVALUATION"
LEARNING_FLAG = "PDB_P3_LEARNING_V1"
_WEEK = re.compile(r"^\d{4}-W\d{2}$")
_CHUNK = 3900
_owner: int | None = None


def _on(flag: str) -> bool:
    return os.environ.get(flag, "").strip().lower() in ("1", "true", "yes", "on")


def _rows():
    from intelligence import captains_brief as cb
    from intelligence import p3_evaluation as pe

    return pe.load_sample_rows(cb._sb_request)                # SELECT only; source permissions applied


def sample_reply(args: list[str]) -> str:
    from intelligence import judgements as jd
    from intelligence import p3_evaluation as pe

    register, now = jd.Register(), datetime.now(timezone.utc)
    week = pe.week_key(now)
    if args:
        if _WEEK.match(args[0]):
            week, args = args[0], args[1:]
        if len(args) < 2 or not args[0].isdigit():
            return "Use /sample, or /sample NUMBER wanted|not_needed [note]."
        try:
            pe.record_rating(week, int(args[0]), args[1], note=" ".join(args[2:]), register=register)
        except ValueError as exc:
            return f"Not recorded: {exc}"
        return f"Recorded: {week} item {int(args[0])} {args[1]}."
    offer = pe._offer(register.records(), week)
    lines = pe.sample_lines(week, offer["items"]) if offer else pe.weekly_offer(_rows, register=register, now=now)
    if not lines:
        return "Nothing to offer: no rejected items could be read, or the sample was dropped after two unused months."
    return "\n".join(lines).replace(f"To rate one: {week} <number>", "To rate one: /sample <number>")


def audit_reply(args: list[str]) -> str:
    from intelligence import judgements as jd
    from intelligence import p3_evaluation as pe

    register, now = jd.Register(), datetime.now(timezone.utc)
    month = pe.month_key(now)
    if args:
        if len(args) < 2:
            return "Use /audit, or /audit CLAIM_ID supported|partly|not_supported|unavailable [note]."
        try:
            pe.record_claim_check(month, args[0], args[1], note=" ".join(args[2:]), register=register)
        except ValueError as exc:
            return f"Not recorded: {exc}"
        return f"Recorded: {args[0]} {args[1]}."
    offer = next((r for r in register.records() if r.get("type") == "claim_offer" and r.get("month") == month), None)
    if offer:
        claims = [c for c in pe.pick_claims(register.records(), month, size=10_000) if c["claim_id"] in offer["claim_ids"]]
    else:
        claims = pe.monthly_audit_offer(register=register, now=now)
    if not claims:
        return "Nothing to audit: no judgement claims, or the audit was dropped after two unused months."
    return "\n".join([f"Claim check, {month}. Optional; no reply means nothing.",
                      *[f"{c['claim_id']} {c['text']}\n" + "\n".join(f"  {s['source']}: {s['url']}" for s in c["sources"]) for c in claims],
                      "To record one: /audit CLAIM_ID supported|partly|not_supported|unavailable"])


def learning_reply(args: list[str]) -> str:
    from intelligence import learning

    return "\n".join(learning.view_lines(learning.Stores(), learning.today_local()))


def improvements_reply(args: list[str]) -> str:
    from intelligence import p3_evaluation as pe

    use = "Use /improvements [all], /improvements ID accept, or /improvements ID reject REASON."
    if args and args != ["all"]:
        if len(args) < 2 or args[1] not in ("accept", "reject"):
            return use
        try:
            pe.decide_proposal(args[0], args[1], reason=" ".join(args[2:]))
        except ValueError as exc:
            return f"Not recorded: {exc}"
        return f"Recorded: {args[0]} {args[1]}. Nothing is applied automatically."
    lines = pe.proposal_lines(every=bool(args))
    return "\n".join([*lines, use]) if lines else "No improvement proposal is waiting."


def _chunks(text: str) -> list[str]:
    out = [""]
    for line in text.split("\n"):
        if out[-1] and len(out[-1]) + len(line) + 1 > _CHUNK:
            out.append("")
        out[-1] = f"{out[-1]}\n{line[:_CHUNK]}" if out[-1] else line[:_CHUNK]
    return out


def _handler(reply):
    async def handle(update, context) -> None:
        if not is_allowed(update.effective_chat.id, _owner):
            return
        try:
            text = await asyncio.to_thread(reply, list(context.args or []))
        except Exception as exc:  # noqa: BLE001 - said, never guessed around
            log.warning("command unavailable: %s", type(exc).__name__)
            text = f"Not available just now ({type(exc).__name__}). Nothing is confirmed as recorded."
        for chunk in _chunks(text):
            await update.message.reply_text(chunk)

    return handle


def register(app, owner_chat_id: int | None) -> list[str]:
    """Add the commands whose flags are on. Returns their names."""
    global _owner
    wanted = [(name, reply) for flag, name, reply in ((EVALUATION_FLAG, "sample", sample_reply), (EVALUATION_FLAG, "audit", audit_reply),
                                                      (LEARNING_FLAG, "learning", learning_reply),
                                                      (EVALUATION_FLAG, "improvements", improvements_reply)) if _on(flag)]
    if not wanted:
        return []
    from telegram.ext import CommandHandler

    _owner = owner_chat_id
    for name, reply in wanted:
        app.add_handler(CommandHandler(name, _handler(reply)))
    return [name for name, _ in wanted]
