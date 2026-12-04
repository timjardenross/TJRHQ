"""Functional acceptance of Priority 3 increments 0, 1 and 2 with their flags on together, through the delivered entry points: the
brief composition and send path, the XO handlers and the owner's command lines. Invented fixtures; every store is under tmp_path;
the database, the collector, the provider and Telegram are replaced. Passing says nothing about production behaviour."""
import asyncio
import json
import re
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_learning as tl
import test_p3_inc0_firecrawl as fc
import test_p3_inc0_single_collection as sc

from intelligence import agenda, comparative
from intelligence import brief_compact as bc
from intelligence import brief_evidence as be
from intelligence import captains_brief as cb
from intelligence import discovery_selection as ds
from intelligence import eod_assessment as ea
from intelligence import investigation_brief as ib
from intelligence import judgement_brief as jb
from intelligence import judgements as jd
from intelligence import learning as ln
from intelligence import p3_delivery as p3
from intelligence import p3_evaluation as pe
from intelligence.brief import collection_handoff as handoff
from intelligence.brief import morning_cycle
from intelligence.ingestion import firecrawl_accounting as accounting
from intelligence.ingestion import firecrawl_client
from intelligence.models import ClassifiedEvent
from intelligence.ranking import ranker
from telegram_bots.xo import intel_rating, p3_commands
from tools import external_fetch_usage_check as usage_tool

world = fc.world                                   # the fake provider and counter
stores = tl.stores                                 # one reviewed judgement and one reviewed investigation

NOW = datetime.now(timezone.utc)
TODAY = datetime.now(jd.TZ).date()
FLAGS = (ea.FIXES_FLAG, ea.SELECTION_FLAG, cb.MIDDAY_BASELINE_FLAG, ds.WATCH_FLAG, ds.VALUE_FLAG, agenda.FLAG, comparative.FLAG, pe.FLAG,
         ln.FLAG, intel_rating.FLAG, ranker.CORROBORATION_FLAG, ranker.RESEARCH_CAP_FLAG, handoff.FLAG, accounting.ACCOUNTING_FLAG,
         accounting.NO_FAILOVER_FLAG, "PDB_P3_CONTINUOUS_UNMETERED")
DELIVERY = (bc.FLAG, bc.V2_FLAG, ea.FLAG, "BRIEF_MORNING_PDB_V1")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    for name in (*FLAGS, *DELIVERY, "BRIEF_COLLECTION_NOTICE", "BRIEF_STATUS_V1", "BRIEF_DELIVERY_RECORD_V1"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(jd.DIR_ENV, str(tmp_path / "judgements"))
    monkeypatch.setenv(ib.DIR_ENV, str(tmp_path / "cases"))
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv(comparative.DIR_ENV, str(tmp_path / "comparative"))
    monkeypatch.setenv(accounting.LEDGER_ENV, str(tmp_path / "firecrawl.jsonl"))
    monkeypatch.setattr(cb, "_sb_request", lambda *a, **k: [])
    monkeypatch.setattr(cb, "_sb_get", lambda *a, **k: [])
    monkeypatch.setattr(handoff, "_last", None)
    monkeypatch.setattr(handoff, "_running", None)
    return tmp_path


@pytest.fixture
def on(monkeypatch):
    for name in (*FLAGS, *DELIVERY):
        monkeypatch.setenv(name, "1")


# ── a morning and an evening as production would send them, from invented reports ────────────────────────────────────────

def report(n, title, hours, source="Example Wire", geography="AU", summary=""):
    when = (NOW - timedelta(hours=hours)).isoformat()
    return {"event_id": f"{n:08x}-0000-4000-8000-000000000000", "raw_title": title, "raw_summary": summary, "geography": geography,
            "collected_at": when, "published_at": when, "canonical_url": f"https://example.org/{n}", "suppressed": False,
            "intelligence_source_registry": {"source_name": source, "url": "https://example.org/", "rss_url": None}}


OPERATOR = report(1, "AEMO declares ‘Major incident’ with its API systems", 2, "WattClarity")
FOREIGN = report(2, "Cyberattack on French bank Exemple exposes customer data, disrupts transactions", 2,
                 "The Record (Recorded Future News)", "GLOBAL", "Exemple said the attack exposed customer data.")
PUBLICATION = report(3, "APRA releases notes on an industry roundtable", 2, "APRA Media Releases")
THEFT = report(4, "AI agents helped steal 93,000 invented card numbers", 3, "iTnews")
IDEA = report(5, "Research study maps systemic dependence on shared cloud providers across banking", 3, "iTnews",
              summary="A study of concentration and architecture resilience.")


class Outbox:
    def __init__(self, monkeypatch, events, morning_text="- nothing carried"):
        self.sent, self.stored = [], []
        morning = {"brief_text": morning_text, "generated_at": (NOW - timedelta(hours=6)).isoformat(), "collection_caveat": None}

        def read(table, query=""):
            if table == "intelligence_events":
                return [dict(r) for r in events]
            if table == "captains_daily_briefs" and "brief_type=eq.morning" in query and "brief_date=eq." in query:
                return [dict(morning)]
            return []

        from intelligence import db_size
        monkeypatch.setattr(db_size, "check_and_warn", lambda: None)
        for name, value in (("_sb_request", read), ("_sb_get", read), ("_persist_brief", self.persist),
                            ("_send_telegram", lambda text: self.sent.append(text) or True), ("_record_brief_events", lambda *a: None),
                            ("_email_morning_brief", lambda text: None), ("_get_capacity_today", lambda: None),
                            ("_get_infra_verification", lambda: None), ("_get_latest_ori_brief", lambda: None),
                            ("_collection_coverage_caveat", lambda *a: None)):
            monkeypatch.setattr(cb, name, value)

    def persist(self, brief_type, text, **kwargs):
        self.stored.append(text)

    def send(self, brief_type, **kwargs) -> str:
        assert cb.send_brief(brief_type, **kwargs)
        assert len(self.sent) == 1 and self.sent[0] == bc.delivered_part(self.stored[0])
        return self.sent[0]


def bullets(text: str, heading: str) -> list[str]:
    found, inside = [], False
    for line in text.split("\n"):
        if line.startswith("<b>"):
            inside = heading in line
        elif inside and line.startswith("• "):
            found.append(line)
    return found


SELECTED = "ALSO REPORTED, WITH A STATED CONSEQUENCE"


# ── increment 1 ─────────────────────────────────────────────────────────────

def test_evening_with_every_flag_is_one_consistent_brief(monkeypatch, on):
    text = Outbox(monkeypatch, [OPERATOR, FOREIGN, PUBLICATION, THEFT, IDEA]).send("eod")
    assert "HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF" in text, text
    selected, value, watch = bullets(text, SELECTED), bullets(text, ds.VALUE_HEADING), bullets(text, ds.WATCH_HEADING)
    # the two established omissions reach the reader, each once, within the caps
    assert len(selected) == 2 and text.count("AEMO declares") == 1 and text.count("French bank Exemple") == 1, text
    assert all("single source" in x for x in selected)
    assert len(value) <= ds.LIMIT and len(watch) <= ds.LIMIT and len(selected) + len(value) + len(watch) <= ds.COMBINED_LIMIT
    # no contradiction: never "no material change" beside reports first collected since 07:00, nor "deteriorated" from new reporting
    assert "No material change" not in text and "deteriorated" not in text, text
    # a publication is not a decision, and is listed once
    assert text.count("industry roundtable") == 1 and "not a decision" in text
    assert "portal" not in text.lower()
    assert len(text) < 4096


@pytest.mark.parametrize("followup", ["Commissioner resigns after Telstra outage deaths in Victoria",
                                      "Disaster roaming activated for Telstra customers during Victoria outage and evacuation"])
def test_a_response_or_aftermath_report_is_not_a_deterioration(monkeypatch, on, followup):
    outage = report(10, "Telstra outage leaves customers without mobile service in Victoria", 8, "ABC News")
    later = report(11, followup, 2, "ABC News")
    carried = f"- Telstra outage leaves customers without mobile service in Victoria #{outage['event_id'][:8]}"
    monkeypatch.setattr(ea, "_lifecycle", lambda *a: ea.ESCALATING)           # as the lifecycle rules read these in replay
    text = Outbox(monkeypatch, [outage, later], carried).send("eod")
    assert "deteriorated" not in text and "Escalating:" not in text, text


def test_a_quiet_evening_says_there_is_no_material_change(monkeypatch, on):
    text = Outbox(monkeypatch, [report(9, "Example council opens a new library", 2)]).send("eod")
    assert "No material change in monitored events or regulator actions since 07:00" in text, text
    assert not bullets(text, SELECTED)


def test_value_items_claim_no_consequence_and_never_hold_a_report_of_harm(monkeypatch, on):
    events = [THEFT, IDEA, report(6, "Health provider says hackers copied patient data through social engineering", 3, "iTnews")]
    text = Outbox(monkeypatch, events).send("eod")
    value = "\n".join(bullets(text, ds.VALUE_HEADING))
    assert "steal" not in value and "hackers" not in value, text
    assert "Research study maps" in value, text
    assert not re.search(r"impact|consequence|affects|risk to", value, re.IGNORECASE)


def test_the_same_story_in_other_words_is_not_given_twice():
    rows = [be_row(report(7, "Survey counts 93,000 invented payment cards in a public research set", 3, "iTnews",
                          summary="A research study."))]
    shown = "• <b>Reported, unverified</b>: about 93,000 invented payment card numbers appear in a research set."
    ev = be.build_evidence(rows, now=NOW, window_hours=24)
    assert ds.value_items(ev) and not ds.value_items(ev, shown=shown)


def be_row(row):
    return {"id": row["event_id"], "title": row["raw_title"], "summary": row["raw_summary"], "geography": row["geography"],
            "collected_at": row["collected_at"], "published_at": row["published_at"], "url": row["canonical_url"],
            "source": row["intelligence_source_registry"]["source_name"]}


def test_a_single_source_item_is_labelled_and_stays_uncorroborated():
    row = report(8, "Cyberattack on Example Hospital disrupts systems and exposes patient data", 3, "Example Cyber Wire",
                 summary="Example Hospital said a cyberattack disrupted systems and exposed patient data.")
    ev = be.build_evidence([be_row(row)], now=NOW, window_hours=24)
    [item] = ds.watch_items(ev)
    assert item.publishers == 1 and item.evidence_status in ("reported", "unverified")
    lines = "\n".join(ds.section_lines(ev, env={ds.WATCH_FLAG: "1"}))
    assert ds.WATCH_HEADING in lines and "Single source; not confirmed or corroborated." in lines


def test_midday_after_a_restart_still_reports_selected_items(monkeypatch, on):
    box = Outbox(monkeypatch, [OPERATOR, FOREIGN])
    monkeypatch.setattr(cb, "_get_new_signals_since", lambda since: [])
    monkeypatch.setattr(cb, "_get_todays_morning_record", lambda: {"generated_at": (NOW - timedelta(hours=6)).isoformat()})
    signals = cb.check_midday_signals((NOW + timedelta(hours=2)).isoformat())           # the scheduler's fallback, in the future
    assert len(signals) == 2
    text = box.send("midday", signals=signals)
    assert text.count("AEMO declares") == 1 and "effect on services not established" in text


def classified(n, title, source, source_id, summary=""):
    fields = {k: v for k, v in sc.event(n).__dict__.items() if k != "rank_score"}
    return ClassifiedEvent(**{**fields, "raw_title": title, "source_name": source, "source_id": source_id, "raw_summary": summary})


def test_copies_do_not_raise_rank_and_preprints_stay_below_the_brief_bar(monkeypatch, on):
    title = "Invented Payments switch failure halts card transactions nationally"
    one = classified(1, title, "Example Wire", "s1", "AAP: the switch failed.")
    copy = classified(2, title, "Other Gazette", "s2", "AAP: the switch failed.")
    assert ranker.independent_corroborators(one, [one, copy]) == 0
    assert ranker._cross_source_bonus(one, [one, copy]) == 0.0
    paper = classified(3, "Detecting ransomware in banking networks", "arXiv cs.CR", "s3")
    [ranked] = ranker.rank([paper])
    assert ranked.operational_relevance <= ranker.RESEARCH_RELEVANCE_CAP < 0.60 and paper.operational_relevance == 0.7


def test_morning_with_every_flag_places_each_addition_once_before_the_limitations(monkeypatch, on):
    held = {"type": "judgement", "id": "jdg-a", "area": "sector", "assessment": "An invented settlement contingency view.",
            "competing_explanation": "An invented rival explanation", "run_date": TODAY.isoformat(), "evidence": [], "facts": []}
    jd.Register().append([held, {"type": "review", "id": "jdg-a", "facts": "pass", "reasoning": "pass"}])
    agenda.main(["add", "How would an invented clearing house recover from a long outage?", "--by", "principal"])
    from intelligence import agent
    agent.keep_investigations([{"question": "Which invented provider has no tested fallback?", "next_step": agenda.CARRIED_NOTE,
                                "status": "open"}], {}, TODAY, agenda.questions_path())
    text = Outbox(monkeypatch, [OPERATOR, IDEA]).send("morning")
    assert text.count(p3.AGENDA_HEADING) == 1 and text.count(p3.DEVELOPMENTAL_HEADING) == 1, text
    assert text.index(p3.AGENDA_HEADING) < text.index("INTELLIGENCE LIMITATIONS")
    assert text.count("AEMO declares") == 1 and text.count("INTELLIGENCE LIMITATIONS") == 1
    assert "portal" not in text.lower()


def test_a_long_morning_is_split_for_telegram_with_nothing_lost(monkeypatch, on):
    from intelligence import delivery_adapter as da

    text = "\n\n".join(f"<b>SECTION {n}</b>\n• " + " ".join(f"word{n}x{i}" for i in range(250)) for n in range(5))
    block = p3._section(p3.DEVELOPMENTAL_HEADING, ["- " + "invented " * 120])
    whole = p3.place(text + "\n\n<b>INTELLIGENCE LIMITATIONS</b>\nNarrow.", block)
    parts = da.split_for_telegram(whole)
    assert len(parts) > 1 and all(len(x) <= 4096 for x in parts)
    words = lambda value: re.sub(r"<[^>]+>", " ", value).split()
    assert [w for part in parts for w in words(part) if w.startswith("word")] == [w for w in words(whole) if w.startswith("word")]


@pytest.mark.parametrize("brief_type", ["morning", "eod"])
def test_every_addition_failing_still_delivers_the_brief(monkeypatch, on, brief_type):
    def broken(*a, **k):
        raise RuntimeError("invented")

    box = Outbox(monkeypatch, [OPERATOR, IDEA])
    for module, name in ((ea, "change_assessment"), (ea, "selected_on_consequence"), (agenda, "lines"),
                         (comparative, "weekly_lines")):
        monkeypatch.setattr(module, name, broken)
    monkeypatch.setattr(ds, "add_to_brief", broken)
    text = box.send(brief_type)
    assert "INTELLIGENCE LIMITATIONS" in text and p3.AGENDA_HEADING not in text and ds.VALUE_HEADING not in text


def test_miss_log_is_written_once_and_the_sample_is_pulled_and_rated_in_xo(on, monkeypatch, capsys):
    assert pe.main(["misses", "--write"]) == 0 and pe.main(["misses", "--write"]) == 0
    misses = [r["text"] for r in jd.Register().records() if r["type"] == "miss"]
    assert len(misses) == 2 and "AEMO" in misses[0] and "BRED" in misses[1]
    rows = [{"event_id": str(n), "raw_title": f"Invented rejected item {n}", "suppressed": True,
             "suppression_reason": f"reason {n % 3}"} for n in range(30)]
    monkeypatch.setattr(p3_commands, "_rows", lambda: rows)
    offered = p3_commands.sample_reply([])
    assert len(re.findall(r"^\d+\. ", offered, re.MULTILINE)) == pe.SAMPLE_SIZE
    assert p3_commands.sample_reply(["3", "wanted"]).startswith("Recorded")
    assert pe.sample_summary(jd.Register().records())["rated"] == 1                    # the nine unrated are nothing


# ── increment 0 ─────────────────────────────────────────────────────────────

def test_one_collection_in_the_morning_with_every_flag(monkeypatch, on):
    events = [sc.event(1), sc.event(2)]
    sc.run_sweep(monkeypatch, events, [sc.health("s1")])
    again = MagicMock(side_effect=AssertionError("collected twice"))
    brief, store = sc.generate(monkeypatch, handoff.get(morning_cycle.cycle_id_for()), again)
    again.assert_not_called()
    store.save_event.assert_not_called()
    assert brief.sources_checked == 1 and brief.events_included == 2


def test_an_exhausted_account_gives_one_refusal_and_nothing_else(world, monkeypatch, on):
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    monkeypatch.setenv(accounting.NO_FAILOVER_FLAG, "1")
    world["answers"] = [402]
    for page in ("a", "b", "c"):
        with pytest.raises(fc.budget.FetchBudgetExceeded):
            firecrawl_client.scrape(f"https://example.org/{page}")
    assert world["sent"] == ["Bearer key-a"] and world["counted"] == ["firecrawl"]


def test_the_counter_states_its_difference_from_the_provider(world, monkeypatch, capsys, on):
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    monkeypatch.setattr(fc.budget, "current_usage", lambda provider: {"call_count": 3})
    assert usage_tool.reconcile(["firecrawl=4000"]) == 0
    assert "Unexplained difference" in capsys.readouterr().out


# ── increment 2 ─────────────────────────────────────────────────────────────

EVIDENCE = "https://regulator.example/outcome"


def assessment(due: str):
    return {"type": "judgement", "id": "jdg-learn", "area": "sector", "assessment": "An invented dependency persists.",
            "run_date": (TODAY - timedelta(days=20)).isoformat(), "evidence": [], "facts": [],
            "indicators": [{"indicator": "Invented repeat fault", "check_by": due},
                           {"indicator": "Invented inquiry", "check_by": due}],
            "review_by": (TODAY + timedelta(days=30)).isoformat()}


@pytest.fixture
def register(on):
    jd.Register().append([assessment((TODAY - timedelta(days=2)).isoformat()),
                          {"type": "review", "id": "jdg-learn", "facts": "pass", "reasoning": "pass"}])
    return jd.Register()


def cli(capsys, *args):
    code = ln.main(list(args))
    return code, capsys.readouterr().out


def result(capsys, indicator, outcome, coverage, *more):
    return cli(capsys, "result", "jdg-learn", "--indicator", indicator, "--result", outcome, "--coverage", coverage, "--coverage-note",
               "invented note", "--actor", "tester", *more)


@pytest.mark.parametrize("coverage", ["partial", "paused", "unknown"])
def test_absence_under_incomplete_coverage_is_never_not_met(register, capsys, coverage):
    code, out = result(capsys, "1", "not_met", coverage)
    assert code == 1 and "record not_observable" in out
    code, out = result(capsys, "1", "not_met", coverage, "--contrary")
    assert code == 1 and "cited" in out
    assert result(capsys, "1", "not_observable", coverage)[0] == 0
    assert [r["result"] for r in register.records() if r["type"] == "indicator_result"] == ["not_observable"]


def test_overdue_indicators_are_listed_until_a_result_and_a_revision_keeps_the_original(register, capsys):
    assert len(ln.overdue(ln.Stores(), TODAY)["due"]) == 2
    assert result(capsys, "1", "not_observable", "partial")[0] == 0
    assert result(capsys, "2", "met", "partial", "--evidence", EVIDENCE)[0] == 0
    assert ln.overdue(ln.Stores(), TODAY)["due"] == []
    before = register.path.read_text()
    assert result(capsys, "1", "met", "partial", "--evidence", EVIDENCE)[0] == 1          # a change needs its reason
    assert result(capsys, "1", "met", "partial", "--evidence", EVIDENCE, "--reason", "new report")[0] == 0
    assert register.path.read_text().startswith(before)
    held = [r for r in register.records() if r["type"] == "indicator_result"]
    assert held[-1]["supersedes"] == held[0]["id"] and held[0]["result"] == "not_observable"


def test_learning_records_do_not_change_what_the_brief_says_about_the_assessment(register, monkeypatch, capsys):
    monkeypatch.setenv(jb.FLAG, "1")
    before = jb.morning_section(TODAY)
    result(capsys, "1", "not_observable", "paused")
    ln.rate(ln.Stores(), "jdg-learn", 1, "changed_view")
    assert jb.morning_section(TODAY) == before and register.state()[0]["jdg-learn"]["assessment"] == "An invented dependency persists."


def test_a_new_assessment_reuses_an_earlier_one_and_a_pattern_links_to_it(stores, monkeypatch, on):
    tl.reassess(stores, monkeypatch)
    line = f"- Builds on: {tl.JDG} version 1 of {tl.TODAY.isoformat()}: the dependency finding"
    full = ib.section_lines(tl.TODAY, tl.read, stores.cases)
    assert line in full and line in ib.short_form(full)
    assert len(ib._versions(stores.cases.records(), tl.INV)) == 2                        # the first version is still on file
    [found] = ln.record_patterns(stores, ln.extract_patterns([tl.product()]), actor="tester")
    assert tl.JDG in [x["subject"] for x in found["links"]] and ln.earlier_for(stores, tl.JDG)["patterns"]
    assert "Examplecloud" in p3_commands.learning_reply([])


def test_forecast_and_coverage_entry_written_by_the_command_and_read_back_in_xo(register, home, capsys):
    draft = {"statement": "An invented operator publishes a dated plan", "resolution_criteria": "A dated plan is published",
             "resolution_source": "The operator's releases", "resolve_by": (TODAY + timedelta(days=40)).isoformat(),
             "base_rate": "not available", "platform_view": {"expectation": "Unlikely"}, "reasoning": "None published so far."}
    path = home / "forecast.json"
    path.write_text(json.dumps(draft))
    code, out = cli(capsys, "forecast", str(path), "--actor", "tester")
    assert code == 0
    forecast = json.loads(out)["id"]
    assert cli(capsys, "coverage", "--date", TODAY.isoformat(), "--kind", "sources", "--note", "Invented feeds paused", "--actor", "t")[0] == 0
    path.write_text(json.dumps({**draft, "mode": "replay", "resolve_by": (TODAY - timedelta(days=1)).isoformat()}))
    assert cli(capsys, "forecast", str(path), "--actor", "tester")[0] == 0
    view = p3_commands.learning_reply([])
    assert forecast in view and "Invented feeds paused" in view and "Prospective forecasts: open 1," in view
    assert "No calibration or accuracy figure" in view and not re.search(r"\d+\s?%", view)
    summary = ln.forecast_summary(ln.Stores())
    assert summary["calibration"] is None and summary["replays_not_counted"] == 1
    # the principal's prediction only after opting in, and the platform's view is already on file
    assert cli(capsys, "predict", forecast, "--expectation", "Likely")[0] == 1
    assert cli(capsys, "prediction-optin", "on")[0] == 0 and cli(capsys, "predict", forecast, "--expectation", "Likely")[0] == 0
    kinds = [r["type"] for r in ln.Stores().records() if r["type"] in ("forecast", "user_prediction")]
    assert kinds.index("forecast") < kinds.index("user_prediction")


class Query:
    def __init__(self, data):
        self.data, self.answers = data, []

    async def answer(self, text=None):
        self.answers.append(text)


def test_rating_from_button_to_register_and_an_unwritable_register_is_said(register, monkeypatch, capsys):
    class Button:
        def __init__(self, text, callback_data):
            self.text, self.callback_data = text, callback_data

    telegram = types.ModuleType("telegram")
    telegram.InlineKeyboardButton, telegram.InlineKeyboardMarkup = Button, lambda rows: rows
    monkeypatch.setitem(sys.modules, "telegram", telegram)
    monkeypatch.setattr(intel_rating, "is_allowed", lambda chat, owner: True)
    sent = []

    async def reply(text, reply_markup=None):
        sent.append((text, reply_markup))

    update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), message=types.SimpleNamespace(reply_text=reply))
    asyncio.run(intel_rating.cmd_rate(update, types.SimpleNamespace(args=["jdg-learn"])))
    data = sent[-1][1][1][0].callback_data                                           # "Changed my view"

    def press():
        query = Query(data)
        asyncio.run(intel_rating.handle_rating_callback(types.SimpleNamespace(effective_chat=update.effective_chat, callback_query=query), None))
        return query.answers[-1]

    assert press() == "Recorded: Changed my view"
    code, out = cli(capsys, "show", "jdg-learn")
    assert code == 0 and [r["rating"] for r in json.loads(out)["ratings"]] == ["changed_view"]
    monkeypatch.setattr(jd.Register, "append", MagicMock(side_effect=OSError("read only")))
    data = data.replace("|c|", "|n|")
    assert press() == "Not recorded."


def test_with_every_flag_off_nothing_is_added_to_the_evening(monkeypatch):
    for name in DELIVERY:
        monkeypatch.setenv(name, "1")
    text = Outbox(monkeypatch, [OPERATOR, FOREIGN, PUBLICATION, IDEA]).send("eod")
    assert SELECTED not in text and ds.VALUE_HEADING not in text and ds.WATCH_HEADING not in text
