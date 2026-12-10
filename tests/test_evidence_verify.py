"""P2.2 evidence verifier: provenance (L1), structural consistency (L2), statement kinds and the evidence gate. Synthetic records only."""
from __future__ import annotations

import pytest

from intelligence.evidence import adapt
from intelligence.evidence.model import Claim, Kind, Record, Status
from intelligence.evidence.verify import AbstainingVerifier, verify

R1 = Record("r1", "Hackers claim 10.3 million customer records stolen from Harbourline Insurance. A criminal group posted a sample and claimed 10.3 million "
                  "customer records were taken from the Australian insurer. The authenticity of the sample has not been verified.", title="Coastline News 2026-12-08")
R2 = Record("r2", "Harbourline Insurance update on cyber incident. Harbourline Insurance said about 14 million records may have been accessed, that records "
                  "are not the same as unique customers, and that it is notifying the OAIC and affected people.", title="Harbourline Insurance 2026-12-08")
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
    texts = " ".join(e["text"] for e in out)
    assert "criminal group" in texts
    for forbidden in ("fire", "ransomware", "Evidence confirms", "cranes"):
        assert forbidden not in texts
    assert all(e["field"].startswith(("facts", "development", "consequence")) for e in out)


def test_ref_tokens_from_generators_are_cleaned():
    assert adapt.clean_refs(["28f5e6246565|r1", "Metro Daily, r2"]) == ("r1", "r2")


def test_hedged_source_cannot_be_restated_flatly_but_can_be_restated_hedged():
    assert status("Harbourline Insurance said records were accessed.", "r2") is not Status.FACT
    assert status("Harbourline Insurance said about 14 million records may have been accessed.", "r2") is Status.FACT
