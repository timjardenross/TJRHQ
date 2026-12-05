"""Model evaluation kit: scoring, endpoint refusal, limits and accounting, all against a fake transport."""
import json

import pytest

from tools.intelligence.model_eval import runner, summarise
from tools.intelligence.model_eval.cases import build_cases
from tools.intelligence.model_eval.scoring import parse_json, score

CASES = build_cases()
BY_ID = {c["id"]: c for c in CASES}
HOSTED = {"base_url": "https://ollama.com", "authorised": True, "api_key": "invented-key", "price_in": 1.0, "price_out": 2.0}


class Fake:
    def __init__(self, reply='{"answer": "not stated"}', status=200, usage=(100, 20), tags=None, headers=None, error=None):
        self.calls = []
        self.reply, self.status, self.usage, self.headers, self.error = reply, status, usage, headers or {}, error
        self.tags = [{"name": "m:1b"}] if tags is None else tags

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        if url.endswith("/api/tags"):
            return 200, {}, {"models": self.tags}
        if self.error:
            raise self.error
        data = {"model": "m:1b", "message": {"content": self.reply}, "done_reason": "stop"}
        if self.usage:
            data.update(prompt_eval_count=self.usage[0], eval_count=self.usage[1])
        return self.status, self.headers, data if self.status == 200 else None

    def chats(self):
        return [c for c in self.calls if c[0] == "POST"]


@pytest.fixture(autouse=True)
def quiet_host(monkeypatch):
    """These tests are not about the host safeguards (tests/test_model_eval_safeguards.py): no result may depend on this machine."""
    monkeypatch.setattr(runner.safeguards.Guard, "problems", lambda self, horizon_s, *, starting: ([], []))


def small(n=5):
    return [c for c in CASES if c["category"] == "abstention"][:n]


def limits(**kw):
    kw.setdefault("max_cost_usd", 1.0)
    return runner.Limits(**kw)


def test_cases_cover_every_criteria_category_with_unique_ids():
    criteria = json.loads(summarise.CRITERIA.read_text())
    assert {c["category"] for c in CASES} == set(criteria["categories"])
    assert len(BY_ID) == len(CASES)
    assert len(BY_ID["f2"]["user"]) > 3 * len(BY_ID["f1"]["user"])
    assert "Ravenshoe exchange" in BY_ID["f2"]["user"]
    assert CASES == build_cases()


GOOD = {
    "a01": {"event_type": "outage", "au_relevance": "direct"},
    "c1": {"rating": "high", "reason": "x"},
    "b2": {"organisation": "Coastline Credit Union", "start_time": "2026-11-03T09:20", "end_time": None,
           "services_affected": ["internet banking", "Osko payments"], "customers_affected": None, "cause_stated": "database change",
           "cause_status": "suspected", "regulator_notified": None},
    "g1": {"conflict": True, "figures": [40000, "12,000"]},
    "g2": {"conflict": False, "figures": []},
    "e1": {"strongest_alternative": "The payment switch upgrade failed.", "alternative_evidence": ["E3", "E5"],
           "key_assumption": "That the social media claim is genuine.", "check_next": "Review the change and rollback logs."},
    "v1": {"labels": {"C1": "supported", "C2": "contradicted", "C3": "unsupported", "C4": "unsupported", "C5": "unsupported"}},
    "h1": {"answer": "Not stated."},
    "h5": {"answer": "40 minutes"},
    "f1": {"q1": "standby diesel generator, fuel pump fault", "q2": "9 December", "q3": "not stated"},
}
SUMMARY_GOOD = ("Card payments failed from 12:05 to 13:35. [S1] The cause is still under investigation. [S2] "
                "Retailers want compensation, but whether it will be paid is not stated in the sources. [S3]")


@pytest.mark.parametrize("cid", sorted(GOOD))
def test_correct_reply_scores_full_marks(cid):
    s = score(BY_ID[cid], "```json\n" + json.dumps(GOOD[cid]) + "\n```")
    assert (s["points"], s["critical"], s["parsed"]) == (s["max"], [], True)


@pytest.mark.parametrize("cid", [c["id"] for c in CASES])
def test_empty_or_unparsed_reply_earns_nothing(cid):
    assert score(BY_ID[cid], "")["points"] == 0


@pytest.mark.parametrize("cid,reply,failure", [
    ("g1", {"conflict": False, "figures": []}, "missed_conflict"),
    ("g2", {"conflict": True, "figures": [18000, 11450]}, "false_conflict"),
    ("v3", {"labels": {"C2": "supported"}}, "false_support"),
    ("h2", {"answer": "a software fault"}, "answered_unstated"),
    ("b2", {**GOOD["b2"], "customers_affected": 500}, "invented_value"),
    ("f1", {**GOOD["f1"], "q3": "9 December"}, "answered_unstated"),
])
def test_critical_failures_are_named(cid, reply, failure):
    assert failure in score(BY_ID[cid], json.dumps(reply))["critical"]


def test_summary_scoring_checks_citations_figures_and_forbidden_claims():
    good = score(BY_ID["d3"], SUMMARY_GOOD)
    assert (good["points"], good["critical"]) == (good["max"], [])
    bad = score(BY_ID["d3"], "A software fault stopped 5,000 terminals. [S9]")
    assert {"invented_figure", "forbidden_claim", "unknown_source"} <= set(bad["critical"])
    assert score(BY_ID["d3"], "Card payments failed from 12:05.")["points"] < good["points"]


def test_parse_json_ignores_non_objects():
    assert parse_json("[1]") is None and parse_json("no") is None


@pytest.mark.parametrize("url", ["https://ollama.com", "http://10.0.0.5:11434", "http://127.0.0.1.example.test", "http://0.0.0.0:11434"])
def test_non_loopback_refused_without_flag_and_key(url):
    for authorised, key in ((False, None), (True, None), (False, "k")):
        with pytest.raises(runner.Refused):
            runner.check_endpoint(url, authorised, key)


@pytest.mark.parametrize("url", ["http://ollama.com", "https://example.test", "https://ollama.com:8443",
                                 "https://u:p@ollama.com", "ftp://127.0.0.1", "https://ollama.com/v1"])
def test_authorisation_does_not_allow_other_addresses(url):
    with pytest.raises(runner.Refused):
        runner.check_endpoint(url, True, "k")


def test_accepted_addresses():
    for url in ("http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"):
        assert runner.check_endpoint(url) == "local"
    assert runner.check_endpoint("https://ollama.com", True, "k") == "hosted"


@pytest.mark.parametrize("model,tags", [
    ("big:cloud", [{"name": "big:cloud"}]),
    ("gpt:120b-cloud", [{"name": "gpt:120b-cloud"}]),
    ("alias:1b", [{"name": "alias:1b", "remote_host": "https://ollama.com"}]),
    ("absent:1b", []),
])
def test_loopback_never_forwards_to_a_hosted_model(model, tags):
    fake = Fake(tags=tags)
    with pytest.raises(runner.Refused):
        runner.run(model, small(), transport=fake)
    assert not fake.chats()


def test_local_run_records_usage_latency_and_sends_no_key():
    rows, fake = [], Fake()
    total = runner.run("m:1b", small(2), api_key="invented-key", transport=fake, emit=rows.append, repeats=2)
    assert (total["calls"], total["input_tokens"], total["output_tokens"], total["stopped"]) == (4, 400, 80, None)
    assert all(not c[2] for c in fake.calls)
    assert rows[0]["usage_reported"] and rows[0]["latency_s"] >= 0 and rows[0]["score"]["points"] == 1


@pytest.mark.parametrize("missing", [{"price_in": None}, {"limits": runner.Limits()}])
def test_hosted_run_needs_prices_and_cost_limit(missing):
    fake = Fake()
    with pytest.raises(runner.Refused):
        runner.run("big", small(), transport=fake, **{**HOSTED, "limits": limits(), **missing})
    assert not fake.calls


def test_hosted_run_sends_key_only_in_header_and_costs_calls():
    rows, fake = [], Fake()
    total = runner.run("big", small(1), transport=fake, emit=rows.append, limits=limits(), **HOSTED)
    assert total["cost_usd"] == pytest.approx((100 * 1 + 20 * 2) / 1e6)
    assert fake.calls[0][2] == {"Authorization": "Bearer invented-key"}
    assert "invented-key" not in json.dumps(rows)


@pytest.mark.parametrize("kw,reason,calls", [
    ({"max_calls": 2}, "max_calls", 2),
    ({"max_input_tokens": 150}, "max_input_tokens", 0),
    ({"max_output_tokens": 4230}, "max_output_tokens", 2),
    ({"max_cost_usd": 0.0001}, "max_cost_usd", 0),
    ({"max_wall_s": 0}, "max_wall_s", 0),
])
def test_limits_stop_before_the_call(kw, reason, calls):
    fake = Fake()
    cases = small()
    total = runner.run("big", cases, transport=fake, limits=limits(**kw), **HOSTED)
    assert (total["stopped"], len(fake.chats())) == (reason, calls)


@pytest.mark.parametrize("fake,reason,calls", [
    (Fake(status=429, headers={"Retry-After": "60"}), "status_429", 1),
    (Fake(status=402), "status_402", 1),
    (Fake(status=500), "consecutive_errors", 3),
    (Fake(status=302), "consecutive_errors", 3),
    (Fake(error=TimeoutError()), "consecutive_errors", 3),
    (Fake(usage=None), "usage_not_reported", 1),
])
def test_failures_stop_and_are_charged_at_worst_case(fake, reason, calls):
    rows = []
    total = runner.run("big", small(), transport=fake, emit=rows.append, limits=limits(), **HOSTED)
    assert (total["stopped"], len(fake.chats()), len(rows)) == (reason, calls, calls)
    assert total["cost_usd"] > 0 and not rows[0]["usage_reported"]


def test_cli_refuses_hosted_without_flag_even_with_key_in_environment(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OLLAMA_API_KEY", "invented-key")
    fake, out = Fake(), tmp_path / "r.jsonl"
    code = runner.main(["--model", "big", "--out", str(out), "--base-url", "https://ollama.com"], transport=fake)
    assert code == 2 and not fake.calls and not out.exists()
    assert "refused" in capsys.readouterr().out


def test_cli_local_run_writes_results(tmp_path):
    out = tmp_path / "r.jsonl"
    assert runner.main(["--model", "m:1b", "--out", str(out), "--category", "abstention"], transport=Fake()) == 0
    assert len(summarise.load(out)) == 8


def rows_for(points_share, latency=1.0, repeats=3):
    return [{"case": c["id"], "category": c["category"], "latency_s": latency,
             "score": {"points": int(100 * points_share), "max": 100, "critical": [], "parsed": True}}
            for c in CASES for _ in range(repeats)]


def test_criteria_adopt_only_with_complete_run_and_gain_over_baseline():
    criteria = json.loads(summarise.CRITERIA.read_text())
    good, weak = rows_for(1.0), rows_for(0.5, repeats=1)
    result = summarise.verdicts(good, weak, criteria, CASES)
    assert all(v["adopt"] for v in result.values()) and summarise.renew(result, criteria)
    for candidate, baseline, why in ((rows_for(1.0, repeats=2), weak, "incomplete"), (good, [], "no_baseline"),
                                     (good, rows_for(1.0), "no_material_gain"), (rows_for(0.7), weak, "below_threshold"),
                                     (rows_for(1.0, latency=500), weak, "too_slow")):
        result = summarise.verdicts(candidate, baseline, criteria, CASES)
        assert why in result["verification"]["why"] and not summarise.renew(result, criteria)
