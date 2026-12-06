"""Priority 3 wiring: flagged additions reach the delivered paths, flags off change nothing, a failing or slow addition never costs a
brief, and an excluded publisher's row never appears. Invented fixtures; every store is under tmp_path; nothing is sent."""
import asyncio
import json
import sys
import time
import types
from datetime import datetime, timedelta, timezone

import pytest

from intelligence import agenda, comparative
from intelligence import brief_compact as bc
from intelligence import captains_brief as cb
from intelligence import discovery_selection as ds
from intelligence import eod_assessment as ea
from intelligence import judgements as jd
from intelligence import learning as ln
from intelligence import p3_delivery as p3
from intelligence import p3_evaluation as pe
from intelligence.commissioning import config, ledger, records
from intelligence.commissioning import xo as commissioning_xo
from telegram_bots.xo import p3_commands

NOW = datetime.now(timezone.utc)
TODAY = datetime.now(jd.TZ).date()
FLAGS = (ds.WATCH_FLAG, ds.VALUE_FLAG, agenda.FLAG, comparative.FLAG, pe.FLAG, ln.FLAG, ea.SELECTION_FLAG, ea.FIXES_FLAG,
         cb.MIDDAY_BASELINE_FLAG, bc.FLAG, bc.V2_FLAG, config.FLAG, commissioning_xo.FLAG, "BRIEF_COLLECTION_NOTICE")
BARRED_URL = "https://www.theguardian.com/invented"
BRIEF = "<b>MORNING</b>\n• A line\n\n<b>INTELLIGENCE LIMITATIONS</b>\n• Narrow\n\n" + bc.MARKER + "\n\nfull"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    for flag in FLAGS:
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv(jd.DIR_ENV, str(tmp_path / "judgements"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "cases"))
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv(comparative.DIR_ENV, str(tmp_path / "comparative"))
    monkeypatch.setattr(cb, "_sb_request", lambda *a, **k: [])
    monkeypatch.setattr(cb, "_sb_get", lambda *a, **k: [])
    return tmp_path


def event(n, title, source="Example Cyber Wire", url=None, summary=""):
    when = (NOW - timedelta(hours=2)).isoformat()
    return {"id": f"{n:08x}-0000-4000-8000-000000000000", "title": title, "summary": summary, "source": source, "geography": "GLOBAL",
            "collected_at": when, "published_at": when, "url": url or f"https://example.org/{n}"}


def attack(n, name, **kw):
    bank = f"{name} Bank"
    return event(n, f"Cyberattack on {bank} exposes customer data, disrupts transactions", source=kw.pop("source", f"{name} Wire"),
                 summary=f"{bank} said a cyberattack exposed customer data and disrupted card transactions.", **kw)


def judgement(key="jdg-a", area="payments", url="https://example.org/a", source="Example Wire", **more):
    return {"type": "judgement", "id": key, "area": area, "assessment": f"Invented settlement contingency view {key}",
            "competing_explanation": "An invented rival explanation", "run_date": TODAY.isoformat(),
            "evidence": [{"event_id": "e1", "source": source, "url": url}],
            "facts": [{"text": f"Invented fact {key}", "refs": ["e1"]}],
            "indicators": [{"indicator": f"Invented indicator {key}", "check_by": "2026-01-01"}], **more}


def reviewed(*rows):
    jd.Register().append(list(rows))
    jd.Register().append([{"type": "review", "id": r["id"], "facts": "pass", "reasoning": "pass", "by": "second"} for r in rows])


def propose_question(text, sources=()):
    path = agenda.questions_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    from intelligence import agent
    agent.keep_investigations([{"question": text, "next_step": agenda.CARRIED_NOTE, "status": "open"}], {}, TODAY, path)
    if sources:
        agenda.store().append([{"type": "entry", "id": "A-O-bad", "kind": "opportunity", "text": "Invented barred lead",
                                "run_date": TODAY.isoformat(), "sources": list(sources)}])


# ── morning additions ────────────────────────────────────────────────────────

def test_flags_off_leave_the_text_identical_and_import_nothing(monkeypatch):
    monkeypatch.setitem(sys.modules, "intelligence.p3_delivery", None)
    assert cb._p3_morning_additions(BRIEF) is BRIEF and cb._discovery_additions(BRIEF) is BRIEF
    monkeypatch.setitem(sys.modules, "intelligence.p3_delivery", p3)
    monkeypatch.setenv(agenda.FLAG, "0")
    monkeypatch.setenv(comparative.FLAG, "0")
    assert cb._p3_morning_additions(BRIEF) == BRIEF


def test_agenda_and_developmental_item_are_placed_in_the_delivered_part(monkeypatch):
    monkeypatch.setenv(agenda.FLAG, "1")
    monkeypatch.setenv(comparative.FLAG, "1")
    propose_question("How would an invented <clearing> house recover from a long outage?")
    reviewed(judgement())
    text = cb._p3_morning_additions(BRIEF)
    delivered = bc.delivered_part(text)
    assert p3.AGENDA_HEADING in delivered and p3.DEVELOPMENTAL_HEADING in delivered and "&lt;clearing&gt;" in delivered
    assert delivered.index(p3.DEVELOPMENTAL_HEADING) < delivered.index("INTELLIGENCE LIMITATIONS")
    assert text.endswith(bc.MARKER + "\n\nfull")


@pytest.mark.parametrize("brief_type,expected", [("morning", True), ("eod", False)])
def test_send_brief_adds_them_to_the_morning_only(monkeypatch, brief_type, expected):
    stored, sent = [], []
    monkeypatch.setenv(agenda.FLAG, "1")
    propose_question("How would an invented clearing house recover from a long outage?")
    for name, value in (("generate_morning_brief", lambda *a, **k: "morning text"), ("generate_eod_summary", lambda: "evening text"),
                        ("_morning_gap", lambda: types.SimpleNamespace(lookback_hours=24, missed=False)),
                        ("_collection_coverage_caveat", lambda *a: None), ("_get_recent_signals", lambda **k: []),
                        ("_collection_notice", lambda: ""), ("_get_capacity_today", lambda: None),
                        ("_persist_brief", lambda t, text, **k: stored.append(text)), ("_record_brief_events", lambda *a: None),
                        ("_email_morning_brief", lambda text: None), ("_status_or_delivery_enabled", lambda: False),
                        ("_send_telegram", lambda text: sent.append(text) or True),
                        ("_layered_shadow_health", lambda h, *a: h)):
        monkeypatch.setattr(cb, name, value)
    from intelligence import db_size
    monkeypatch.setattr(db_size, "check_and_warn", lambda: None)
    assert cb.send_brief(brief_type)
    assert (p3.AGENDA_HEADING in sent[0]) is expected and stored == sent


@pytest.mark.parametrize("fault", ["raise", "slow"])
def test_a_raising_or_slow_addition_never_costs_the_brief(monkeypatch, fault):
    def broken(*a, **k):
        if fault == "raise":
            raise RuntimeError("invented")
        time.sleep(2)
        return ["- late"]

    monkeypatch.setattr(p3, "TIMEOUT_SECONDS", 0.2)
    monkeypatch.setenv(agenda.FLAG, "1")
    monkeypatch.setenv(comparative.FLAG, "1")
    monkeypatch.setenv(ds.WATCH_FLAG, "1")
    monkeypatch.setattr(agenda, "lines", broken)
    monkeypatch.setattr(comparative, "weekly_lines", broken)
    monkeypatch.setattr(ds, "add_to_brief", broken)
    started = time.monotonic()
    assert cb._discovery_additions(BRIEF) == BRIEF and cb._p3_morning_additions(BRIEF) == BRIEF
    assert time.monotonic() - started < 1.5


def test_a_slow_or_raising_midday_selection_keeps_the_ranked_signals(monkeypatch):
    monkeypatch.setattr(p3, "TIMEOUT_SECONDS", 0.2)
    monkeypatch.setenv(ea.SELECTION_FLAG, "1")
    monkeypatch.setattr(cb, "_get_new_signals_since", lambda since: [{"raw_title": "Ranked"}])
    monkeypatch.setattr(cb, "_midday_selected", lambda since: time.sleep(2) or [{"raw_title": "late"}])
    assert cb.check_midday_signals(NOW.isoformat()) == [{"raw_title": "Ranked"}]


def test_a_raising_change_assessment_does_not_cost_the_evening_assessment(monkeypatch):
    monkeypatch.setenv(ea.FIXES_FLAG, "1")
    monkeypatch.setattr(ea, "change_assessment", lambda *a: 1 / 0)
    sections = dict(ea.assess([attack(1, "Alpha")], None, now=NOW))
    assert "1. EXECUTIVE BOTTOM LINE" in sections and ea.CHANGE_ASSESSMENT_HEADING not in sections


# ── discovery selection with the consequence selection ───────────────────────

def test_one_item_appears_once_and_additions_share_one_cap(monkeypatch):
    monkeypatch.setenv(ds.WATCH_FLAG, "1")
    rows = [attack(n, name) for n, name in enumerate(("Alpha", "Bravo", "Charlie"), 1)]
    chosen = "".join(f"• {r['title']} (reported)\n" for r in rows[:1]) + "".join(f"• Other chosen {n}\n" for n in range(2))
    text = f"<b>BRIEF</b>\n\n<b>ALSO REPORTED, WITH A STATED CONSEQUENCE</b>\n{chosen}\n{bc.MARKER}\n\nfull"
    delivered = bc.delivered_part(ds.add_to_brief(text, rows, now=NOW))
    assert delivered.count("Alpha Bank") == 1 and ds.selected_count(delivered) == 3
    assert delivered.count("Single source") == ds.COMBINED_LIMIT - 3


@pytest.mark.parametrize("v2", ["0", "1"])
def test_both_compact_renderers_carry_the_selection_and_the_discovery_sections(monkeypatch, v2):
    monkeypatch.setenv(bc.FLAG, "1")
    monkeypatch.setenv(bc.V2_FLAG, v2)
    monkeypatch.setenv(ds.WATCH_FLAG, "1")
    full = "\n".join(["<b>MORNING BRIEF — Thursday 26 November 2026</b>", "<i>07:00 AEDT</i>", "", "<b>1. EXECUTIVE BOTTOM LINE</b>",
                      "- Nothing material.", "", f"<b>{ea.SELECTED_HEADING}</b>",
                      "- Invented operator declares a major incident (reported; Example). [inc-0123456789]", ""])
    monkeypatch.setattr(cb, "_last_stored_brief_text", lambda: None)
    from intelligence import brief_evidence as be
    monkeypatch.setattr(be, "load_events", lambda *a, **k: [attack(1, "Alpha")])
    delivered = bc.delivered_part(cb._discovery_additions(bc.compose(full, "")))
    assert delivered.count("Invented operator declares") == 1 and "inc-0123456789" not in delivered
    assert "ALSO REPORTED, WITH A STATED CONSEQUENCE" in delivered and ds.WATCH_HEADING in delivered


# ── excluded publisher ───────────────────────────────────────────────────────

def test_excluded_never_appears_in_discovery(monkeypatch):
    monkeypatch.setenv(ds.WATCH_FLAG, "1")
    rows = [attack(1, "Alpha", url=BARRED_URL), attack(2, "Bravo", source="Guardian Australia")]
    assert ds.add_to_brief(BRIEF, rows, now=NOW) == BRIEF
    assert "Alpha" in ds.add_to_brief(BRIEF, [attack(1, "Alpha")], now=NOW)


def test_excluded_never_appears_in_agenda_or_developmental_item(monkeypatch):
    monkeypatch.setenv(agenda.FLAG, "1")
    monkeypatch.setenv(comparative.FLAG, "1")
    reviewed(judgement("jdg-bad", url=BARRED_URL))
    propose_question("How would an invented clearing house recover from a long outage?", sources=[BARRED_URL])
    agenda.store().append([{"type": "entry", "id": "A-H-bad", "kind": "hypothesis", "text": "Invented barred hypothesis",
                            "run_date": TODAY.isoformat(), "sources": ["jdg-bad"]}])
    text = cb._p3_morning_additions(BRIEF)
    assert "clearing house" in text and "barred" not in text and "jdg-bad" not in text and p3.DEVELOPMENTAL_HEADING not in text


def test_excluded_never_appears_in_evaluation_or_learning():
    row = {"event_id": "1", "raw_title": "Barred title", "suppressed": True, "canonical_url": BARRED_URL}
    named = {"event_id": "2", "raw_title": "Barred too", "suppressed": True, "intelligence_source_registry": {"source_name": "Guardian Australia"}}
    assert pe.pick_sample([row, named], "2026-W49") == []
    reviewed(judgement("jdg-bad", url=BARRED_URL), judgement("jdg-good"))
    assert [c["judgement"] for c in pe.pick_claims(jd.Register().records(), "2026-12")] == ["jdg-good"]
    view = "\n".join(ln.view_lines(ln.Stores(), TODAY))
    assert "jdg-good" in view and "jdg-bad" not in view
    assert ln.extract_patterns([{"product_key": "systemic_risk", "as_of": TODAY.isoformat(),
                                 "sections": {"brief_findings": ["Acme: reported by Guardian Australia"]}}]) == []
    assert [x["subject"] for x in ln.link_pattern(ln.Stores(), {"term": "settlement"})] == ["jdg-good"]


def test_excluded_never_appears_in_the_replay_tool(home):
    from tools.intelligence import replay_briefs as replay

    row = {"collected_at": NOW.isoformat(), "source_name": "Guardian Australia", "source_url": "", "rss_url": "", "canonical_url": BARRED_URL}
    kept = {**row, "source_name": "Example Wire", "canonical_url": "https://example.org/a"}
    (home / "events.jsonl").write_text(json.dumps(row) + "\n" + json.dumps(kept) + "\n")
    (home / "sources.jsonl").write_text("")
    assert [r["source_name"] for r in replay.Snapshot(str(home)).rows] == ["Example Wire"]
    (home / "src" / "judgements").mkdir(parents=True)
    (home / "src" / "judgements" / "register.jsonl").write_text(json.dumps(judgement("jdg-bad", url=BARRED_URL)) + "\n")
    replay._registers(str(home / "src"), str(home / "copy"), NOW)
    assert (home / "copy" / "judgements" / "register.jsonl").read_text() == ""


# ── pull-only reading through XO ─────────────────────────────────────────────

class App:
    def __init__(self):
        self.handlers = []

    def add_handler(self, handler):
        self.handlers.append(handler)


def test_commands_are_registered_only_under_their_flags(monkeypatch):
    ext = types.ModuleType("telegram.ext")
    ext.CommandHandler = lambda name, fn: (name, fn)
    monkeypatch.setitem(sys.modules, "telegram", types.ModuleType("telegram"))
    monkeypatch.setitem(sys.modules, "telegram.ext", ext)
    app = App()
    assert p3_commands.register(app, 1) == [] and not app.handlers
    monkeypatch.setenv(pe.FLAG, "1")
    monkeypatch.setenv(ln.FLAG, "1")
    assert p3_commands.register(app, 1) == ["sample", "audit", "learning", "improvements"]
    replies = []

    async def reply(text):
        replies.append(text)

    update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=2), message=types.SimpleNamespace(reply_text=reply))
    monkeypatch.setattr(p3_commands, "is_allowed", lambda chat, owner: chat == owner)
    asyncio.run(app.handlers[2][1](update, types.SimpleNamespace(args=[])))
    assert not replies                                                        # a stranger gets nothing
    update.effective_chat.id = 1
    asyncio.run(app.handlers[2][1](update, types.SimpleNamespace(args=[])))
    assert replies and "Overdue indicators" in replies[0]


def test_sample_is_offered_once_and_rated_only_when_asked(monkeypatch):
    monkeypatch.setenv(pe.FLAG, "1")
    monkeypatch.setattr(p3_commands, "_rows", lambda: [{"event_id": "1", "raw_title": "Invented rejected item", "suppressed": True}])
    first = p3_commands.sample_reply([])
    assert "Invented rejected item" in first and "/sample <number>" in first and p3_commands.sample_reply([]) == first
    assert [r["type"] for r in jd.Register().records()] == ["sample_offer"]      # silence records nothing more
    assert p3_commands.sample_reply(["1", "wanted"]).startswith("Recorded")
    assert p3_commands.sample_reply(["9", "wanted"]).startswith("Not recorded")


def test_audit_is_offered_and_a_check_recorded(monkeypatch):
    monkeypatch.setenv(pe.FLAG, "1")
    reviewed(judgement())
    shown = p3_commands.audit_reply([])
    claim = next(x.split()[0] for x in shown.split("\n") if x.startswith("C-"))
    assert p3_commands.audit_reply([]) == shown
    assert p3_commands.audit_reply([claim, "supported"]).startswith("Recorded")


# ── commissioning: from an agenda item to a recorded outcome ─────────────────

def test_a_proposal_from_an_agenda_item_and_what_changed_read_back_in_xo(home, monkeypatch):
    stamp = (NOW - timedelta(minutes=1)).isoformat()
    (home / "config.json").write_text(json.dumps({
        "accounts": {"tavily/primary": {"kind": "search", "portfolio": "strategic", "balance": 100, "reserve_floor": 10,
                                        "max_mandate_units": 50, "per_call": 2, "balance_as_of": stamp, "balance_max_age_hours": 24}},
        "depth_presets": {"targeted": {"model_calls": 2, "searches": 3}}}))
    monkeypatch.setenv(config.DIR_ENV, str(home / "com"))
    monkeypatch.setenv(config.CONFIG_ENV, str(home / "config.json"))
    monkeypatch.setenv(config.FLAG, "1")
    monkeypatch.setenv(commissioning_xo.FLAG, "1")
    ledger.init()
    propose_question("How would an invented clearing house recover from a long outage?")
    key = next(x["id"] for x in agenda.entries(TODAY) if x["kind"] == "question")
    terms = {"kind": "individual", "purposes": ["explanatory"], "depth": "targeted", "scope": ["invented"], "exclusions": [],
             "ceilings": {"tavily/primary": 10}, "duration_days": 7, "completion": "Stated or not found",
             "value": "Informs a question", "opportunity_cost": "Delays another"}
    proposal = agenda.propose(key, terms, by="principal", today=TODAY)
    assert [p["id"] for p in records.pending()] == [proposal] and not ledger.load()["reservations"]      # nothing has run
    with pytest.raises(ValueError):
        agenda.propose(key, {**terms, "question": "another"}, by="principal", today=TODAY)
    mandate = records.decide(proposal, "approve", by="principal")
    records.record_outcome(mandate, {"status": "nothing_found", "what_changed": "Nothing changed the view.",
                                     "limitations": "Held reports only."}, by="agent")
    sent = []

    async def reply(text, reply_markup=None):
        sent.append(text)

    update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), message=types.SimpleNamespace(reply_text=reply))
    for args in (["outcomes"], ["report", mandate]):
        asyncio.run(commissioning_xo.cmd_proposals(update, types.SimpleNamespace(args=args), allowed=lambda c: True, keyboard=None))
        assert "Nothing changed the view." in sent[-1]
    assert not ledger.load()["reservations"]
