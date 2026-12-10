"""L3 harness tests with mock verifiers only: no model, no network."""
from __future__ import annotations

import json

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


# ── benchmark tooling, validated offline (no Ollama is contacted: urlopen is replaced) ──────────────────────────────────────────────
class _Resp:
    def __init__(self, body):
        self._b = json.dumps(body).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_server(monkeypatch, replies, unload_fails=True):
    import urllib.request
    seen = []

    def urlopen(req, timeout=0):
        body = json.loads(req.data)
        seen.append(body)
        if body["prompt"] == "ok":
            if unload_fails:
                raise TimeoutError
            return _Resp({"response": ""})
        r = replies.pop(0)
        return _Resp(r)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return seen


def _bench_args(tmp_path, jobs, **kw):
    import argparse
    return argparse.Namespace(jobs=str(jobs), models=["m:1b"], out=str(tmp_path / "out.jsonl"), url="http://127.0.0.1:11434", keep_alive="5m", timeout=5,
                              no_think_flag=False, calls=3, compact=False, num_thread=0, **kw)


def test_bench_persists_every_row_survives_unload_failure_and_flags_truncation(tmp_path, monkeypatch, capsys):
    import sys
    sys.path.insert(0, "tools/intelligence")
    import l3_bench as lb
    jobs = tmp_path / "jobs.jsonl"
    src = [j for j in lb.build_jobs([])[0] if not j.get("skip_l3")][:3]
    jobs.write_text("\n".join(json.dumps(j) for j in src))
    monkeypatch.setattr(lb, "_protected", lambda now=None: False)
    ok = {"response": GOOD, "done_reason": "stop", "eval_count": 30}
    cut = {"response": "V=S neg=s hedge=s cond=s quant=s num=s actor=s di", "done_reason": "length", "eval_count": 96}
    seen = _fake_server(monkeypatch, [ok, cut, ok])
    assert lb.cmd_bench(_bench_args(tmp_path, jobs)) == 0
    rows = [json.loads(x) for x in (tmp_path / "out.jsonl").read_text().splitlines()]
    assert len(rows) == 3 and [r["truncated"] for r in rows] == [False, True, False]            # every raw reply persisted despite the unload failure
    assert rows[1]["parsed"] == "abstain" and seen[0]["options"]["num_predict"] == 96
    assert "unload_failed" in capsys.readouterr().out


def test_compact_mode_uses_small_cap_and_truncated_replies_are_never_replayed(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, "tools/intelligence")
    import l3_bench as lb
    assert lb._replayed({"raw": GOOD, "truncated": True}) == "" and lb._replayed({"raw": GOOD}) == GOOD
    jobs = tmp_path / "jobs.jsonl"
    jobs.write_text("\n".join(json.dumps(j) for j in [j for j in lb.build_jobs([])[0] if not j.get("skip_l3")][:3]))
    monkeypatch.setattr(lb, "_protected", lambda now=None: False)
    seen = _fake_server(monkeypatch, [{"response": "V=S F=ssssssss USE=1", "done_reason": "stop", "eval_count": 12}] * 3, unload_fails=False)
    a = _bench_args(tmp_path, jobs)
    a.compact = True
    assert lb.cmd_bench(a) == 0 and seen[0]["options"]["num_predict"] == 32 and "F=<eight letters" in seen[0]["prompt"]


def test_run_persists_each_row_and_resumes(tmp_path, monkeypatch):
    import argparse
    import sys
    sys.path.insert(0, "tools/intelligence")
    import l3_bench as lb
    jobs = tmp_path / "jobs.jsonl"
    jobs.write_text("\n".join(json.dumps(j) for j in [j for j in lb.build_jobs([])[0] if not j.get("skip_l3")][:4]))
    monkeypatch.setattr(lb, "_protected", lambda now=None: False)
    monkeypatch.setattr(lb.os, "getloadavg", lambda: (0.1, 0.1, 0.1))
    calls = {"n": 0}

    def ask(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 3:
            raise TimeoutError
        return {"raw": GOOD, "truncated": False, "latency_s": 1.0}
    monkeypatch.setattr(lb, "_ask", ask)
    a = argparse.Namespace(jobs=str(jobs), models=["gemma4:12b"], out=str(tmp_path / "r.jsonl"), url="http://127.0.0.1:11434", keep_alive="5m", timeout=5,
                           no_think_flag=False, compact=False, num_thread=0, max_load=7.0, stop_file=str(tmp_path / "STOP"))
    assert lb.cmd_run(a) == 0
    rows = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text().splitlines()]
    assert len(rows) == 4 and rows[2].get("error") == "TimeoutError" and all("prompt_sha" in r for r in rows)     # failure recorded, run continues
    assert lb.cmd_run(a) == 0 and len((tmp_path / "r.jsonl").read_text().splitlines()) == 4                         # resume adds nothing
    (tmp_path / "STOP").write_text("")
    (tmp_path / "r.jsonl").unlink()
    assert lb.cmd_run(a) == 3                                                                                    # stop file pauses before any call
