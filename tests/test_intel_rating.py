"""The XO rating handler with made-up updates and a stand-in for the Telegram library. Nothing is sent anywhere."""
import asyncio
import sys
import types
from pathlib import Path

import pytest

from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence import learning as ln
from telegram_bots.xo import intel_rating as rating

OWNER, STRANGER, SUBJECT = 111, 222, "jdg-madeup"


class Button:
    def __init__(self, text, callback_data):
        self.text, self.callback_data = text, callback_data


class Markup:
    def __init__(self, rows):
        self.inline_keyboard = rows


class Handler:
    def __init__(self, *args, pattern=None):
        self.args, self.pattern = args, pattern


class App:
    def __init__(self):
        self.handlers = []

    def add_handler(self, handler):
        self.handlers.append(handler)


class Message:
    def __init__(self):
        self.sent = []

    async def reply_text(self, text, reply_markup=None):
        self.sent.append((text, reply_markup))


class Query:
    def __init__(self, data):
        self.data, self.answers = data, []

    async def answer(self, text=None):
        self.answers.append(text)


def update(chat=OWNER, data=None):
    return types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=chat), message=Message(),
                                 callback_query=Query(data) if data is not None else None)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    telegram = types.ModuleType("telegram")
    telegram.InlineKeyboardButton, telegram.InlineKeyboardMarkup = Button, Markup
    ext = types.ModuleType("telegram.ext")
    ext.CommandHandler = ext.CallbackQueryHandler = Handler
    monkeypatch.setitem(sys.modules, "telegram", telegram)
    monkeypatch.setitem(sys.modules, "telegram.ext", ext)
    monkeypatch.setenv(jd.DIR_ENV, str(tmp_path / "j"))
    monkeypatch.setenv(ib.DIR_ENV, str(tmp_path / "i"))
    monkeypatch.delenv("TELEGRAM_ALLOWED_CHAT_IDS", raising=False)
    monkeypatch.setenv(rating.FLAG, "1")
    monkeypatch.setattr(rating, "_owner", OWNER)
    jd.Register().append([{"type": "judgement", "id": SUBJECT, "assessment": "A made-up dependency persists.",
                           "indicators": [], "review_by": "2026-12-20"},
                          {"type": "review", "id": SUBJECT, "facts": "pass", "reasoning": "pass"}])


def ratings():
    return [(r["subject"], r["version"], r["rating"]) for r in ln.Stores().records("rating")]


def command(*args, chat=OWNER):
    sent = update(chat)
    asyncio.run(rating.cmd_rate(sent, types.SimpleNamespace(args=list(args))))
    return sent.message.sent


def press(data, chat=OWNER):
    sent = update(chat, data)
    asyncio.run(rating.handle_rating_callback(sent, None))
    return sent.callback_query.answers


def test_with_the_flag_off_nothing_is_registered_or_recorded(monkeypatch):
    monkeypatch.delenv(rating.FLAG)
    app = App()
    assert rating.register(app, OWNER) is False and app.handlers == []
    assert command(SUBJECT) == [] and press(f"rt|n|{SUBJECT}|1") == [None] and ratings() == []


def test_register_adds_one_command_and_one_narrow_callback():
    app = App()
    assert rating.register(app, OWNER)
    assert [(h.args[0] if h.args[0] == "rate" else "", h.pattern) for h in app.handlers] == [("rate", None), ("", r"^rt\|")]


def test_ask_press_and_read_back_end_to_end():
    assert SUBJECT in command()[0][0]
    (text, markup), = command(SUBJECT)
    assert "A made-up dependency persists." in text and "Optional" in text
    buttons = [b for row in markup.inline_keyboard for b in row]
    assert [b.text for b in buttons] == ["New to me", "Already knew", "Changed my view", "Prompted action"]
    assert press(buttons[2].callback_data) == ["Recorded: Changed my view"]
    assert press(buttons[2].callback_data) == ["Already recorded: Changed my view"]
    assert press(buttons[0].callback_data) == ["Recorded: New to me"]
    assert ratings() == [(SUBJECT, 1, "changed_view"), (SUBJECT, 1, "new")]
    assert str(OWNER) not in jd.Register().path.read_text()
    assert jd.Register().state()[0][SUBJECT]["assessment"] == "A made-up dependency persists."


@pytest.mark.parametrize("data", ["rt|x|jdg-madeup|1", "rt|n|jdg-none|1", "rt|n|jdg-madeup|9", "rt|n|jdg-madeup|one", "rt|n|jdg-madeup"])
def test_a_bad_press_is_not_recorded(data):
    assert press(data) == ["Not recorded."] and ratings() == []


def test_another_chat_gets_nothing():
    assert command(SUBJECT, chat=STRANGER) == [] and press(f"rt|n|{SUBJECT}|1", chat=STRANGER) == [None] and ratings() == []


def test_an_unreviewed_or_unknown_assessment_is_not_shown():
    jd.Register().append([{"type": "judgement", "id": SUBJECT, "assessment": "A newer unreviewed text."}])
    assert "no reviewed version" in command(SUBJECT)[0][0]
    assert "cannot be shown" in command("jdg-none")[0][0]
    assert "No reviewed assessment" in command()[0][0]


def test_button_data_stays_inside_telegrams_limit():
    assert rating.keyboard("INV-" + "X" * 80, 1) is None


def test_the_bot_calls_the_hook_once():
    source = (Path(__file__).resolve().parents[1] / "telegram-bots" / "xo" / "app.py").read_text()
    assert source.count("intel_rating.register(app, TELEGRAM_CHAT_ID)") == 1
