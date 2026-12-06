"""Optional rating of an assessment from XO (flag ``PDB_P3_RATING_V1``, default OFF).

``/rate`` lists the reviewed assessments; ``/rate ID`` shows one with four buttons. Nothing is sent unless asked, no answer is
expected, and silence is not recorded or read as anything. A press appends one ``rating`` record beside the assessment; who pressed
is not stored. Telegram and the intelligence modules are imported when used, so with the flag off the bot does not load them.
"""
from __future__ import annotations

import logging
import os

from core.platform.telegram_access import is_allowed

log = logging.getLogger("intel_rating")

FLAG = "PDB_P3_RATING_V1"
PREFIX = "rt"
CODES = {"n": "new", "k": "already_knew", "c": "changed_view", "a": "prompted_action"}
MAX_DATA = 64                       # Telegram's limit on callback_data, in bytes
_owner: int | None = None


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def keyboard(subject: str, version: int):
    """The four buttons for one version, or None when its identifier is too long to carry in a button."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    from intelligence import learning

    data = {code: f"{PREFIX}|{code}|{subject}|{version}" for code in CODES}
    if any(len(value.encode("utf-8")) > MAX_DATA or subject.count("|") for value in data.values()):
        return None
    buttons = [InlineKeyboardButton(learning.RATINGS[CODES[code]], callback_data=value) for code, value in data.items()]
    return InlineKeyboardMarkup([buttons[:2], buttons[2:]])


async def cmd_rate(update, context) -> None:
    if not enabled() or not is_allowed(update.effective_chat.id, _owner):
        return
    from intelligence import learning
    from intelligence.collection_permissions import excluded_record
    from intelligence.judgement_brief import lead_text

    try:
        stores = learning.Stores()
        if not context.args:
            ids = [s for s, _, status in stores.subjects() if status == "standing" and (held := learning.reviewed_version(stores, s))
                   and not excluded_record(held[1])]
            await update.message.reply_text("Rating is optional. Use /rate ID with one of: " + ", ".join(ids) if ids
                                            else "No reviewed assessment is standing.")
            return
        subject = context.args[0]
        found = learning.reviewed_version(stores, subject)
    except Exception as exc:  # noqa: BLE001 - an unknown id or an unreadable register is said, never guessed around
        log.warning("rating unavailable: %s", type(exc).__name__)
        await update.message.reply_text("That assessment cannot be shown (unknown id, or the register could not be read).")
        return
    if not found or excluded_record(found[1]):
        await update.message.reply_text("That assessment has no reviewed version standing.")
        return
    number, record = found
    buttons = keyboard(subject, number)
    if buttons is None:
        await update.message.reply_text("That identifier is too long for buttons.")
        return
    await update.message.reply_text(f"{subject} version {number}: {lead_text(record.get('assessment'))}\n\nOptional rating.",
                                    reply_markup=buttons)


async def handle_rating_callback(update, context) -> None:
    query = update.callback_query
    if not enabled() or not is_allowed(update.effective_chat.id, _owner):
        await query.answer()
        return
    from intelligence import learning

    parts = str(query.data).split("|")      # rt|code|subject|version
    try:
        if len(parts) != 4 or parts[0] != PREFIX or parts[1] not in CODES:
            raise ValueError("malformed")
        rating = CODES[parts[1]]
        added = learning.rate(learning.Stores(), parts[2], int(parts[3]), rating)
    except Exception as exc:  # noqa: BLE001 - never claim a rating that was not written
        log.warning("rating not recorded: %s", type(exc).__name__)
        await query.answer("Not recorded.")
        return
    await query.answer(f"{'Recorded' if added else 'Already recorded'}: {learning.RATINGS[rating]}")


def register(app, owner_chat_id: int | None) -> bool:
    """Add the handlers to the XO application. With the flag off, nothing is added."""
    global _owner
    if not enabled():
        return False
    from telegram.ext import CallbackQueryHandler, CommandHandler

    _owner = owner_chat_id
    app.add_handler(CommandHandler("rate", cmd_rate))
    app.add_handler(CallbackQueryHandler(handle_rating_callback, pattern=rf"^{PREFIX}\|"))
    return True
