"""P2.2 evidence verifier: provenance (L1), structural consistency (L2), statement kinds and the evidence gate. Synthetic records only."""
from __future__ import annotations

import pytest

from intelligence.evidence import adapt
from intelligence.evidence.model import Claim, Kind, Record, Status
from intelligence.evidence.verify import AbstainingVerifier, verify

R1 = Record("r1", "Hackers claim 10.3 million customer records stolen from Harbourline Insurance. A criminal group posted a sample and claimed 10.3 million "
                  "customer records were taken from the Australian insurer. The authenticity of the sample has not been verified.", rights="synthetic", title="Coastline News 2026-12-08")
R2 = Record("r2", "Harbourline Insurance update on cyber incident. Harbourline Insurance said about 14 million records may have been accessed, that records "
                  "are not the same as unique customers, and that it is notifying the OAIC and affected people.", rights="synthetic", title="Harbourline Insurance 2026-12-08")
RECS = [R1, R2]


def fact(text, *refs, quote=""):
    return Claim(Kind.FACT, text, refs, "facts[0]", quote)


def status(text, *refs, **kw):
    return verify(fact(text, *refs, **kw), RECS).status


def test_faithful_paraphrase_is_a_fact_and_carries_its_span():
    v = verify(fact("A criminal group claimed 10.3 million customer records were taken from the insurer.", "r1"), RECS)
    assert v.status is Status.FACT and v.spans and v.spans[0].record == "r1" and v.needs_l3


def test_no_cited_record_or_unknown_ref_is_rejected():
    assert status("Harbourline said about 14 million records may have been accessed.") is Status.REJECTED
    assert status("Harbourline said about 14 million records may have been accessed.", "r9") is Status.REJECTED


def test_restricted_record_is_never_verified_against():
    restricted = [Record("r1", R1.text, rights="restricted")]
    assert verify(fact("A criminal group claimed 10.3 million customer records were taken.", "r1"), restricted).status is Status.REJECTED


def test_generator_quote_must_occur_verbatim():
    ok = verify(fact("A criminal group posted a sample.", "r1", quote="A criminal group posted a sample"), RECS)
    assert ok.status is Status.FACT and ok.spans[0].how == "quoted"
    assert status("A criminal group posted a sample.", "r1", quote="A criminal group posted two samples") is Status.REJECTED


@pytest.mark.parametrize("text", [
    "A criminal group claimed 11.3 million customer records were taken from the insurer.",     # number
    "A criminal group claimed 10.3 million customer records were not taken from the insurer.",  # polarity
    "A criminal group claimed 10.3 million customer records were taken from the reinsurer Zephyr.",   # name in no record
    "10.3 million customer records were stolen from the Australian insurer.",                 # attribution dropped
    "A fire destroyed two cranes at the berth of the insurer.",                               # fabricated, shares words
    "A criminal group claimed 10.3 million customer records were taken, and the chief executive resigned.",   # fabricated tail
])
def test_unsupported_variants_are_never_a_fact(text):
    assert status(text, "r1") is not Status.FACT


def test_span_is_not_semantic_support_so_every_fact_still_needs_l3():
    v = verify(fact("A criminal group claimed 10.3 million customer records were taken from the insurer.", "r1"), RECS, AbstainingVerifier())
    assert v.status is Status.UNVERIFIED            # an abstaining L3 can never promote a claim to an unchecked fact


def test_interpretation_hypothesis_and_judgement_are_never_facts():
    for kind in (Kind.INTERPRETATION, Kind.HYPOTHESIS, Kind.JUDGEMENT):
        assert verify(Claim(kind, "A criminal group claimed 10.3 million customer records were taken.", ("r1",)), RECS).status is Status.UNVERIFIED


def test_gate_returns_only_verified_facts_and_never_generated_statements():
    reply = {"development": "Harbourline Insurance data breach", "facts": [
        {"text": "A criminal group claimed 10.3 million customer records were taken from the insurer.", "refs": ["r1"]},
        {"text": "A fire destroyed two cranes at the berth.", "refs": ["r1"]}],
        "what_is_new": {"statement": "A fire destroyed two cranes at berth 3."}, "exposure": {"statement": "A ransomware attack disabled the crane control system at the port."},
        "significance_reason": "Evidence confirms a major incident at the port.", "open_questions": ["Did a fire destroy two cranes at the berth?"]}
    out = adapt.verify_understand(reply, RECS).evidence_for_next_stage()
    texts = " ".join(e["evidence"][0] for e in out)
    assert "criminal group" in texts
    for forbidden in ("fire", "ransomware", "Evidence confirms", "cranes"):
        assert forbidden not in texts
    assert all(e["field"].startswith(("facts", "development", "consequence")) for e in out)


def test_ref_tokens_from_generators_are_cleaned():
    assert adapt.clean_refs(["28f5e6246565|r1", "Metro Daily, r2"]) == ("r1", "r2")


def test_hedged_source_cannot_be_restated_flatly_but_can_be_restated_hedged():
    assert status("Harbourline Insurance said records were accessed.", "r2") is not Status.FACT
    assert status("Harbourline Insurance said about 14 million records may have been accessed.", "r2") is Status.FACT


# ── mandatory controls after the independent assessment of 6e8b478ef (defect classes B1 to B6) ───────────────────────────────────────
R3 = Record("r3", "The council approved the plan on Monday. The board disapproved of the earlier draft. If the vendor delays delivery the council may cancel the "
                  "contract. Acme sued Borex over unpaid fees. The pilot covered 30 sites and 120 users. Some residents objected, the council said. "
                  "The plant produced twenty-five tonnes a month. Profits rose in the quarter.", rights="synthetic")
R3S = [R3]


def st3(text, quote=""):
    return verify(Claim(Kind.FACT, text, ("r3",), "facts[0]", quote), R3S).status


def test_rights_have_no_default_and_unknown_rights_fail_closed():
    with pytest.raises(TypeError):
        Record("r9", "text")                                   # type: ignore[call-arg]
    for bad in ("", "unknown", "permitted", "restricted", None):
        rec = [Record("r1", R1.text, rights=bad)]               # type: ignore[arg-type]
        assert verify(fact("A criminal group posted a sample.", "r1"), rec).status is Status.REJECTED
    with pytest.raises(TypeError):
        adapt.records_from_reports([{"ref": "r1", "title": "t", "summary": "s"}])        # type: ignore[call-arg]


def test_gate_returns_source_text_as_evidence_and_claim_text_only_as_gloss():
    reply = {"facts": [{"text": "A criminal group claimed 10.3 million customer records were taken from the insurer.", "refs": ["r1"]}]}
    (item,) = adapt.verify_understand(reply, RECS).evidence_for_next_stage()
    assert "text" not in item and item["generated_gloss"].startswith("A criminal group claimed")
    assert all(any(e in r.text for r in RECS) for e in item["evidence"])        # evidence is verbatim source text
    assert item["spans"] and item["spans"][0]["record"] == "r1"


def test_unresolved_claims_are_kept_and_never_promoted_or_dropped():
    reply = {"facts": [{"text": "A criminal group claimed 10.3 million customer records were taken from the insurer.", "refs": ["r1"]},
                       {"text": "A criminal group posted a sample online.", "refs": ["r1"]}]}
    vf = adapt.verify_understand(reply, RECS)
    assert len(vf.verdicts) == 2 and len(vf.unresolved()) == 1
    assert vf.unresolved()[0].claim.text.startswith("A criminal group posted a sample online")
    assert all(e["generated_gloss"] != vf.unresolved()[0].claim.text for e in vf.evidence_for_next_stage())


@pytest.mark.parametrize("text", [
    "The council disapproved the plan on Monday.",                  # B1 antonym swap
    "The council approved the plan on Tuesday.",                    # B1 period/day swap
    "Profits fell in the quarter.",                                  # B1 verb swap
    "The plant produced twenty-five tonnes a year.",                # B1 period swap
])
def test_single_word_substitutions_are_not_facts(text):
    assert st3(text) is not Status.FACT


def test_faithful_extractive_claims_are_facts_including_hyphenated_numbers():
    assert st3("The council approved the plan on Monday.") is Status.FACT
    assert st3("The plant produced twenty-five tonnes a month.") is Status.FACT
    assert tx_numbers("twenty-five") == {25.0}


def tx_numbers(t):
    from intelligence.evidence import text as tx
    return tx.numbers(t)


@pytest.mark.parametrize("text", [
    "Borex sued Acme over unpaid fees.",                             # B2 role swap
    "The pilot covered 120 sites and 30 users.",                     # B2 quantity swap
])
def test_binding_and_order_are_not_lost(text):
    assert st3(text) is not Status.FACT


def test_quote_matches_on_word_boundaries_and_is_judged_inside_its_sentence():
    assert st3("The council approved the plan.", quote="approved the plan") is Status.FACT
    assert st3("The board approved of the earlier draft.", quote="approved of the earlier draft") is Status.REJECTED     # inside "disapproved"
    assert st3("The council may cancel the contract.", quote="the council may cancel the contract") is not Status.FACT  # drops the condition
    assert st3("Residents objected.", quote="Some residents objected") is not Status.FACT                                # drops 'the council said'


@pytest.mark.parametrize("text", [
    "The council may cancel the contract.",                          # B4 conditional dropped
    "Residents objected.",                                           # B4 quantifier dropped
    "The council may cancel the contract, the council said.",         # attribution added that the sentence does not carry
])
def test_conditions_quantifiers_and_attribution_are_not_dropped(text):
    assert st3(text) is not Status.FACT


def test_support_stitched_from_different_sentences_is_not_a_fact():
    assert st3("The council disapproved the plan on Monday.") is not Status.FACT       # 'disapproved' and 'plan' come from different sentences


# ── Reason and Synthesise adapters ───────────────────────────────────────────────────────────────────────────────────────────────────
def _index():
    from intelligence.evidence.stages import EvidenceIndex
    f1 = adapt.verify_understand({"facts": [{"text": "A criminal group claimed 10.3 million customer records were taken from the insurer.", "refs": ["r1"]}]}, RECS)
    f2 = adapt.verify_understand({"facts": [{"text": "A criminal group posted a sample online.", "refs": ["r1"]}]}, RECS)     # unverified
    return EvidenceIndex.build({"F1": f1, "F2": f2})


def test_reason_items_are_never_facts_and_ground_only_on_verified_evidence():
    from intelligence.evidence.stages import adapt_reason, evidence_for_publication
    reply = {"judgements": [{"assessment": "Consumers may face fraud.", "basis": ["F1"], "reasoning": "F1 reports a large figure.", "challenge": "Is the sample real?",
                             "uncertainty": "Figures conflict."}, {"assessment": "Another view.", "basis": ["F2"]}]}
    items = adapt_reason(reply, _index())
    assert items and all(i.kind is not Kind.FACT for i in items)
    by = {i.field: i for i in items}
    assert by["judgements[0].assessment"].kind is Kind.JUDGEMENT and by["judgements[0].assessment"].cites_verified_evidence
    assert not by["judgements[1].assessment"].cites_verified_evidence and by["judgements[1].assessment"].uncited == ("F2",)
    shown = evidence_for_publication(items)
    assert shown and all("generated_gloss" in e and e["evidence"] for e in shown)
    assert all("Consumers may face fraud" not in " ".join(e["evidence"]) for e in shown)


def test_synthesise_items_are_labelled_generated_and_basis_must_resolve():
    from intelligence.evidence.stages import adapt_synthesise
    reply = {"bottom_line": [{"text": "A fire destroyed two cranes.", "basis": ["F1"]}, {"text": "Unsupported claim.", "basis": ["F9"]}],
             "developments": [{"finding": "F1", "why_it_matters": "Matters.", "basis": []}], "connections": [{"findings": ["F1", "F2"], "link": "shared_actor", "statement": "Linked."}],
             "watch": [{"indicator": "Notice", "why": "Because", "by": "2026-12-20", "basis": ["F1"]}], "gaps": ["Authenticity unknown"]}
    items = adapt_synthesise(reply, _index())
    assert all(i.kind is not Kind.FACT for i in items)
    by = {i.field: i for i in items}
    assert by["bottom_line[0]"].cites_verified_evidence and not by["bottom_line[1]"].cites_verified_evidence and by["bottom_line[1]"].uncited == ("F9",)
    assert not by["connections[0]"].cites_verified_evidence            # F2 has no verified evidence
    assert by["gaps[0]"].kind is Kind.HYPOTHESIS and not by["gaps[0]"].cites_verified_evidence
    for i in items:                                     # the fabricated bottom line carries no evidence of its own
        assert "cranes" not in " ".join(e["evidence"][0] for e in i.evidence)


def test_malformed_stage_replies_do_not_raise_and_unknown_fields_stay_unresolved():
    from intelligence.evidence.stages import adapt_reason, adapt_synthesise
    idx = _index()
    assert adapt_reason("not a dict", idx)[0].field == "unrecognised:reply"                        # type: ignore[arg-type]
    items = adapt_reason({"judgements": [{"assessment": "x", "basis": 7}], "surprise": {"a": 1}}, idx)
    by = {i.field: i for i in items}
    assert not by["judgements[0].assessment"].cites_verified_evidence and by["unrecognised:surprise"].kind is not Kind.FACT
    s = adapt_synthesise({"developments": [{"finding": "F1", "why_it_matters": "m", "basis": "F2"}]}, idx)
    assert s[0].basis == ("F1", "F2")                                                              # a string basis is one id, not characters


# ── Claude batch exchange: intake validation and candidate rendering (synthetic items and a hand-written reply) ─────────────────────────────
def _batch():
    from intelligence.evidence import batch as bt
    items = [{"item_ref": "i1", "source": "Wire", "published": "2026-12-08", "title": "Port stoppage enters third day",
              "text": "Industrial action at the port has halted container handling for three days. The operator said about 14 vessels are waiting.",
              "rights": "synthetic"},
             {"item_ref": "i2", "source": "Daily", "published": "2026-12-08", "title": "Retailers warn of shortages",
              "text": "Two retailers said stock could run short within two weeks if the stoppage continues.", "rights": "open_licence"},
             {"item_ref": "i3", "source": "Blog", "published": "2026-12-08", "title": "Unlicensed item", "text": "Some text here.", "rights": "restricted"}]
    manifest = {"batch_id": "b1", "items": [{"item_ref": i["item_ref"], "source": i["source"], "published": i["published"]} for i in items]}
    return bt, items, manifest, bt.records_from_items(items)


GOODRES = {"batch_id": "b1", "schema": "batch-result-1",
           "items": [{"item_ref": "i1", "relevance": 3, "facts": [{"text": "Industrial action at the port has halted container handling for three days.",
                                                                  "quote": "halted container handling for three days"},
                                                                 {"text": "The port reopened on Friday.", "quote": "reopened on Friday"}],
                      "context": "Freight disruption likely to reach retail."},
                     {"item_ref": "i2", "relevance": 2, "facts": [{"text": "Two retailers said stock could run short within two weeks if the stoppage continues.", "quote": "stock could run short within two weeks if the stoppage continues"}]},
                     {"item_ref": "i3", "relevance": 2, "facts": [{"text": "Some text here.", "quote": "Some text here"}]}],
           "connections": [{"items": ["i1", "i2"], "link": "reported_cause", "statement": "The stoppage is the stated cause of the retail warning."}],
           "risks": [{"statement": "Shortages in two weeks.", "basis": ["i2"], "horizon": "weeks"}],
           "judgements": [{"id": None, "assessment": "Retail supply is at risk.", "basis": ["i1", "i2"], "confidence": "medium", "key_assumption": "No deal.", "what_would_change": "A deal."},
                          {"assessment": "Unsupported view.", "basis": ["i3"], "confidence": "low"}],
           "watch": [{"indicator": "Talks decision", "by": "2026-12-12", "basis": ["i1"]}, {"indicator": "No date", "by": "soon", "basis": ["i1"]}],
           "gaps": ["Operator's position unknown."], "synthesis": {"summary": "One thread.", "basis": ["i1"], "threads": [], "judgement_changes": []},
           "abstained": [], "surprise": 1}


def test_batch_intake_gates_facts_and_types_everything_else():
    bt, _, manifest, recs = _batch()
    rep = bt.validate_result(GOODRES, manifest, recs)
    assert not rep.blocking
    assert rep.counts["fact_fact"] == 2 and rep.counts["fact_rejected"] + rep.counts["fact_unverified"] == 2          # fabricated "reopened" quote and the restricted item
    assert len(rep.held) == 2 and all(h[3] for h in rep.held)                                                       # held items keep their reasons
    assert rep.claude_text["i1"][0][1].startswith("Industrial action") and rep.claude_text["i1"][0][2] == "fact"
    assert rep.counts["facts_among_stage_items"] == 0 and any("unrecognised field" in u for u in rep.unresolved) and any(u.startswith("watch[1]") for u in rep.unresolved)
    by = {s.field: s for s in rep.stage_items}
    assert by["judgements[0].assessment"].cites_verified_evidence and not by["judgements[1].assessment"].cites_verified_evidence
    assert by["judgements[0].assessment"].kind is Kind.JUDGEMENT and by["risks[0]"].kind is Kind.HYPOTHESIS


def test_batch_intake_fails_closed_on_bad_replies():
    bt, _, manifest, recs = _batch()
    for bad in (None, "text", [], {"batch_id": "other", "schema": "batch-result-1"}, {"batch_id": "b1", "schema": "wrong"}):
        assert bt.validate_result(bad, manifest, recs).blocking
    rep = bt.validate_result({**GOODRES, "items": [{"item_ref": "zz", "relevance": 9}, {"item_ref": "i1", "relevance": True}], "judgements": [{"assessment": "x", "basis": ["zz"], "confidence": "sure"}]},
                             manifest, recs)
    assert not rep.blocking and len(rep.errors) >= 4 and rep.counts["facts_among_stage_items"] == 0


def test_candidate_edition_shows_verified_evidence_only_and_labels_generated_text():
    bt, items, manifest, recs = _batch()
    rep = bt.validate_result(GOODRES, manifest, recs)
    text = bt.render_candidate(rep, manifest, {i["item_ref"]: i for i in items}, GOODRES)
    assert "NOT the published edition" in text and 'VERIFIED SOURCE QUOTE (accepted by the evidence gate): "halted container handling for three days"' in text
    assert "GENERATED RESTATEMENT (Claude's wording, not verified): Industrial action" in text and "Held and rejected evidence" in text
    assert "JUDGEMENT: Retail supply is at risk." in text
    assert "Assessments without verified evidence (not promoted)" in text and "Unsupported view." in text.split("not promoted)")[1]
    assert text.index("What matters most") < text.index("Unsupported view.")


def test_discovered_evidence_is_kept_separate_labelled_and_never_verified():
    bt, items, manifest, recs = _batch()
    res = {**GOODRES, "discovered": [{"id": "d1", "source": "Regulator", "link": "https://example.org/notice", "published": "2026-12-09", "quote": "outage reporting within two hours",
                                      "statement": "A regulator published outage rules.", "gap": "telecom oversight"},
                                     {"id": "d1", "source": "Dup", "link": "https://example.org/x", "quote": "q", "statement": "s"},
                                     {"id": "x9", "source": "Bad", "link": "ftp://nope", "quote": "q", "statement": "s"}],
           "judgements": [{"assessment": "Retail supply is at risk.", "basis": ["i1", "d1"], "confidence": "medium"}, {"assessment": "Only discovered.", "basis": ["d1"], "confidence": "low"}]}
    rep = bt.validate_result(res, manifest, recs)
    assert list(rep.discovered) == ["d1"] and sum(u.startswith("discovered[") for u in rep.unresolved) == 2 and not any("not in the batch" in e for e in rep.errors)
    text = bt.render_candidate(rep, manifest, {i["item_ref"]: i for i in items}, res)
    main = text.split("## What matters most")[1].split("## Developments")[0]
    assert "Retail supply is at risk." in main and "CLAUDE-DISCOVERED" in main and "Only discovered." not in main
    assert "Claude-discovered evidence (outside the supplied batch" in text and "NOT verified by TJRHQ" in text


def test_product_coverage_remarks_move_to_gaps_not_judgements():
    bt, items, manifest, recs = _batch()
    res = {**GOODRES, "judgements": [{"assessment": "Retail supply is at risk.", "basis": ["i1", "i2"], "confidence": "medium"},
                                     {"assessment": "This product cannot be trusted for coverage on water.", "basis": ["i1"], "confidence": "high"}]}
    text = bt.render_candidate(bt.validate_result(res, manifest, recs), manifest, {i["item_ref"]: i for i in items}, res)
    main = text.split("## What matters most")[1].split("## Developments")[0]
    assert "cannot be trusted" not in main and "PRODUCT COVERAGE (moved from judgements): This product cannot be trusted" in text


def test_brief_groups_by_theme_moves_evidence_to_supporting_material_and_tracks_priors():
    bt, items, manifest, recs = _batch()
    manifest["prior_ids"] = ["J-A1", "W-A1"]
    res = {**GOODRES, "executive": {"headline": "Freight disruption is the lead risk.", "basis": ["i1"], "what_matters": [{"statement": "Port stoppage may reach retail.", "basis": ["i1", "i2"]}],
                                    "what_changed": [{"statement": "Stoppage now in day three.", "basis": ["i1"], "prior_id": "J-A1"}]},
           "items": [{**GOODRES["items"][0], "theme": "Port stoppage"}, {**GOODRES["items"][1], "theme": "Port stoppage"}],
           "judgements": [{"assessment": "Retail supply is at risk.", "basis": ["i1", "i2"], "confidence": "medium", "key_assumption": "No deal.", "what_would_change": "A deal."}],
           "synthesis": {"summary": "s", "basis": ["i1"], "threads": [], "judgement_changes": [{"prior_id": "J-A1", "change": "strengthened", "reason": "More evidence.", "basis": ["i1"]},
                                                                                          {"prior_id": "J-Z9", "change": "new", "reason": "x", "basis": ["i1"]}]},
           "indicator_updates": [{"prior_id": "W-A1", "status": "pending", "note": "No decision yet.", "basis": ["i1"]}]}
    rep = bt.validate_result(res, manifest, recs)
    assert any("J-Z9" in e for e in rep.errors) and not rep.blocking and rep.themes == {"i1": "Port stoppage", "i2": "Port stoppage"}
    text = bt.render_brief(rep, manifest, {i["item_ref"]: i for i in items}, res)
    body, support = text.split("# Supporting material")
    assert body.index("1. Executive assessment") < body.index("2. Significant developments by theme") < body.index("6. Collection gaps")
    assert "### Port stoppage" in body and "(re J-A1)" in body and "**strengthened**" in body and "**pending**" in body
    assert "halted container handling for three days" not in body and "halted container handling for three days" in support          # evidence lives in the supporting material
    assert "Claude's restatements" in support and "Validation record" in support


def test_brief_shows_unknown_prior_id_in_validation_record():
    bt, items, manifest, recs = _batch()
    manifest["prior_ids"] = ["J-A1"]
    res = {**GOODRES, "synthesis": {"summary": "s", "basis": ["i1"], "threads": [], "judgement_changes": [{"prior_id": "J-ZZ", "change": "new", "reason": "x", "basis": ["i1"]}]}}
    rep = bt.validate_result(res, manifest, recs)
    assert "UNKNOWN PRIOR ID" in bt.render_brief(rep, manifest, {i["item_ref"]: i for i in items}, res)


def _edition_reply():
    return {**GOODRES, "edition": "evening", "discovered": [],
            "briefing": {"headline": "Port stoppage is the lead supply risk.", "standfirst": "Day three of the stoppage.",
                         "sections": [{"heading": h, "paragraphs": [{"text": "The port has halted container handling for three days.", "kind": "FACT", "basis": ["i1"]}]} for h in
                                      ("Bottom line", "The picture", "Connections and systemic risk", "Judgements", "Forward look")]
                         + [{"heading": "What we could not see", "paragraphs": [{"text": "Operator view unknown; see E012 for detail.", "kind": "INTERPRETATION", "basis": ["i1", "zz9"]},
                                                                              {"text": "Shortages are possible.", "kind": "bogus", "basis": []},
                                                                              {"text": "The port reopened.", "kind": "FACT", "basis": ["i3"]}]}]}}


def test_edition_validates_prose_flags_unverified_and_renders_one_document():
    from intelligence.evidence import edition as ed
    _bt, items, manifest, recs = _batch()
    res = _edition_reply()
    e = ed.validate_edition(res, manifest, recs)
    flags = {p.text: p.flag for p in e.paras}
    assert flags["The port has halted container handling for three days."] == ""                      # FACT paragraph backed by an accepted quotation
    assert flags["The port reopened."] == "unverified fact"                                            # i3 has no accepted quote (rights): visibly flagged, not promoted
    assert flags["Operator view unknown; see E012 for detail."] == "unknown basis" and flags["Shortages are possible."] == "no basis"
    assert e.id_leaks == 1 and any("bogus" in p for p in e.problems) and not any("sections missing" in p for p in e.problems)
    text = ed.render_edition(e, manifest, {i["item_ref"]: i for i in items}, res)
    assert "## Port stoppage is the lead supply risk." in text and "### What we could not see" in text
    assert "(unverified fact)" in text and "NOT the published" not in text and "Candidate for human review" in text
    assert text.index("## Evidence and validation") > text.index("### Forward look")


def test_edition_without_briefing_or_with_bad_batch_id_fails_visibly():
    from intelligence.evidence import edition as ed
    _bt, _items, manifest, recs = _batch()
    assert any("no briefing" in p for p in ed.validate_edition({**GOODRES}, manifest, recs).problems)
    assert ed.validate_edition({**GOODRES, "batch_id": "other"}, manifest, recs).report.blocking


def test_roll_prior_keeps_open_drops_closed_adds_new_and_context_cuts_annex(tmp_path):
    import argparse
    import json
    import sys
    sys.path.insert(0, ".")
    from tools.intelligence import claude_batch as cb
    prev = tmp_path / "prev.md"
    prev.write_text("## PRIOR\n- [J-A1] JUDGEMENT (from b0): Kept view.\n- [J-A2] JUDGEMENT (from b0): Replaced view.\n- [W-A1] FORWARD INDICATOR (from b0): Pending thing by 2026-12-14.\n"
                    "- [W-A2] FORWARD INDICATOR (from b0): Happened thing.\n- [T-A1] THREAD (from b0): Running.\n- [T-A2] THREAD (from b0): Over.\n- [J-A3] JUDGEMENT (from b0): Untested view.\n")
    reply = {"synthesis": {"judgement_changes": [{"prior_id": "J-A1", "change": "weakened"}, {"prior_id": "J-A2", "change": "superseded"}],
                           "threads": [{"id": "T-A1", "status": "continuing"}, {"id": "T-A2", "status": "resolved"}]},
             "indicator_updates": [{"prior_id": "W-A1", "status": "pending"}, {"prior_id": "W-A2", "status": "occurred"}]}
    res = tmp_path / "reply.txt"
    res.write_text("```json\n" + json.dumps(reply) + "\n```")
    rep = tmp_path / "rep.json"
    rep.write_text(json.dumps({"batch_id": "b1", "stage_items": [
        {"field": "judgements[0].assessment", "text": "New view.", "cites_verified_evidence": True},
        {"field": "judgements[1].assessment", "text": "Unbacked view.", "cites_verified_evidence": False},
        {"field": "judgements[2].assessment", "text": "This product lacks coverage.", "cites_verified_evidence": True},
        {"field": "watch[0]", "text": "New indicator by 2026-12-20", "cites_verified_evidence": True},
        {"field": "synthesis.threads[0]", "text": "New thread", "cites_verified_evidence": True}]}))
    out = tmp_path / "next.md"
    ns = argparse.Namespace(previous=str(prev), result=str(res), report=str(rep), out=str(out), tag="B", drop=["J-A3"])
    assert cb.roll_prior(ns) == 0
    text = out.read_text()
    assert "[J-A1]" in text and "(latest test: weakened)" in text and "[W-A1]" in text and "[T-A1]" in text
    assert all(x not in text for x in ("[J-A2]", "[W-A2]", "[T-A2]", "[J-A3]", "Unbacked", "This product"))        # closed, dropped, unbacked, coverage remark
    assert "[J-B1]" in text and "[W-B1]" in text and "[T-B1]" in text
    ed = tmp_path / "ed.md"
    ed.write_text("# Edition\nBody narrative.\n---\n## Evidence and validation\nverbatim quotes here\n")
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"requirements": [{"id": "A1", "priority": "A", "question": "Q?"}]}))
    ctxf = tmp_path / "ctx.md"
    cb.build_context(argparse.Namespace(priorities=str(cfg), assessed=[f"Morning edition={ed}"], out=str(ctxf)))
    ctx = ctxf.read_text()
    assert "- A1 (priority A): Q?" in ctx and "### Morning edition" in ctx and "Body narrative." in ctx and "verbatim quotes here" not in ctx
