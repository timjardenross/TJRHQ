"""A mandated run investigates the approved question, through the real commissioning package and the real router handler on an
ephemeral port; model and search stubbed. Publication is refused, a clean run records its own unverified
outcome, and improvement proposals are listed and answered on request. All fixtures are invented."""
import asyncio
import json
import re
import sys
import types

import pytest

from core.security import public_agent_route as route
from intelligence import agent
from intelligence import judgements as jd
from intelligence import p3_evaluation as pe
from intelligence.commissioning import ledger, records
from telegram_bots.xo import p3_commands
from tests.test_agent_mandate import (  # noqa: F401 - real router on an ephemeral port
    EVENT,
    TODAY,
    world,
)
from tests.test_commissioning import (  # noqa: F401
    approved,
    draft,
    home,
)

ASKED = "Why did the invented widget exchange stop settling payments"             # tests.test_commissioning.draft()
OWN = "invented widget exchange outage history"
STRAY = "latest ransomware advisories for water utilities"
EXCLUDED = "invented widget exchange named staff"
FOLLOW_UP = "which invented widget exchange component failed first"
CLAIM = "The invented exchange may remain exposed to a further outage."


def judgement(ref, assessment=CLAIM):
    return {"slug": "OUTAGE", "area": "sector", "change": "new", "assessment": assessment,
            "facts": [{"quote": "There were 3 outages in the year.", "refs": [ref]}], "reasoning": "The reported outages suggest it.",
            "key_assumption": "The count is complete and current.", "confidence": "limited", "uncertainty": "The cause is not stated.",
            "competing_explanation": "The outages may be unrelated.", "australian_relevance": "",
            "implications": "Further outages may occur."}


@pytest.fixture
def analyst(world, monkeypatch):  # noqa: F811
    """A model stub that answers each stage with a judgement the evidence supports. ``world.prompts`` is every prompt sent."""
    world.prompts, world.queries, world.assessment, world.fail_stage = [], [], CLAIM, ""

    def model(name, prompt, *a, **k):
        world.sent.append("model")
        world.prompts.append(prompt)
        ref = (re.findall(r"src-[a-z]{4}", prompt) or ["src-none"])[0]
        if prompt.startswith("You are the researcher"):
            stage, reply = "research", {"leads": [], "gaps": [], "research": {"search": [OWN, STRAY, EXCLUDED]}}
        elif prompt.startswith("You are the independent challenger"):
            stage, reply = "challenge", {"challenges": [{"index": 0, "critique": "One origin only."}], "research": {"search": [STRAY]}}
        elif prompt.startswith("You are the verifier"):
            stage, reply = "verify", {"results": [{"index": 0, "verdict": "pass", "unsupported": []}]}
        elif prompt.startswith("You are the editor"):
            stage, reply = "synthesise", {"executive": [{"judgement": 0, "sentence": world.assessment}]}
        else:
            stage, reply = "assess", {"judgements": [judgement(ref, world.assessment)], "research": {"search": [FOLLOW_UP, STRAY]},
                                      "investigations": [{"question": "unrelated standing question", "status": "open"}]}
        if stage == world.fail_stage:
            raise OSError("connection reset")
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}], "modelVersion": "flash",
                "usageMetadata": {"promptTokenCount": 100_000, "candidatesTokenCount": 1_000}}
    inner = route.tavily_links

    def search(question, *a, **k):
        world.queries.append(question)
        return inner(question, *a, **k)
    monkeypatch.setattr(world.app, "_gemini_generate", model)
    monkeypatch.setattr(route, "tavily_links", search)
    monkeypatch.setattr(route, "preferences", lambda *a: ["Cover every sector broadly."])
    monkeypatch.setattr(route, "requirements", lambda *a: ["Invented general requirement on water."])
    return world


def standing_mandate(world, monkeypatch):  # noqa: F811
    mandate = approved(kind="standing", question="Invented widget exchange resilience watch", existing_knowledge_gap="none")
    monkeypatch.setenv("PDB_P3_MANDATE_ID", mandate)
    monkeypatch.setenv("PDB_AGENT_FORCE", "1")
    return mandate


# ── the approved question reaches research, search, analysis, challenge and the record ──

def test_a_mandated_run_investigates_the_approved_question_and_records_it(analyst):
    live = jd.Register()
    live.append([{"type": "note", "id": "seed"}])
    before = live.path.read_bytes()
    result = agent.run_live(publish=False)
    assert result["status"] == "ok", (result.get("error"), result.get("not_carried"))
    assert result["investigation"] == {"question": ASKED, "scope": ["widget exchange"], "exclusions": ["named staff"]}
    # research, assess, challenge, revise, verify and synthesise each carried it, and none of the general brief
    assert len(analyst.prompts) == 6
    for prompt in analyst.prompts:
        assert "APPROVED INVESTIGATION" in prompt and ASKED in prompt and "named staff" in prompt
        for general in ("Invented general requirement", "Cover every sector", "STANDING JUDGEMENTS\n", "ACCEPTED INVESTIGATIONS\n",
                        "INTELLIGENCE REQUIREMENTS\n"):
            assert general not in prompt
    # the approved question is searched first; the stray and excluded questions never leave
    assert analyst.queries == [ASKED, OWN]
    outcome = records.of_type("mandate_outcome")[-1]
    assert outcome["mandate"] == analyst.mandate and outcome["recorded_by"] == "platform" and outcome["verified"] is False
    assert outcome["findings"] == [{"label": "analytical_judgement", "text": CLAIM,
                                    "evidence": [{"event_id": EVENT}]}]
    assert outcome["what_changed"] == CLAIM and outcome["open_questions"] == [FOLLOW_UP] and outcome["closes"]
    assert any("not verified by a person" in line for line in records.report_lines(analyst.mandate))
    # kept in the mandate's own register; the live register and the agent's standing questions are untouched
    assert (route.agent_dir() / "mandated" / analyst.mandate / "register.jsonl").exists()
    assert live.path.read_bytes() == before and not (route.agent_dir() / "shadow").exists()
    assert not route.investigation_history() and "hypothesis_step" not in result


def test_a_judgement_outside_the_approval_is_not_a_finding(analyst):
    analyst.assessment = "Services may face a further outage this year."
    result = agent.run_live(publish=False)
    assert result["status"] == "abstained" and result["issued"] == [], result.get("error")
    assert any("outside the approved question" in n for n in result["not_carried"])          # names neither scope nor question
    assert result["outcome"]["recorded"]
    assert records.of_type("mandate_outcome")[-1]["status"] == "nothing_found"


def test_a_standing_mandate_runs_again_without_hand_entry(analyst, monkeypatch):
    mandate = standing_mandate(analyst, monkeypatch)
    analyst.assessment = "The invented widget exchange may remain exposed to a further outage."
    monkeypatch.setattr(route.base, "read_rows", _rows_naming_widget(route.base.read_rows))
    first = agent.run_live(publish=False)
    second = agent.run_live(publish=False)
    assert first["outcome"]["recorded"] and second["status"] in ("ok", "abstained"), second.get("error")
    assert [o["run"] for o in records.of_type("mandate_outcome")] == [1, 2] and second["outcome"]["recorded"]
    assert not records.closed_why(mandate, records._read())


def _rows_naming_widget(inner):
    def read(table, query):
        return [{**r, "raw_title": "Invented widget exchange outage"} if table == "intelligence_events" else r for r in inner(table, query)]
    return read


# ── the agent cannot substitute or widen the question ──

def test_the_caller_cannot_send_or_swap_a_question(analyst):
    import urllib.request

    base = {"stage": "research", "as_of": TODAY.isoformat(), "event_ids": [EVENT], "urls": [], "draft": "",
            "mandate_id": analyst.mandate, "purpose": "explanatory"}
    for extra in ({"question": STRAY}, {"brief": {"question": STRAY}}, {"mandate": {"question": STRAY}}):
        request = urllib.request.Request(f"{agent.os.environ['MODEL_ROUTER_URL']}/api/model/{route.TASK}", method="POST",
                                         data=json.dumps({**base, **extra}).encode(), headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=20)  # nosec B310 - the local test server
        assert refused.value.code == 400
    assert not analyst.sent


def test_a_reply_from_another_approval_cannot_be_sent_back(analyst, monkeypatch):
    foreign = json.dumps({"research": {"search": [STRAY]}})
    route.record_output(foreign)                                    # a reply the route once returned, under no mandate
    for bound in ("", "MAN-other"):
        route.bind_reply(foreign, bound)
        for stage in ("search", "challenge"):
            with pytest.raises(agent.Unavailable, match="not produced under this mandate"):
                agent.call_router(stage, TODAY, [] if stage == "search" else [EVENT], [], foreign)
    assert not analyst.sent


@pytest.mark.parametrize("why", ["screen", "redaction"])
def test_a_question_that_cannot_be_sent_as_approved_is_refused_not_replaced(analyst, monkeypatch, why):
    if why == "screen":
        monkeypatch.setattr(route.base, "person_spans", lambda text: [(0, 8)] if "widget" in text else [])
        monkeypatch.setattr(route.base, "sensitive", lambda texts, detector: {k: "x" for k, v in texts.items() if "widget" in v})
    else:
        monkeypatch.setattr(analyst.app, "redact_pii",
                            lambda text, **k: types.SimpleNamespace(redacted_text=text.replace("widget", "<X>"), findings=[]))
    result = agent.run_live(publish=False)
    assert result["status"] == "unavailable" and "mandate refused" in result["error"] and not analyst.sent
    assert not ledger.load()["reservations"] and not records.of_type("mandate_outcome")


# ── publication ──

def test_a_mandated_run_is_never_published(analyst, monkeypatch):
    monkeypatch.setenv("PDB_AGENT_PUBLISH", "1")
    for publish in (None, True):
        result = agent.run_live(publish=publish)
        assert result["status"] == "refused" and "D2" in result["error"] and result["published"] is False
    assert not analyst.sent and not jd.Register().path.exists() and not ledger.load()["reservations"]


# ── recording never passes a block ──

@pytest.mark.parametrize("stage", ["assess", "challenge", "synthesise"])
def test_a_run_with_a_failed_call_records_nothing_and_stays_blocked(analyst, monkeypatch, stage):
    standing_mandate(analyst, monkeypatch)
    monkeypatch.setattr(route.base, "read_rows", _rows_naming_widget(route.base.read_rows))
    analyst.assessment = "The invented widget exchange may remain exposed to a further outage."
    analyst.fail_stage = stage
    result = agent.run_live(publish=False)
    assert not records.of_type("mandate_outcome") and not result.get("outcome", {}).get("recorded"), result
    sent = len(analyst.sent)
    assert agent.run_live(publish=False)["status"] == "refused" and len(analyst.sent) == sent


def test_the_platform_cannot_record_over_an_unsettled_or_failed_call(analyst):
    nothing = {"status": "nothing_found", "what_changed": "Nothing.", "limitations": "None read."}
    with pytest.raises(records.Refused, match="booked nothing"):
        records.record_outcome(analyst.mandate, nothing, by="platform", platform=True)
    held = ledger.authorise(analyst.mandate, purpose="explanatory", provider="gemini", account="paid", units=0.5)
    with pytest.raises(records.Refused, match="unsettled"):
        records.record_outcome(analyst.mandate, nothing, by="platform", platform=True)
    ledger.settle(held.id, None, "failed")
    with pytest.raises(records.Refused, match="not been reviewed"):
        records.record_outcome(analyst.mandate, nothing, by="platform", platform=True)
    assert not records.of_type("mandate_outcome")


def test_a_run_whose_search_did_not_complete_is_left_for_a_person(analyst, monkeypatch):
    monkeypatch.delenv("PDB_AGENT_SEARCH_ENABLED")
    result = agent.run_live(publish=False)
    assert result["outcome"]["recorded"] is False and not records.of_type("mandate_outcome")
    assert agent.run_live(publish=False)["status"] == "refused"


# ── improvement proposals ──

def test_proposals_are_listed_on_request_and_answered_by_the_owner(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv(pe.FLAG, "1")
    ext = types.ModuleType("telegram.ext")
    ext.CommandHandler = lambda name, fn: (name, fn)
    monkeypatch.setitem(sys.modules, "telegram", types.ModuleType("telegram"))
    monkeypatch.setitem(sys.modules, "telegram.ext", ext)
    handlers, replies = [], []
    p3_commands.register(types.SimpleNamespace(add_handler=handlers.append), 1)
    handler = dict(handlers)["improvements"]
    monkeypatch.setattr(p3_commands, "is_allowed", lambda chat, owner: chat == owner)

    def say(*args, chat=1):
        async def reply(text):
            replies.append(text)
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=chat), message=types.SimpleNamespace(reply_text=reply))
        asyncio.run(handler(update, types.SimpleNamespace(args=list(args))))
        return replies[-1] if replies else ""

    first = pe.propose("Show invented depot items", "Two were not shown", "miss log", "Add a watch section")
    second = pe.propose("Rank invented pumps higher", "Ranked low", "sample rating", "Change the weight")
    assert say(chat=2) == ""                                                    # a stranger gets nothing
    shown = say()
    assert first in shown and second in shown and "Cause: Two were not shown" in shown and "Change the weight" in shown
    assert say(first, "accept").startswith(f"Recorded: {first} accept") and "Nothing is applied" in replies[-1]
    assert say(second, "reject").startswith("Not recorded") and say(second, "reject", "too", "narrow").startswith("Recorded")
    assert say(first, "reject", "again").startswith("Not recorded")
    assert say() == "No improvement proposal is waiting."
    everything = say("all")
    assert "[approved]" in everything and "[rejected]" in everything and "Rejected because: too narrow" in everything
    assert pe.main(["proposals", "--all"]) == 0 and pe.main(["accept", "EVO-none"]) == 1
    third = pe.propose("Third invented change", "Cause", "Evidence", "Change")
    assert pe.main(["accept", third]) == 0 and not pe.proposal_lines()
