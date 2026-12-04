"""Approve, decline or defer from XO (flag ``PDB_P3_XO_APPROVALS``, default OFF). No Telegram import: the bot passes its keyboard
builder and its chat allowlist. Nothing is sent unprompted, and no answer changes nothing."""
from __future__ import annotations

import logging

from intelligence.collection_permissions import excluded_record
from intelligence.commissioning import records
from intelligence.commissioning.config import Refused, flag

log = logging.getLogger("commissioning-xo")

FLAG = "PDB_P3_XO_APPROVALS"
PREFIX = "cm"
BY = "principal via XO"
_MAX_LISTED = 10


def enabled() -> bool:
    return flag(FLAG)


def proposal_text(p: dict) -> str:
    ceilings = "; ".join(f"{name} up to {units:g}" for name, units in p["ceilings"].items())
    lines = [f"Research proposal {p['id']} ({p['kind']})", f"Question: {p['question']}",
             f"Purpose: {', '.join(p['purposes'])}; depth: {p['depth']}", f"Value: {p['value']}",
             f"Opportunity cost: {p['opportunity_cost']}", f"Scope: {'; '.join(p['scope'])}",
             f"Exclusions: {'; '.join(p['exclusions']) or 'none stated'}", f"Ceiling (cumulative): {ceilings}",
             f"Expires {p['duration_days']} day(s) after approval. Completes when: {p['completion']}"]
    if p.get("existing_knowledge"):
        lines.append(f"Held already: {', '.join(p['existing_knowledge'])}. Gap: {p.get('existing_knowledge_gap', '')}")
    if p.get("renews"):
        lines.append(f"Renews or expands: {p['renews']}")
    lines.append("No answer means no research.")
    return "\n".join(lines)[:3900]


def buttons(proposal_id: str) -> list[tuple[str, str]]:
    return [(word.title(), f"{PREFIX}|{word}|{proposal_id}") for word in records.DECISIONS]


def outcome_lines(args: list[str]) -> str:
    """``outcomes``: what changed in each recorded run, latest last. ``report MANDATE``: that mandate's report. Reading only."""
    if args[0] == "report" and len(args) == 2:
        lines = records.report_lines(args[1])
    elif args == ["outcomes"]:
        lines = [f"{o['mandate']} run {o['run']} ({o['status']}"
                 + (", recorded by the platform, not verified" if o.get("recorded_by") == "platform" else "")
                 + f"). What changed: {o['what_changed']}"
                 for o in records.of_type("mandate_outcome")][-_MAX_LISTED:] or ["No research outcome is recorded."]
    else:
        return "Use /proposals, /proposals outcomes or /proposals report MANDATE."
    return "\n".join(x for x in lines if not excluded_record(x))[:3900] or "Nothing can be shown."


async def cmd_proposals(update, context, *, allowed, keyboard) -> None:
    """/proposals: every unanswered or deferred proposal in one batch. With arguments: recorded outcomes (``outcome_lines``)."""
    if not enabled() or not allowed(update.effective_chat.id):
        return
    try:
        if args := list(getattr(context, "args", None) or []):
            await update.message.reply_text(outcome_lines(args))
            return
        waiting = [p for p in records.pending() if not excluded_record(p)]
    except Refused as exc:
        await update.message.reply_text(f"Proposals unavailable: {exc}")
        return
    if not waiting:
        await update.message.reply_text("No research proposal is waiting.")
        return
    for proposal in waiting[:_MAX_LISTED]:
        await update.message.reply_text(proposal_text(proposal), reply_markup=keyboard(buttons(proposal["id"])))
    if len(waiting) > _MAX_LISTED:
        await update.message.reply_text(f"{len(waiting) - _MAX_LISTED} more waiting.")


async def handle_callback(update, context, *, allowed) -> None:
    query = update.callback_query
    await query.answer()
    if not enabled() or not allowed(update.effective_chat.id):
        return
    parts = str(query.data).split("|")
    if len(parts) != 3 or parts[0] != PREFIX or parts[1] not in records.DECISIONS:
        return
    _, word, proposal_id = parts
    try:
        mandate = records.decide(proposal_id, word, by=BY)
    except Refused as exc:
        await query.edit_message_text(f"Not recorded for {proposal_id}: {exc}")
        return
    except Exception as exc:  # noqa: BLE001 - the bot must say the answer did not take, whatever failed
        log.warning("decision not recorded: %s", type(exc).__name__)
        await query.edit_message_text(f"Could not confirm the answer for {proposal_id} ({type(exc).__name__}). Check before relying on it.")
        return
    await query.edit_message_text(f"{proposal_id} approved as {mandate}." if mandate
                                  else f"{proposal_id} {records.DECISIONS[word]}. It stays on passive watch; nothing is spent.")
