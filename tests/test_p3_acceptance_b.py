"""Functional acceptance of Priority 3 increments 3, 4, 5 and the evaluation paragraph, with the flags on and SIMULATED providers.

Agenda item -> proposal -> XO answer (fake updates) -> mandate -> the agent through the real router handler on an ephemeral port
(model and search stubbed) -> reservations -> settlement -> recorded outcome -> next run -> delivery sections. Functional acceptance
only: nothing here says anything about operation in production. All fixtures are invented."""
import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.security import public_agent_route as route
from intelligence import agenda, agent, comparative, p3_delivery
from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence import p3_evaluation as pe
from intelligence.commissioning import Refused, config, ledger, records
from intelligence.commissioning import xo as commissioning_xo
from intelligence.commissioning.__main__ import main as commissioning_cli
from tests.test_agent_mandate import (  # noqa: F401 - real router on an ephemeral port
    MODEL_USD,
    QUESTION,
    world,
)
from tests.test_commissioning import (  # noqa: F401
    FINDING,
    URL,
    approved,
    draft,
    home,
    outcome,
    take,
)

ROOT = Path(__file__).resolve().parents[1]
BARRED = "https://www.theguardian.com/invented"
TODAY = datetime.now(jd.TZ).date()
ITEM = "How would an invented clearing house cope with a lost fuel supply?"
TERMS = {"kind": "standing", "purposes": ["explanatory"], "depth": "targeted", "scope": ["invented clearing"],
         "exclusions": ["named staff"], "ceilings": {"gemini/paid": 5, "tavily/primary": 20}, "duration_days": 14,
         "completion": "Answered or not found", "value": "Informs a standing question", "opportunity_cost": "Delays another"}
BRIEF = "<b>MORNING</b>\n• A line\n\n<b>INTELLIGENCE LIMITATIONS</b>\n• Narrow\n"


class Chat:
    """A fake Telegram update: what was replied or edited, nothing sent."""

    def __init__(self, data="", args=None):
        self.said = []

        async def say(text, **kw):
            self.said.append((text, kw.get("reply_markup")))

        async def answer():
            return None

        self.context = SimpleNamespace(args=args or [])
        self.update = SimpleNamespace(effective_chat=SimpleNamespace(id=1), message=SimpleNamespace(reply_text=say),
                                      callback_query=SimpleNamespace(data=data, answer=answer, edit_message_text=say))


def listed(*args, allowed=lambda c: True):
    chat = Chat(args=list(args))
    asyncio.run(commissioning_xo.cmd_proposals(chat.update, chat.context, allowed=allowed, keyboard=lambda row: row))
    return chat.said


def tap(word, proposal, allowed=lambda c: True):
    chat = Chat(data=f"cm|{word}|{proposal}")
    asyncio.run(commissioning_xo.handle_callback(chat.update, chat.context, allowed=allowed))
    return "".join(t for t, _ in chat.said)


def from_agenda(text=ITEM, **over):
    key = agenda.add(text, by="principal", today=TODAY)
    return key, agenda.propose(key, {**TERMS, **over}, by="principal", today=TODAY)


def watch_prompts(w, monkeypatch):
    prompts, inner = [], w.app._gemini_generate

    def model(*a, **k):
        prompts.append(repr(a) + repr(k))
        return inner(*a, **k)
    monkeypatch.setattr(w.app, "_gemini_generate", model)
    return prompts


def mandate_rows(mandate):
    return [r for r in ledger.load()["reservations"].values() if r["mandate"] == mandate]


def snapshot(folder):
    return {p.name: p.read_bytes() for p in Path(folder).glob("*") if p.is_file() and p.name != "lock"}


# ── increments 3 and 4: the whole chain ──────────────────────────────────────

def test_whole_chain_standing_mandate_two_runs_without_per_call_approval(world, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    monkeypatch.setenv(commissioning_xo.FLAG, "1")
    monkeypatch.setenv("PDB_AGENT_FORCE", "1")
    prompts = watch_prompts(world, monkeypatch)
    jd.Register().append([{"type": "note", "id": "seed"}])                     # a live register that must not change
    live = snapshot(jd.Register().dir)

    key, proposal = from_agenda()
    shown = listed()
    assert any(ITEM in text and "No answer means no research." in text and [b[0] for b in keys] == ["Approve", "Decline", "Defer"]
               for text, keys in shown)
    # unanswered: the proposal starts nothing
    monkeypatch.setenv("PDB_P3_MANDATE_ID", proposal)
    assert agent.run_live(publish=False)["status"] == "refused" and not world.sent
    assert tap("approve", proposal, allowed=lambda c: False) == "" and not records.decision_of(proposal, records._read())
    said = tap("approve", proposal)
    mandate = records.of_type("mandate")[-1]["id"]
    assert mandate in said and records.of_type("mandate")[-1]["question"] == ITEM
    monkeypatch.setenv("PDB_P3_MANDATE_ID", mandate)
    decisions = len(records.of_type("proposal_decision"))

    first = agent.run_live(publish=False)
    assert first["status"] == "abstained", first.get("error")
    sent_first = len(world.sent)
    booked = mandate_rows(mandate)
    assert sent_first == len(booked) > 1 and {r["state"] for r in booked} == {"settled"}
    assert first["agenda"]["questions"] == 1 and ITEM in prompts[0] and QUESTION not in prompts[0]
    # the platform recorded what the run found, so the next run is not blocked on hand entry
    assert first["outcome"]["recorded"] and records.of_type("mandate_outcome")[-1]["recorded_by"] == "platform"
    assert "not verified by a person" in "\n".join(records.report_lines(mandate))

    follow_up = "How long could the invented clearing house run without that fuel supply?"
    result = tmp_path / "outcome.json"
    result.write_text(json.dumps(outcome(open_questions=[follow_up])))
    assert commissioning_cli(["outcome", mandate, str(result), "--by", "analyst"]) == 0       # a person may still add theirs
    seen = len(prompts)
    second = agent.run_live(publish=False)
    assert second["status"] == "abstained", second.get("error")
    assert len(world.sent) > sent_first and len(world.sent) == len(mandate_rows(mandate))
    assert any(follow_up in p for p in prompts[seen:])                         # the open question reaches the next run
    assert second["agenda"]["questions"] == 0 and len(route.investigation_history()) == 2
    assert len(records.of_type("proposal_decision")) == decisions and len(records.of_type("mandate")) == 2

    assert [(o["run"], o.get("recorded_by", "person")) for o in records.of_type("mandate_outcome")] == [
        (1, "platform"), (2, "person"), (3, "platform")]
    data = ledger.load()
    models = sum(r["kind"] == "model" for r in mandate_rows(mandate))
    assert ledger.used(data, mandate, "gemini/paid") == pytest.approx(models * MODEL_USD) and models * MODEL_USD <= 5
    assert ledger.reconcile("tavily/primary", 100 - ledger.used(data, mandate, "tavily/primary"))["unexplained"] == pytest.approx(0)

    # delivery: on request from XO, "what changed" first, labelled, with evidence
    commissioning_cli(["outcome", mandate, str(result), "--by", "analyst"])
    report = listed("report", mandate)[0][0]
    assert report.index("What changed:") < report.index("Reported:") and URL in report and "not independent assurance" in report
    # delivery: the brief shows only what the AI proposes, as unapproved
    brief = p3_delivery.morning_additions(BRIEF, TODAY)
    assert p3_delivery.AGENDA_HEADING in brief and QUESTION in brief and "unapproved" in brief and "Verified" not in brief
    assert key not in brief.split(p3_delivery.AGENDA_HEADING)[1]               # the principal's own item is not an AI proposal
    # nothing entered an accepted judgement, case or live register
    assert snapshot(jd.Register().dir) == live
    assert not [r for r in ib.Store().records() if r.get("type") in ("judgement", "review")]
    assert not [r for r in jd.Register(route.agent_dir() / "shadow").records() if r.get("type") == "judgement"]


def test_decline_and_defer_from_xo_start_nothing_and_stay_on_passive_watch(world, monkeypatch):  # noqa: F811
    monkeypatch.setenv(commissioning_xo.FLAG, "1")
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    for word, state in (("decline", "declined"), ("defer", "deferred")):
        _, proposal = from_agenda(f"Does an invented {word} depot rely on one water pump vendor?", existing_knowledge_gap="none")
        assert state in tap(word, proposal)
        assert proposal in [p["id"] for p in records.passive_watch()]
        monkeypatch.setenv("PDB_P3_MANDATE_ID", proposal)
        assert agent.run_live(publish=False)["status"] == "refused"
    assert not world.sent and len(records.of_type("mandate")) == 1             # only the fixture's own
    monkeypatch.delenv(commissioning_xo.FLAG)
    assert listed() == [] and tap("approve", proposal) == ""                   # flag off: silent, nothing recorded
    assert records.decision_of(proposal, records._read()) == "deferred"


def test_an_individual_investigation_completes_within_its_ceiling_and_closes(world, tmp_path):  # noqa: F811
    first = agent.run_live(publish=False)
    assert first["status"] == "abstained", first.get("error")
    spent = ledger.used(ledger.load(), world.mandate, "gemini/paid")
    assert 0 < spent <= 2 and ledger.used(ledger.load(), world.mandate, "tavily/primary") <= 10
    assert first["outcome"]["recorded"] and records.of_type("mandate_outcome")[-1]["closes"]
    sent = len(world.sent)
    again = agent.run_live(publish=False)
    assert again["status"] in ("refused", "unchanged") and len(world.sent) == sent
    with pytest.raises(Refused, match="closed"):
        take(world.mandate)


def test_a_crash_between_reserve_and_settle_stays_counted_and_is_not_rerun_blindly(world):  # noqa: F811
    held = take(world.mandate, 0.5, "paid", "gemini")                          # reserved, never settled
    refused = agent.run_live(publish=False)
    assert refused["status"] == "refused" and not world.sent
    assert ledger.used(ledger.load(), world.mandate, "gemini/paid") == 0.5
    standing = approved(kind="standing", question="Invented standing watch on queues", existing_knowledge_gap="none")
    lost = take(standing, 0.5, "paid", "gemini")
    records.record_outcome(standing, outcome(status="failed", findings=[], challenge=None), by="analyst")
    assert records.of_type("mandate_outcome")[-1]["unsettled"] == 1
    assert any("unsettled" in line for line in records.report_lines(standing))
    assert ledger.used(ledger.load(), standing, "gemini/paid") == 0.5 and lost.id != held.id
    take(standing, 0.5, "paid", "gemini")


def test_a_payment_stop_is_one_request_then_nothing_on_any_account(world, monkeypatch):  # noqa: F811
    import urllib.error
    world.model_error = urllib.error.HTTPError("u", 402, "Payment Required", {}, None)
    assert agent.run_live(publish=False)["status"] == "unavailable" and world.sent == ["model"]
    world.model_error = None
    for _ in range(2):
        assert agent.run_live(publish=False)["status"] == "refused"
    for stage in ("research", "assess"):
        with pytest.raises(agent.Unavailable):
            agent.call_router(stage, TODAY, [], [])
    assert world.sent == ["model"]
    for account, provider in (("second", "tavily"), ("primary", "tavily")):
        with pytest.raises(Refused):
            take(world.mandate, 2, account, provider)


def test_concurrent_reservations_cannot_exceed_the_balance_or_cross_the_floor(home):  # noqa: F811
    both = [approved(kind="standing", ceilings={"tavily/primary": 50}, question=f"Invented question {w} about ledgers")
            for w in ("alpha", "bravo")]
    gate, results = threading.Barrier(12), []

    def race(mandate):
        gate.wait()
        try:
            results.append(take(mandate, 10).units)
        except Refused:
            results.append(0)
    threads = [threading.Thread(target=race, args=(both[n % 2],)) for n in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(results) == 12 and sum(results) == 60                           # 100 balance less the 40 floor, no more


def test_every_refusal_case_is_refused(home, monkeypatch):  # noqa: F811
    with pytest.raises(Refused, match="no mandate"):
        take("MAN-none")
    unanswered = records.propose(draft(), by="agent")
    with pytest.raises(Refused, match="no mandate"):
        take(unanswered)
    mandate = records.decide(unanswered, "approve", by="principal")
    later = datetime.now(timezone.utc) + timedelta(days=8)
    cases = (("expired", lambda: ledger.authorise(mandate, purpose="explanatory", provider="tavily", account="primary", units=2, now=later)),
             ("out of scope", lambda: take(mandate, purpose="anticipatory")),
             ("out of scope", lambda: take(mandate, account="second")),
             ("out of scope", lambda: records.check_text(mandate, "the named staff of the exchange")),
             ("over ceiling", lambda: take(mandate, 11)))
    for why, attempt in cases:
        with pytest.raises(Refused, match=why):
            attempt()
    monkeypatch.delenv(config.CONFIG_ENV)
    with pytest.raises(Refused, match="unapproved"):
        take(mandate)
    assert not ledger.load()["reservations"]


def test_standing_judgements_count_as_existing_knowledge(home):  # noqa: F811
    jd.Register().append([{"type": "judgement", "id": "J-INV", "assessment": "The invented widget exchange has one settlement path.",
                           "run_date": TODAY.isoformat()}])
    with pytest.raises(Refused, match="J-INV"):
        records.propose(draft(), by="agent")
    assert records.propose(draft(existing_knowledge_gap="The cause of the stop is not covered"), by="agent")


def test_findings_are_labelled_traceable_permitted_and_never_self_verified(home):  # noqa: F811
    mandate = approved()
    for bad, why in (({**FINDING, "evidence": [{"url": BARRED}]}, "excluded publisher"),
                     ({**FINDING, "label": "established_fact", "verified_by": "Analyst"}, "not verified by the author"),
                     ({**FINDING, "evidence": []}, "no traceable evidence"), ({**FINDING, "label": "sure"}, "labels")):
        with pytest.raises(Refused, match=why):
            records.record_outcome(mandate, outcome(findings=[bad]), by="analyst")
    assert not records.of_type("mandate_outcome")
    records.record_outcome(mandate, outcome(), by="analyst")
    assert not records.of_type("judgement")                                    # a finding creates no accepted judgement


def test_a_stated_view_is_challenged_blind_through_the_owner_tool(home, tmp_path, capsys):  # noqa: F811
    def run(*args, body=None):
        if body is not None:
            (tmp_path / "view.json").write_text(json.dumps(body))
        code = commissioning_cli([str(tmp_path / "view.json") if a == "FILE" else a for a in args])
        return code, capsys.readouterr().out.strip()

    _, view = run("view-state", "FILE", "--by", "principal", body={"question": "Is the invented exchange concentrated",
                                                                   "position": "POSITION: it is not"})
    assert "POSITION" not in run("view-brief", view)[1] and run("view-reveal", view)[0] == 1
    assert run("view-argue", view, "FILE", "--by", "analyst", body={"argument": "It relies on one provider.", "sources": [{"url": URL}]})[0] == 0
    assert run("view-reveal", view)[1].startswith("POSITION")
    assert run("view-revise", view, "FILE", "--by", "analyst", body={"argument": "Agreed.", "reason_kind": "principal_view", "reason": "said"})[0] == 1
    assert run("view-revise", view, "FILE", "--by", "analyst",
               body={"argument": "Less so.", "reason_kind": "failed_assumption", "reason": "A second provider exists."})[0] == 0


def test_the_example_limits_load_only_once_balances_are_entered(home, monkeypatch):  # noqa: F811
    example = json.loads((ROOT / "intelligence" / "commissioning" / "limits.example.json").read_text(encoding="utf-8"))
    path = home / "limits.json"
    monkeypatch.setenv(config.CONFIG_ENV, str(path))
    path.write_text(json.dumps(example))
    for name in example["accounts"]:
        with pytest.raises(Refused):
            config.account(name)                                               # unfilled: refused
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    for held in example["accounts"].values():
        held.update(balance=5000, balance_as_of=stamp)
    example["accounts"]["gemini/paid"]["balance"] = 11.0
    path.write_text(json.dumps(example))
    assert all(config.account(name) for name in example["accounts"])
    assert [config.depth(d)["model"] for d in config.DEPTHS] == [8, 8, 10]
    terms = {"ceilings": {"gemini/paid": 0.15, "tavily/primary": 30}}
    mandate = approved(**terms)
    take(mandate, 0.05, "paid", "gemini")
    take(mandate, 2)
    for account in ("firecrawl/primary", "firecrawl/secondary", "brightdata/primary"):
        with pytest.raises(Refused, match="ceiling"):
            approved(ceilings={account: 1}, question=f"Invented question for {account.replace('/', ' ')}", existing_knowledge_gap="none")


# ── increment 5 ──────────────────────────────────────────────────────────────

def _comparison_record(source_url="https://example.org/b"):
    return {"question": "Does grounding practice teach anything about failover testing?", "purpose": "Test an analogy.",
            "existing_knowledge": "Two held judgements.", "context": "Invented aviation maintenance.", "conditions": "Mandatory reporting.",
            "limits": "One case.", "uncertainty": "Transfer is untested.", "similarities": ["Single supplier."],
            "differences": ["No regulator mandates it."], "contrary_evidence": ["None found where searched."],
            "failures": ["One programme lapsed."], "successes": ["One programme found a fault early."],
            "evidence": [{"ref": "E1", "source": "Example Board", "url": "https://example.org/a"},
                         {"ref": "E2", "source": "Example Institute", "url": source_url}],
            "lessons": [{"text": "Rehearsal finds hidden coupling.", "strength": "plausible", "refs": ["E1"]},
                        {"text": "Payments might benefit.", "strength": "speculative"}]}


def test_a_checked_comparison_reaches_the_morning_brief_once_and_is_skippable(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PDB_AGENT_DIR", str(home / "agent"))
    monkeypatch.setenv(comparative.DIR_ENV, str(home / "comparative"))
    monkeypatch.setenv(comparative.FLAG, "1")
    with pytest.raises(ValueError, match="excluded publisher"):
        comparative.record(_comparison_record(BARRED), author="analyst", today=TODAY)
    key = comparative.record(_comparison_record(), author="analyst", today=TODAY)
    assert p3_delivery.morning_additions(BRIEF, TODAY) == BRIEF                # unchecked: not offered
    comparative.check(key, "pass", by="second reader")
    brief = p3_delivery.morning_additions(BRIEF, TODAY)
    assert p3_delivery.DEVELOPMENTAL_HEADING in brief and "Optional" in brief and f"skip {key}" in brief
    assert "Important differences" in brief and "Contrary evidence" in brief and "Speculative lesson" in brief
    comparative.skip(key)
    assert p3_delivery.morning_additions(BRIEF, TODAY) == BRIEF
    assert p3_delivery.morning_additions(BRIEF, TODAY + timedelta(days=7)) == BRIEF            # no nudge, nothing repeated
    interest = comparative.add_interest("aviation maintenance", source="typed by principal", today=TODAY)
    comparative.edit_interest(interest, today=TODAY, days=3)
    assert comparative.interests(TODAY + timedelta(days=4))[0]["expired"]
    comparative.remove_interest(interest)
    assert comparative.interests(TODAY) == []


# ── evaluation ───────────────────────────────────────────────────────────────

def test_a_sample_rating_leads_to_a_proposal_and_a_rejected_proposal_is_kept(home):  # noqa: F811
    register = jd.Register()
    rows = [{"event_id": "e1", "raw_title": "Invented pump failure", "disposition": "SUPPRESS", "source_name": "Example Wire"},
            {"event_id": "e2", "raw_title": "Barred story", "disposition": "SUPPRESS", "source_name": "Guardian Australia",
             "canonical_url": BARRED}]
    offered = "\n".join(pe.weekly_offer(rows, register=register, env={pe.FLAG: "1"}))
    assert "Invented pump failure" in offered and "Barred" not in offered and "Optional" in offered.title()
    week = pe.week_key(datetime.now(timezone.utc))
    pe.record_rating(week, 1, "wanted", register=register)
    assert pe.sample_summary(register.records())["rated"] == 1 and pe.record_seed_misses(register) == 2
    number = pe.propose("Consequence rule misses pump failures", "Disposition set before impact is read",
                        f"Sample {week} item 1", "Read stated impact first", root=home / "proposals")
    assert pe.reject(number, "Too narrow", root=home / "proposals")
    kept = " ".join(p.read_text() for p in (home / "proposals").rglob("*") if p.is_file())
    assert number in kept and "Too narrow" in kept


# ── excluded publisher and authority ─────────────────────────────────────────

def test_an_excluded_publisher_appears_in_no_priority_3_output(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PDB_AGENT_DIR", str(home / "agent"))
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    monkeypatch.setenv(commissioning_xo.FLAG, "1")
    assert route.barred(BARRED, set())                                         # never read by research
    agenda.store().append([{"type": "entry", "id": "A-O-bad", "kind": "opportunity", "text": "Invented barred lead",
                            "run_date": TODAY.isoformat(), "sources": [BARRED]}])
    records.propose(draft(question="What does https://www.theguardian.com/x say about the invented depot"), by="agent")
    assert p3_delivery.morning_additions(BRIEF, TODAY) == BRIEF
    assert listed() == [("No research proposal is waiting.", None)]
    # a person's own question that only names the publisher is not publisher content, and is listed
    records.propose(draft(question="What did Guardian Australia report about the invented depot"), by="agent")
    assert "invented depot" in listed()[0][0]


def test_only_a_persons_answer_creates_a_mandate_and_no_research_module_can_give_one():
    for name in ("intelligence/agent.py", "intelligence/agenda.py", "intelligence/scheduler.py", "core/model-router/app.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "records.decide" not in text and "commissioned.decide" not in text, name
