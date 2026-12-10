"""Targeted acceptance tests for the ed-2 revision: integrity rules R1-R4, confidence calibration, evidence-pointer honesty, operational representation and the
reviewer gate on the cumulative prior. Synthetic fixtures only. Structural checks, not semantic verification."""
from __future__ import annotations

import argparse
import json
import sys

sys.path.insert(0, ".")
from intelligence.evidence import batch as bt
from intelligence.evidence import edition as ed
from tools.intelligence import claude_batch as cb

ITEMS = [
    {"item_ref": "a1", "source": "Wire", "published": "2026-12-09", "rights": "synthetic", "domain": "",
     "title": "Peak met", "text": "The grid operator said the evening peak was met without load shedding. Batteries supplied part of the evening peak."},
    {"item_ref": "b1", "source": "Daily", "published": "2026-12-09", "rights": "synthetic", "domain": "",
     "title": "Batteries", "text": "The regulator confirmed that batteries supplied more of the evening peak than last year."},
    {"item_ref": "c1", "source": "Agency", "published": "2026-12-09", "rights": "synthetic", "domain": "operational",
     "title": "Warning", "text": "The agency said the warning for the northern district remains in force until Sunday."},
    {"item_ref": "h1", "source": "Blog", "published": "2026-12-09", "rights": "synthetic", "domain": "",
     "title": "Restore", "text": "Network operators said they would restore the service if the vendor patch holds."},
]
MAN = {"batch_id": "b2", "items": [{"item_ref": i["item_ref"], "source": i["source"], "published": i["published"]} for i in ITEMS],
       "prior_ids": ["J-A1", "J-A2", "W-A1", "W-A2", "T-A1", "T-A2"], "operational_refs": ["c1"]}
Q = {"a1": "The grid operator said the evening peak was met without load shedding", "b1": "The regulator confirmed that batteries supplied more of the evening peak than last year",
     "c1": "The agency said the warning for the northern district remains in force until Sunday", "h1": "Network operators said they would restore the service"}
SIX = ("Bottom line", "The picture", "Connections and systemic risk", "Judgements", "Forward look", "What we could not see")


def _items(refs=("a1", "b1", "c1", "h1")):
    return [{"item_ref": r, "relevance": 2, "theme": "t", "facts": [{"text": Q[r], "quote": Q[r]}], "context": ""} for r in refs]


def _reply(paras, **extra):
    secs = [{"heading": h, "paragraphs": [{"text": "Plain context.", "kind": "INTERPRETATION", "basis": ["a1"]}]} for h in SIX]
    secs[0]["paragraphs"] = paras
    base = {"batch_id": "b2", "schema": "batch-result-1", "edition": "evening", "briefing": {"headline": "H.", "standfirst": "S.", "sections": secs},
            "executive": {"headline": "H.", "basis": ["a1", "b1"], "what_matters": [], "what_changed": []}, "items": _items(), "connections": [], "risks": [], "judgements": [],
            "watch": [], "gaps": ["g"], "synthesis": {"summary": "", "basis": [], "threads": [], "judgement_changes": []}, "indicator_updates": [], "conflicts": [],
            "discovered": [], "abstained": []}
    base.update(extra)
    return base


def _run(res):
    recs = bt.records_from_items([{k: v for k, v in i.items() if k != "domain"} for i in ITEMS])
    return ed.validate_edition(res, MAN, recs), res


def _p(text, kind, basis):
    return {"text": text, "kind": kind, "basis": basis}


DISC = [{"id": "d1", "source": "Vendor", "link": "https://example.test/x", "published": None, "quote": "service restored after the patch", "statement": "Vendor says restored.", "gap": "g"},
        {"id": "d2", "source": "Gov", "link": "https://example.test/y", "published": "2026-12-09", "quote": "advisory in force", "statement": "Advisory.", "gap": "g"}]


def test_pointer_honesty_held_only_item_is_starred_and_counted_as_not_quoted():
    e, res = _run(_reply([_p("Operators will restore it.", "FACT", ["h1"]), _p("Peak met.", "FACT", ["a1"])]))
    rep = e.report
    assert "h1" in rep.verdicts and "h1" not in rep.quoted                         # gate held the only quotation: a verdict exists, accepted quote does not
    text = ed.render_edition(e, MAN, {}, res)
    assert "[1*]" in text and "a quotation was held by the gate" in text           # star kept, reason shown
    assert next(p for p in e.paras if p.text == "Operators will restore it.").flag == "cites held evidence; unverified fact"
    assert next(p for p in e.paras if p.text == "Operators will restore it.").kind == "INVESTIGATION"    # held evidence cannot support a FACT


def test_fact_with_accepted_and_held_evidence_is_flagged_but_counted_only_on_accepted():
    e, _ = _run(_reply([_p("Peak met and restore pledged.", "FACT", ["a1", "h1"])]))
    p = e.paras[0]
    assert p.kind == "FACT" and p.flag == "cites held evidence"


def test_calibration_judgement_needs_two_independent_sources_else_downgraded():
    e, _ = _run(_reply([_p("One-source view.", "JUDGEMENT", ["a1"]), _p("Two-source view.", "JUDGEMENT", ["a1", "b1"])]))
    one, two = e.paras[0], e.paras[1]
    assert one.kind == "HYPOTHESIS" and "downgraded from judgement" in one.flag and two.kind == "JUDGEMENT" and two.flag == ""


def test_named_strategic_inferences_need_three_sources_and_are_downgraded_below_that():
    claims = ["The grid now depends on batteries to meet the evening peak.", "Microsoft is the dominant systemic cyber exposure for Australia.",
              "Offensive AI is shortening exploitation timelines across the sector.", "Australian incident response capacity is exhausted."]
    e, _ = _run(_reply([_p(c, "JUDGEMENT", ["a1", "b1"]) for c in claims]))
    assert [p.kind for p in e.paras[: len(claims)]] == ["HYPOTHESIS"] * 4 and all("strategic claim" in p.flag for p in e.paras[: len(claims)])
    e3, _ = _run(_reply([_p(claims[0], "JUDGEMENT", ["a1", "b1", "c1"])]))
    assert e3.paras[0].kind == "JUDGEMENT"                                         # three independent accepted sources: allowed
    plain, _ = _run(_reply([_p("Batteries supplied part of the evening peak.", "FACT", ["a1"])]))
    assert plain.paras[0].kind == "FACT" and plain.paras[0].flag == ""             # ordinary facts are not touched


def test_headline_certainty_note_when_basis_is_thin():
    res = _reply([_p("Peak met.", "FACT", ["a1"])])
    res["executive"]["basis"] = ["a1"]
    res["briefing"]["headline"] = "Offensive AI is shortening exploitation timelines."
    e, _ = _run(res)
    assert any("headline rests on 1 independent accepted source" in n for n in e.notes) and any("strategic claim" in n for n in e.notes)


def test_r2_discovered_or_unaccepted_evidence_cannot_change_status():
    chg = [{"prior_id": "J-A1", "change": "strengthened", "reason": "r", "basis": ["d1"]},               # discovered only
           {"prior_id": "J-A2", "change": "weakened", "reason": "r", "basis": ["a1", "d1"]},              # one accepted source plus a lead
           {"prior_id": "T-A1", "change": "x", "reason": "r", "basis": ["a1", "b1", "d1"]}]
    ind = [{"prior_id": "W-A1", "status": "occurred", "note": "n", "basis": ["a1", "b1"]}, {"prior_id": "W-A2", "status": "occurred", "note": "n", "basis": ["d1"]}]
    res = _reply([_p("Peak met.", "FACT", ["a1"])], discovered=DISC, indicator_updates=ind,
                 synthesis={"summary": "", "basis": [], "threads": [{"id": "T-A2", "status": "changed", "statement": "s", "basis": ["a1", "b1", "d1"]}], "judgement_changes": chg})
    e, _ = _run(res)
    eff = {c.prior_id: (c.declared, c.effective) for c in e.changes}
    assert eff["J-A1"] == ("strengthened", "unresolved") and eff["J-A2"] == ("weakened", "unresolved")
    assert eff["W-A1"] == ("occurred", "occurred")                                  # two accepted sources: allowed
    assert eff["W-A2"] == ("occurred", "unresolved")                                # lead only
    assert eff["T-A2"] == ("changed", "changed")                                    # a lead beside two independent accepted sources does not block
    held_reason = {c.prior_id: c.reason for c in e.changes}
    assert "discovered sources only" in held_reason["W-A2"] or "unverified discovery" in held_reason["W-A2"]


def test_r1_declared_conflict_holds_prior_items_and_never_supersedes():
    conflict = {"id": "c1", "statement": "Sources disagree on whether the service is up.", "verify": "Check the operator status page.", "prior_ids": ["J-A2"],
                "sides": [{"claim": "Up.", "basis": ["a1"]}, {"claim": "Down.", "basis": ["b1"]}]}
    chg = [{"prior_id": "J-A2", "change": "strengthened", "reason": "r", "basis": ["a1", "b1"]}]
    res = _reply([_p("Peak met.", "FACT", ["a1"])], conflicts=[conflict], synthesis={"summary": "", "basis": [], "threads": [], "judgement_changes": chg})
    e, _ = _run(res)
    c = e.changes[0]
    assert c.effective == "unresolved" and "conflict" in c.reason and not [p for p in e.problems if "conflict" in p]
    text = ed.render_edition(e, MAN, {}, res)
    assert "Open conflicts (unresolved pending verification; no earlier assessment is superseded" in text and "Would verify: Check the operator status page." in text
    assert "1 open conflict(s)" in text and "Status changes held as unresolved" in text
    bad = _reply([_p("Peak met.", "FACT", ["a1"])], conflicts=[{"id": "c2", "statement": "s", "sides": [{"claim": "only one", "basis": ["a1"]}], "prior_ids": ["J-Z9"]}])
    problems = _run(bad)[0].problems
    assert any("at least two sides" in p for p in problems) and any("no verification step" in p for p in problems) and any("unknown prior id" in p for p in problems)


def test_r4_discoveries_stay_visible_as_research_leads_and_never_become_facts():
    res = _reply([_p("Vendor says restored.", "FACT", ["d1"])], discovered=DISC)
    e, _ = _run(res)
    assert e.paras[0].kind == "INVESTIGATION" and "unverified fact" in e.paras[0].flag
    text = ed.render_edition(e, MAN, {}, res)
    assert "Research leads found by Claude" in text and "not evidence" in text and "undated" in text
    assert [x["dated"] for x in e.leads] == [False, True]


def test_operational_items_must_be_represented_when_supplied():
    e, _ = _run(_reply([_p("Peak met.", "FACT", ["a1"])]))
    assert e.operational == (1, 0) and any("operational item(s) supplied but none represented" in p for p in e.problems)
    e2, res2 = _run(_reply([_p("The northern warning stays in force until Sunday.", "FACT", ["c1"])]))
    assert e2.operational == (1, 1) and not any("operational" in p for p in e2.problems)
    assert "Operational items represented 1 of 1" in ed.render_edition(e2, MAN, {}, res2)


def test_candidates_eligibility_and_integrity_record():
    judg = [{"assessment": "Evening peaks are met with batteries.", "basis": ["a1", "b1"], "confidence": "medium", "key_assumption": "k", "what_would_change": "w"},
            {"assessment": "Single source view.", "basis": ["a1"], "confidence": "low"},
            {"assessment": "This product has thin coverage of retail.", "basis": ["a1", "b1"], "confidence": "low"},
            {"assessment": "The grid now depends on batteries.", "basis": ["a1", "b1"], "confidence": "low"}]
    watch = [{"indicator": "Peak outcome", "by": "2026-12-12", "basis": ["a1"]}, {"indicator": "Vendor patch", "by": "2026-12-12", "basis": ["h1"]}]
    e, _ = _run(_reply([_p("Peak met.", "FACT", ["a1"])], judgements=judg, watch=watch))
    got = {c["field"]: (c["eligible"], c["reason"][:30]) for c in e.candidates}
    assert got["judgements[0].assessment"][0] and not got["judgements[1].assessment"][0] and "coverage" in got["judgements[2].assessment"][1]
    assert not got["judgements[3].assessment"][0] and got["watch[0]"][0] and not got["watch[1]"][0]          # held-only evidence does not make a watch item eligible
    rec = e.integrity("b2")
    assert rec["batch_id"] == "b2" and "not semantic verification" in rec["note"] and rec["operational"] == {"supplied": 1, "represented": 0}


def _review(path, **kw):
    r = {"batch_id": "b2", "reviewer": "Reader", "reviewed_at": "2026-12-10T19:00:00+11:00", "accept": [], "hold": [], "close": [], "drop": [], "leads": []}
    r.update(kw)
    path.write_text(json.dumps(r))
    return str(path)


def _roll_inputs(tmp_path):
    prev = tmp_path / "prev.md"
    prev.write_text("## PRIOR\n- [J-A1] JUDGEMENT (from b0): Kept view.\n- [J-A2] JUDGEMENT (from b0): Contested view.\n- [W-A1] FORWARD INDICATOR (from b0): Pending thing.\n"
                    "- [W-A2] FORWARD INDICATOR (from b0): Happened thing.\n- [T-A1] THREAD (from b0): Running.\n- [J-A3] JUDGEMENT (from b0): Old view.\n")
    judg = [{"assessment": "New supported view.", "basis": ["a1", "b1"], "confidence": "medium", "key_assumption": "k", "what_would_change": "w"},
            {"assessment": "Thin view.", "basis": ["a1"], "confidence": "low"}]
    chg = [{"prior_id": "J-A1", "change": "weakened", "reason": "r", "basis": ["a1", "b1"]}, {"prior_id": "J-A2", "change": "strengthened", "reason": "r", "basis": ["d1"]},
           {"prior_id": "J-A3", "change": "superseded", "reason": "r", "basis": ["a1", "b1"]}]
    ind = [{"prior_id": "W-A1", "status": "pending", "note": "n", "basis": []}, {"prior_id": "W-A2", "status": "occurred", "note": "n", "basis": ["a1", "b1"]}]
    res = _reply([_p("Peak met.", "FACT", ["a1"])], judgements=judg, discovered=DISC, indicator_updates=ind,
                 synthesis={"summary": "", "basis": [], "threads": [{"id": "T-A1", "status": "continuing", "statement": "s", "basis": ["a1"]}], "judgement_changes": chg})
    e, _ = _run(res)
    (tmp_path / "reply.json").write_text("```json\n" + json.dumps(res) + "\n```")
    rep = bt.validate_result(res, MAN, bt.records_from_items([{k: v for k, v in i.items() if k != "domain"} for i in ITEMS]))
    (tmp_path / "report.json").write_text(json.dumps({"batch_id": "b2", "stage_items": [{"field": s.field, "text": s.text} for s in rep.stage_items]}))
    (tmp_path / "integrity.json").write_text(json.dumps(e.integrity("b2")))
    return prev


def _roll(tmp_path, prev, review, tag="B", leads_out=None):
    ns = argparse.Namespace(previous=str(prev), result=str(tmp_path / "reply.json"), report=str(tmp_path / "report.json"), integrity=str(tmp_path / "integrity.json"), review=review,
                            out=str(tmp_path / "next.md"), tag=tag, leads_out=leads_out, ledger=str(tmp_path / "ledger.jsonl"))
    return cb.roll_prior(ns)


def test_r3_roll_prior_refuses_without_a_valid_recorded_review_and_writes_nothing(tmp_path, capsys):
    prev = _roll_inputs(tmp_path)
    out = tmp_path / "next.md"
    out.write_text("EXISTING PRIOR")
    assert _roll(tmp_path, prev, str(tmp_path / "missing.json")) == 2                                            # no review file
    assert _roll(tmp_path, prev, _review(tmp_path / "r1.json", reviewer="")) == 2                                 # no named reviewer
    assert _roll(tmp_path, prev, _review(tmp_path / "r2.json", batch_id="other")) == 2                            # wrong batch
    assert _roll(tmp_path, prev, _review(tmp_path / "r3.json", accept=["judgements[1].assessment"])) == 2        # ineligible candidate
    assert _roll(tmp_path, prev, _review(tmp_path / "r4.json", accept=["judgements[9].assessment"])) == 2        # not a candidate
    assert _roll(tmp_path, prev, _review(tmp_path / "r5.json", leads=["d9"])) == 2                                # unknown lead
    assert out.read_text() == "EXISTING PRIOR" and not (tmp_path / "ledger.jsonl").exists()                         # failures leave prior and ledger unchanged
    capsys.readouterr()


def test_r3_reviewed_roll_holds_contested_keeps_closure_until_confirmed_and_admits_only_accepted(tmp_path):
    prev = _roll_inputs(tmp_path)
    leads_out = tmp_path / "leads.md"
    rc = _roll(tmp_path, prev, _review(tmp_path / "r.json", accept=["judgements[0].assessment"], close=["W-A2"], leads=["d1"]), leads_out=str(leads_out))
    assert rc == 0
    text = (tmp_path / "next.md").read_text()
    assert "[J-A2]" in text and "unresolved pending verification" in text.split("[J-A2]")[1].splitlines()[0]        # discovered-only strengthening was held (R2/R1)
    assert "(latest test: weakened)" in text.split("[J-A1]")[1].splitlines()[0]
    assert "[W-A2]" not in text                                                                                      # reviewer confirmed the closure
    assert "closure proposed by the generator: superseded" in text.split("[J-A3]")[1].splitlines()[0]               # not confirmed: stays, marked
    assert "[J-B1]" in text and "New supported view." in text and "Thin view." not in text                           # only the accepted, eligible candidate enters
    assert "[W-B1]" not in text and "[T-B" not in text                                                               # nothing unreviewed enters
    leads = leads_out.read_text()
    assert "LEAD d1" in leads and "UNVERIFIED research lead" in leads and "LEAD" not in text                          # leads kept apart from the prior (R4)
    ledger = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert ledger[0]["reviewer"] == "Reader" and ledger[0]["accepted"] == ["judgements[0].assessment"] and ledger[0]["held"] == 1 and len(ledger[0]["out_sha256"]) == 64


def test_context_includes_operating_picture_and_reviewed_leads_and_cuts_annex(tmp_path):
    edf = tmp_path / "ed.md"
    edf.write_text("# Edition\nBody narrative.\n---\n## Evidence and validation\nverbatim quotes here\n")
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"requirements": [{"id": "A1", "priority": "A", "question": "Q?"}]}))
    vm, leads, out = tmp_path / "vm.md", tmp_path / "leads.md", tmp_path / "ctx.md"
    vm.write_text("Emergency Alerts: 3 events in 24 h (counts only).")
    leads.write_text("## RESEARCH LEADS (unverified)\n- [LEAD d1] Vendor, undated: s")
    cb.build_context(argparse.Namespace(priorities=str(cfg), assessed=[f"Morning edition={edf}"], vm_facts=str(vm), leads=str(leads), out=str(out)))
    ctx = out.read_text()
    assert "- A1 (priority A): Q?" in ctx and "basis id `vm`" in ctx and "3 events in 24 h" in ctx and "Body narrative." in ctx and "verbatim quotes here" not in ctx
    assert "RESEARCH LEADS (unverified)" in ctx


def test_edition_command_writes_integrity_record_and_review_template(tmp_path, capsys):
    res = _reply([_p("Peak met.", "FACT", ["a1"])], judgements=[{"assessment": "View.", "basis": ["a1", "b1"], "confidence": "low"}])
    mp, ip, rp = tmp_path / "m.json", tmp_path / "i.jsonl", tmp_path / "reply.json"
    mp.write_text(json.dumps(MAN))
    ip.write_text("\n".join(json.dumps(i) for i in ITEMS))
    rp.write_text("```json\n" + json.dumps(res) + "\n```")
    ns = argparse.Namespace(manifest=str(mp), items=str(ip), result=str(rp), acks=str(tmp_path / "acks.jsonl"), metrics=str(tmp_path / "m.jsonl"), treat_public_as_permitted=False,
                            minutes=None, usage_note="", no_links=True)
    assert cb.edition(ns) == 0
    out = capsys.readouterr().out.strip().splitlines()[-1]
    counts = json.loads(out)
    assert {"downgraded", "held_changes", "conflicts", "operational", "leads"} <= set(counts)
    integ = json.loads((tmp_path / "reply.integrity.json").read_text())
    assert integ["batch_id"] == "b2" and (tmp_path / "reply.edition.md").exists()
    tpl = json.loads((tmp_path / "reply.review-template.json").read_text())
    assert tpl["batch_id"] == "b2" and tpl["accept"] == [] and tpl["reviewer"] == ""
    assert "items_with_accepted_quote" in json.loads((tmp_path / "reply.report.json").read_text())
