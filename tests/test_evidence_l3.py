"""L3 harness tests with mock verifiers only: no model, no network."""
from __future__ import annotations

import pytest

from intelligence.evidence import adapt
from intelligence.evidence.l3 import assess, build_prompt, decide, family, parse_reply
from intelligence.evidence.model import Claim, Kind, Record, Status

R = Record("r1", "The council approved the plan on Monday. Some residents objected, the council said. The pilot covered 30 sites and 120 users.", rights="synthetic")
GOOD = "V=S neg=s hedge=s cond=s quant=s num=s actor=s dir=s time=s USE=1"


def claim(text, ref="r1"):
    return Claim(Kind.FACT, text, (ref,), "facts[0]")


def ask(reply):
    return lambda prompt: reply


def pool(*replies):
    return {f"m{i}-{n}:1b": ask(r) for i, (n, r) in enumerate(zip(("gemma", "phi", "granite", "llama"), replies, strict=False))}


def test_parse_is_strict_and_fails_safe():
    assert parse_reply(GOOD, 3).verdict == "supported"
    assert parse_reply("<think>x</think>\n" + GOOD, 3).verdict == "supported"
    for bad in ("", "supported", "V=S", GOOD.replace("USE=1", "USE=0"), GOOD.replace("USE=1", "USE=9"), GOOD.replace("neg=s", "neg=a"),
                GOOD + " extra", "V=C neg=s hedge=s cond=s quant=s num=s actor=s dir=s time=s USE=1"):
        assert parse_reply(bad, 3).verdict == "abstain", bad
    assert parse_reply(GOOD.replace("V=S", "V=U"), 3).verdict == "unsupported"


def test_decide_needs_independent_agreement():
    s, u, a = parse_reply(GOOD, 3), parse_reply(GOOD.replace("V=S", "V=U"), 3), parse_reply("junk", 3)
    assert decide([s, s]) == "supported" and decide([s]) == "abstain"          # one vote is not enough
    assert decide([s, u]) == "abstain" and decide([s, a]) == "abstain" and decide([u, u]) == "unsupported"


def test_deterministic_pass_is_not_promoted_without_l3():
    c = claim("The council approved the plan on Monday.")
    assert assess(c, [R], pool(GOOD, GOOD))[0].status is Status.FACT                       # candidates that pass rules are still assessed
    assert assess(c, [R], pool("junk", GOOD))[0].status is Status.UNVERIFIED               # abstention fails safe
    assert assess(c, [R], pool(GOOD))[0].status is Status.UNVERIFIED                            # one vote only
    assert assess(c, [R], pool(GOOD.replace("V=S", "V=U"), GOOD.replace("V=S", "V=U")))[0].status is Status.REJECTED

    def boom(_):
        raise TimeoutError
    assert assess(c, [R], {"gemma:1b": boom, "phi:1b": ask(GOOD)})[0].status is Status.UNVERIFIED                       # timeout fails safe


def test_l3_clears_paraphrase_and_keeps_contributing_spans_with_provenance():
    c = claim("The council backed the plan.")                                                    # words not in the record: rules say unverified
    v, votes = assess(c, [R], pool(GOOD, GOOD))
    assert v.status is Status.FACT and v.spans and all(s.record == "r1" and R.text[s.start:s.end] == s.text for s in v.spans)
    assert len(votes) == 2
    multi = "V=S neg=s hedge=s cond=s quant=s num=s actor=s dir=s time=s USE=1,3"
    v2, _ = assess(claim("The council approved the plan and the pilot covered 30 sites."), [R], pool(multi, multi))
    assert v2.status is Status.FACT and len(v2.spans) == 2                                        # each contributing sentence kept


def test_l3_never_overrides_integrity_failures():
    for rec, c in ((Record("r1", R.text, rights="unknown"), claim("The council approved the plan on Monday.")),
                   (R, claim("The council approved the plan on Monday.", ref="r9")),
                   (R, claim("The council approved 777 plans on Monday.")),                       # number in no record
                   (R, claim("The weather was cold.")),                                           # nothing in the record states it
                   (R, Claim(Kind.FACT, "The council approved the plan.", ("r1",), "f", quote="invented words"))):
        v, votes = assess(c, [rec], pool(GOOD, GOOD))
        assert v.status is Status.REJECTED and votes == []


def test_non_facts_are_not_assessed():
    v, votes = assess(Claim(Kind.INTERPRETATION, "The council approved the plan.", ("r1",), "f"), [R], pool(GOOD, GOOD))
    assert v.status is Status.UNVERIFIED and votes == []


def test_prompt_has_claim_and_sources_only():
    p = build_prompt("A claim.", ["One.", "Two."])
    assert "S1: One." in p and "S2: Two." in p and "CLAIM: A claim." in p and "reasoning" not in p.lower().split("sources:")[0]


def test_independence_families():
    assert family("qwen3:8b") == family("qwen2.5:1.5b") == "qwen" and family("gpt-oss:120b") == "gptoss" and family("gemma4:12b") == "gemma"


def test_gate_uses_final_spans_not_claim_text():
    v, _ = assess(claim("The council backed the plan."), [R], pool(GOOD, GOOD))
    (item,) = adapt.VerifiedFinding([v]).evidence_for_next_stage()
    assert item["evidence"] == ["The council approved the plan on Monday."] and item["generated_gloss"] == "The council backed the plan."


@pytest.mark.parametrize("flag", ["neg", "hedge", "cond", "quant", "num", "actor", "dir", "time"])
def test_any_non_matching_flag_blocks_acceptance(flag):
    bad = GOOD.replace(f"{flag}=s", f"{flag}=d")
    assert assess(claim("The council approved the plan on Monday."), [R], pool(bad, bad))[0].status is not Status.FACT


def test_bench_tool_guards():
    import sys
    from datetime import datetime
    from zoneinfo import ZoneInfo
    sys.path.insert(0, "tools/intelligence")
    import l3_bench as lb
    with pytest.raises(SystemExit):
        lb._loopback("http://10.0.0.5:11434")
    assert lb._loopback("http://127.0.0.1:11434") == "http://127.0.0.1:11434"
    tz = ZoneInfo("Australia/Melbourne")
    assert lb._protected(datetime(2026, 12, 10, 6, 30, tzinfo=tz)) and lb._protected(datetime(2026, 12, 10, 18, 29, tzinfo=tz))
    assert not lb._protected(datetime(2026, 12, 10, 7, 30, tzinfo=tz)) and not lb._protected(datetime(2026, 12, 10, 22, 0, tzinfo=tz))
    assert lb.upper95(100, 0) == pytest.approx(0.03, abs=0.002) and lb.upper95(0, 0) is None and lb.upper95(150, 0) <= 0.02


def test_independence_is_enforced_inside_assess():
    called = []

    def mk(name, reply):
        def f(_):
            called.append(name)
            return reply
        return f
    vs = {"gemma4:12b": mk("gemma", GOOD), "qwen3:8b": mk("qwen", GOOD), "phi4-mini": mk("phi", GOOD)}
    v, votes = assess(claim("The council approved the plan on Monday."), [R], vs, generators=["qwen3:8b"])
    assert v.status is Status.FACT and called == ["gemma", "phi"] and len(votes) == 2            # qwen never asked about its own claim
    called.clear()
    v, votes = assess(claim("The council approved the plan on Monday."), [R], {"gemma4:12b": mk("gemma", GOOD), "qwen3:8b": mk("qwen", GOOD)},
                      generators=["qwen3:8b"])
    assert v.status is Status.UNVERIFIED and called == ["gemma"]                                  # one independent vote cannot accept


def test_hedged_or_attributed_rejection_is_not_overturned():
    rec = Record("r1", "Acme said about 14 million records may have been accessed.", rights="synthetic")
    v, votes = assess(Claim(Kind.FACT, "Acme cyber breach with up to 14 million records accessed", ("r1",), "f"), [rec], pool(GOOD, GOOD))
    assert v.status is Status.REJECTED and votes == []


def test_compact_reply_format_parses_strictly_and_p1_prompt_is_unchanged():
    ok = "V=S F=ssssssss USE=1,2"
    assert parse_reply(ok, 3).verdict == "supported" and parse_reply(ok, 3).use == (1, 2)
    assert parse_reply("V=S F=sssssssd USE=1", 3).verdict == "abstain"
    for bad in ("V=S F=sssssss USE=1", "V=S F=ssssssssx USE=1", "V=S F=ssssssss USE=0", "V=S F=ssssssss USE=9", "V=U F=sssssssa USE=0x"):
        assert parse_reply(bad, 3).verdict != "supported", bad
    assert parse_reply("V=U F=sssssssa USE=0", 3).verdict == "unsupported"
    full, compact = build_prompt("C.", ["One."]), build_prompt("C.", ["One."], compact=True)
    assert "neg=<s|d|a>" in full and "F=<eight letters" in compact and full != compact
    assert full.endswith("USE=<comma separated source numbers that together state the claim, or 0>")
