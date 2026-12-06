"""Commissioned investigation with simulated consumption only: every refusal in the Increment 3 acceptance paragraph."""
import json
import multiprocessing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from intelligence import commissioning
from intelligence import investigation_brief as ib
from intelligence.commissioning import Refused, config, ledger, records

URL = "https://example.org/report"
ACCOUNTS = {
    "tavily/primary": {"kind": "search", "portfolio": "strategic", "balance": 100, "reserve_floor": 40, "max_mandate_units": 50, "per_call": 2},
    "tavily/second": {"kind": "search", "portfolio": "exploration", "balance": 100, "reserve_floor": 10, "max_mandate_units": 50, "per_call": 2},
    "gemini/paid": {"kind": "model", "portfolio": "strategic", "balance": 10, "reserve_floor": 2, "max_mandate_units": 5, "per_call": 0.5},
}


def write_config(path, **changes):
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    accounts = {k: {"balance_as_of": stamp, "balance_max_age_hours": 24, **v, **changes.get(k.split("/")[1], {})} for k, v in ACCOUNTS.items()}
    path.write_text(json.dumps({"accounts": accounts, "depth_presets": {"targeted": {"model_calls": 20, "searches": 30},
                                                                        "standard": {"model_calls": 2, "searches": 3}}}))


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "inv"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "judgements"))
    monkeypatch.setenv(config.DIR_ENV, str(tmp_path / "com"))
    monkeypatch.setenv(config.CONFIG_ENV, str(tmp_path / "config.json"))
    monkeypatch.setenv(config.FLAG, "1")
    write_config(tmp_path / "config.json")
    ledger.init()
    return tmp_path


def draft(**over):
    return {"question": "Why did the invented widget exchange stop settling payments", "kind": "individual",
            "purposes": ["explanatory", "verification"], "depth": "targeted", "scope": ["widget exchange"], "exclusions": ["named staff"],
            "ceilings": {"tavily/primary": 10, "gemini/paid": 2}, "duration_days": 7, "completion": "Cause stated or not found",
            "value": "Informs a standing question", "opportunity_cost": "Delays another question", **over}


def approved(**over):
    return records.decide(records.propose(draft(**over), by="agent"), "approve", by="principal")


def take(mandate, units=2, account="primary", provider="tavily", purpose="explanatory"):
    return commissioning.authorise(mandate, purpose=purpose, provider=provider, account=account, units=units)


FINDING = {"label": "reported_claim", "text": "The operator reported a configuration fault.", "evidence": [{"url": URL}]}


def outcome(**over):
    return {"status": "completed", "what_changed": "A configuration fault is now the leading explanation.",
            "limitations": "One operator account.", "findings": [FINDING], "challenge": {"by": "second model", "result": "Cause unproven."}, **over}


# ── authority ─────────────────────────────────────────────────────────────────

def test_individual_investigation_completes_within_its_ceiling_and_reconciles():
    mandate = approved()
    for _ in range(3):
        commissioning.settle(take(mandate), 1, "ok")                     # unused half of each reservation released
    commissioning.settle(take(mandate, 0.5, "paid", "gemini"), 0.2, "ok")
    records.record_outcome(mandate, outcome(), by="agent")
    out = records.of_type("mandate_outcome")[-1]
    assert out["spend"] == {"tavily/primary": 3, "gemini/paid": 0.2} and out["closes"]
    assert ledger.reconcile("tavily/primary", 97)["unexplained"] == 0
    assert ledger.reconcile("tavily/primary", 90)["unexplained"] == 7            # use outside the platform is shown, not absorbed
    lines = records.report_lines(mandate)
    assert lines[1].startswith("- What changed:") and any(x.startswith("- Reported:") and URL in x for x in lines)
    with pytest.raises(Refused, match="closed"):
        take(mandate)


def test_standing_mandate_runs_twice_without_further_approval():
    mandate = approved(kind="standing", depth="standard")
    for run in (1, 2):
        for _ in range(3):
            commissioning.settle(take(mandate), 1)
        with pytest.raises(Refused, match="depth limit"):
            take(mandate)
        records.record_outcome(mandate, outcome(), by="agent")
        assert records.of_type("mandate_outcome")[-1]["run"] == run
    assert len(records.of_type("proposal_decision")) == 1 and take(mandate).portfolio == "strategic"


def test_no_mandate_unanswered_declined_and_deferred_are_refused(home):
    with pytest.raises(Refused, match="no mandate"):
        take("MAN-nothing")
    pid = records.propose(draft(), by="agent")
    assert [p["id"] for p in records.pending()] == [pid] and not records.of_type("mandate")      # silence is not approval
    with pytest.raises(Refused, match="no mandate"):
        take(pid)
    records.decide(pid, "defer", by="principal")
    assert records.passive_watch()[0]["id"] == pid and records.pending()
    records.decide(pid, "decline", by="principal")
    assert not records.pending() and records.passive_watch() and not records.of_type("mandate")
    with pytest.raises(Refused, match="already declined"):
        records.decide(pid, "approve", by="principal")


def test_decline_puts_a_linked_investigation_on_watch_and_leaves_its_accepted_assessment(home):
    store = ib.Store()
    ib.open_case(store, "INV-X", "emerging", "Is the invented exchange fragile", actor="a", reason="r")
    store.assessments.append([{"type": "judgement", "id": "INV-X", "version": 1, "assessment": "Held view", "actor": "a"},
                              {"type": "review", "id": "INV-X", "version": 1, "facts": "pass", "reasoning": "pass", "by": "b"}])
    before = store.records()
    pid = records.propose(draft(investigation="INV-X", existing_knowledge_gap="The held case is untested"), by="agent")
    records.decide(pid, "decline", by="principal")
    assert store.register.history("INV-X")[-1].state == "watching"
    pid2 = records.propose(draft(question="A different invented question about ledgers"), by="agent")
    mandate = records.decide(pid2, "approve", by="principal")
    records.record_outcome(mandate, outcome(), by="agent")
    assert store.records()[:len(before)] == before
    assert ib._review(store.records(), "INV-X")["facts"] == "pass" and len(ib._versions(store.records(), "INV-X")) == 1


def test_expired_out_of_scope_and_over_ceiling_are_refused():
    mandate = approved()
    with pytest.raises(Refused, match="expired"):
        commissioning.authorise(mandate, purpose="explanatory", provider="tavily", account="primary", units=1,
                                now=datetime.now(timezone.utc) + timedelta(days=8))
    with pytest.raises(Refused, match="purpose"):
        take(mandate, purpose="anticipatory")
    with pytest.raises(Refused, match="not in the mandate"):
        take(mandate, account="second")
    with pytest.raises(Refused, match="excluded term"):
        records.check_text(mandate, "who are the Named Staff at the exchange")
    take(mandate, 8)
    with pytest.raises(Refused, match="over ceiling"):                          # held reservations count
        take(mandate, 3)
    with pytest.raises(Refused, match="exclusion"):
        records.propose(draft(question="List named staff of another invented firm"), by="agent")


def test_every_unset_number_refuses(home, monkeypatch):
    mandate = approved()
    full = json.loads((home / "config.json").read_text())
    for key in ("balance", "balance_as_of", "balance_max_age_hours", "reserve_floor", "max_mandate_units", "per_call", "portfolio", "kind"):
        broken = json.loads(json.dumps(full))
        del broken["accounts"]["tavily/primary"][key]
        (home / "config.json").write_text(json.dumps(broken))
        with pytest.raises(Refused):
            take(mandate)
    (home / "config.json").write_text(json.dumps({**full, "depth_presets": {}}))
    with pytest.raises(Refused, match="depth preset"):
        take(mandate)
    write_config(home / "config.json", primary={"balance_as_of": "2020-01-01T00:00:00+00:00"})
    with pytest.raises(Refused, match="out of date"):
        take(mandate)
    monkeypatch.delenv(config.CONFIG_ENV)
    with pytest.raises(Refused, match="unapproved"):
        take(mandate)
    with pytest.raises(Refused, match="unapproved"):
        records.propose(draft(question="Another invented question entirely"), by="agent")


def test_flag_off_refuses_and_ledger_loss_or_damage_refuses(home, monkeypatch):
    mandate = approved()
    monkeypatch.delenv(config.FLAG)
    for call in (lambda: take(mandate), lambda: records.propose(draft(), by="a"), lambda: records.decide("PRO-x", "approve", by="a")):
        with pytest.raises(Refused, match="off"):
            call()
    monkeypatch.setenv(config.FLAG, "1")
    path = home / "com" / "ledger.json"
    path.write_text("{")
    with pytest.raises(Refused, match="cannot be read"):
        take(mandate)
    path.unlink()
    with pytest.raises(Refused, match="missing"):
        take(mandate)
    with pytest.raises(Refused, match="restore"):                               # never recreated once mandates exist
        ledger.init()
    (home / "inv" / "register.jsonl").write_text("not json\n")
    with pytest.raises(Refused, match="register cannot be read"):
        take(mandate)


# ── balance, floor, payment, failure ──────────────────────────────────────────

def test_research_cannot_cross_the_core_floor_across_mandates():
    first = approved(kind="standing", ceilings={"tavily/primary": 50})
    second = approved(kind="standing", ceilings={"tavily/primary": 50}, question="Another invented question about ledgers")
    take(first, 50)                                                             # 100 balance - 40 floor = 60 for research
    take(second, 10)
    with pytest.raises(Refused, match="reserve floor"):
        take(second, 1)
    with pytest.raises(Refused, match="reserve floor"):                          # nor may a new individual one be approved over it
        records.propose(draft(question="Third invented question on queues", ceilings={"tavily/primary": 1}), by="agent")


def _race(mandate, queue, start):
    start.wait()
    try:
        take(mandate, 40)
        queue.put("ok")
    except Refused as exc:
        queue.put(str(exc))


def test_two_concurrent_reservations_cannot_exceed_the_balance():
    mandates = [approved(kind="standing", ceilings={"tavily/primary": 50}, question=f"Invented question {w} about ledgers")
                for w in ("alpha", "bravo")]
    context = multiprocessing.get_context("fork")
    for _ in range(5):
        queue, start = context.Queue(), context.Event()
        workers = [context.Process(target=_race, args=(m, queue, start)) for m in mandates]
        for w in workers:
            w.start()
        start.set()
        results = sorted(queue.get(timeout=20) for _ in workers)
        for w in workers:
            w.join(timeout=20)
        assert results.count("ok") == 1 and "reserve floor" in "".join(results)
        data = ledger.load()
        for key, row in data["reservations"].items():
            if row["state"] == "held":
                commissioning.release(key)


def test_payment_stop_means_no_retry_and_no_account_switch(home):
    ceilings = {"tavily/primary": 10, "tavily/second": 10}
    mandate = approved(ceilings=ceilings)
    other = approved(ceilings=ceilings, question="Another invented question about ledgers")
    commissioning.settle(take(mandate), None, "payment_stop")
    for account in ("primary", "second"):
        with pytest.raises(Refused, match="payment stop"):
            take(mandate, account=account)
    with pytest.raises(Refused, match="payment refusal"):                       # the account is stopped for everyone
        take(other)
    with pytest.raises(Refused, match="no unreviewed failure"):
        records.review_failure(mandate, reason="try again", by="principal")
    write_config(home / "config.json", primary={"balance_as_of": datetime.now(timezone.utc).isoformat()})
    assert take(other)                                                          # reconciled account reopens
    with pytest.raises(Refused, match="payment stop"):                           # the stopped investigation does not
        take(mandate)


def test_failed_spend_counts_and_there_is_no_blind_rerun():
    mandate = approved()
    commissioning.settle(take(mandate, 4), None, "failed")
    assert ledger.used(ledger.load(), mandate, "tavily/primary") == 4
    with pytest.raises(Refused, match="blind rerun"):
        take(mandate)
    with pytest.raises(Refused, match="reason is required"):
        records.review_failure(mandate, reason=" ", by="principal")
    records.review_failure(mandate, reason="The query was malformed and has been corrected.", by="principal")
    take(mandate, 6)
    with pytest.raises(Refused, match="over ceiling"):
        take(mandate, 1)


def test_settle_release_and_overrun():
    mandate = approved()
    first = take(mandate)
    commissioning.release(first)
    assert ledger.used(ledger.load(), mandate, "tavily/primary") == 0
    for call in (lambda: commissioning.release(first), lambda: commissioning.settle(first, 1)):
        with pytest.raises(Refused, match="no held reservation"):
            call()
    commissioning.settle(take(mandate), 5)
    with pytest.raises(Refused, match="halted"):
        take(mandate)


# ── proposals, renewal, memory ────────────────────────────────────────────────

def test_duplicate_existing_knowledge_and_renewal_need_a_new_approval():
    mandate = approved()
    with pytest.raises(Refused, match="duplicate"):
        records.propose(draft(question="why did the invented widget exchange stop settling payments?"), by="agent")
    records.record_outcome(mandate, outcome(), by="agent")
    with pytest.raises(Refused, match="existing_knowledge_gap"):
        records.propose(draft(question="What fault stopped the operator configuration"), by="agent")
    wider = records.propose(draft(renews=mandate, ceilings={"tavily/primary": 20}, existing_knowledge_gap="Cause is unproven"), by="agent")
    assert len(records.of_type("mandate")) == 1                                 # proposing expands nothing
    renewed = records.decide(wider, "approve", by="principal")
    assert take(renewed, 20)
    standing = approved(kind="standing", question="Invented standing watch on queues")
    again = records.decide(records.propose(draft(kind="standing", question="Invented standing watch on queues", renews=standing,
                                                 existing_knowledge_gap="Term ending"), by="a"), "approve", by="principal")
    with pytest.raises(Refused, match="superseded"):
        take(standing)
    assert take(again)


def test_findings_need_label_and_traceable_evidence_and_what_changed_comes_first():
    mandate = approved()
    commissioning.settle(take(mandate), 1)
    with pytest.raises(Refused, match="record what changed"):
        records.report_lines(mandate)
    bad = [({"what_changed": ""}, "what_changed"), ({"findings": [{**FINDING, "label": "certain"}]}, "labels"),
           ({"findings": [{**FINDING, "evidence": []}]}, "no traceable evidence"),
           ({"findings": [{**FINDING, "evidence": [{"event_id": "MAN-1234"}]}]}, "not traceable"),
           ({"findings": [{**FINDING, "label": "forecast"}]}, "resolution criteria"),
           ({"findings": [{**FINDING, "label": "established_fact"}]}, "verified_by"), ({"challenge": None}, "challenge")]
    for change, why in bad:
        with pytest.raises(Refused, match=why):
            records.record_outcome(mandate, outcome(**change), by="agent")
    assert not records.of_type("mandate_outcome")
    records.record_outcome(mandate, outcome(status="failed", findings=[], challenge=None), by="agent")
    assert records.of_type("mandate_outcome")[-1]["closes"] is False
    assert not records.of_type("judgement")


def test_a_stated_view_is_argued_blind_and_changes_only_for_a_recorded_reason():
    view = records.state_view("Is the invented exchange concentrated", "POSITION: it is not concentrated", by="principal")
    assert "POSITION" not in json.dumps(records.blind_brief(view))
    with pytest.raises(Refused, match="before seeing"):
        records.reveal_view(view)
    records.argue_view(view, "It looks concentrated on one clearing provider.", [{"url": URL}], by="agent")
    assert records.reveal_view(view).startswith("POSITION")
    with pytest.raises(Refused, match="already recorded"):
        records.argue_view(view, "Actually not.", [{"url": URL}], by="agent")
    with pytest.raises(Refused, match="not a reason"):
        records.revise_view(view, "Agreed.", reason_kind="principal_view", reason="they said so", by="agent")
    with pytest.raises(Refused, match="not already cited"):
        records.revise_view(view, "Less so.", reason_kind="new_evidence", reason="more", sources=[{"url": URL}], by="agent")
    records.revise_view(view, "Less so.", reason_kind="new_evidence", reason="A second provider exists.",
                        sources=[{"url": URL + "/2"}], by="agent")
    assert records.of_type("view_argument") and records.of_type("view_revision")


def test_every_listed_ungoverned_path_exists():
    from intelligence.commissioning import paths
    root = Path(__file__).resolve().parents[1]
    assert [p for p, _ in paths.UNGOVERNED if not (root / p).is_file()] == []
