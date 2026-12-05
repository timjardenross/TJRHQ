"""Apply criteria.json to result files. Usage: python -m tools.intelligence.model_eval.summarise --candidate c.jsonl --baseline b.jsonl"""
import argparse
import json
import math
from pathlib import Path

CRITERIA = Path(__file__).with_name("criteria.json")


def load(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def totals(rows):
    out = {}
    for row in rows:
        if "score" not in row:
            continue
        t = out.setdefault(row["category"], {"points": 0, "max": 0, "calls": 0, "critical": 0, "parsed": 0, "latency": [], "repeats": {}})
        s = row["score"]
        t["points"] += s["points"]
        t["max"] += s["max"]
        t["calls"] += 1
        t["critical"] += bool(s["critical"])
        t["parsed"] += s["parsed"]
        t["latency"].append(row["latency_s"])
        t["repeats"][row["case"]] = t["repeats"].get(row["case"], 0) + 1
    return out


def verdicts(candidate, baseline, criteria, cases):
    """One verdict per category. `baseline` may be empty, which is reported and blocks adoption."""
    got, base = totals(candidate), totals(baseline)
    result = {}
    for name, rule in criteria["categories"].items():
        expected = [c["id"] for c in cases if c["category"] == name]
        t = got.get(name)
        if not t or any(t["repeats"].get(i, 0) < criteria["repeats_required"] for i in expected):
            result[name] = {"adopt": False, "why": ["incomplete"]}
            continue
        value = t["points"] / t["max"]
        why = []
        if value < rule["min_score"]:
            why.append("below_threshold")
        if t["critical"] / t["calls"] > rule["max_critical_rate"]:
            why.append("critical_failures")
        if t["parsed"] / t["calls"] < criteria["parse_rate_min"]:
            why.append("unparsed_replies")
        if sorted(t["latency"])[math.ceil(0.95 * t["calls"]) - 1] > criteria["latency_p95_s_max"]:
            why.append("too_slow")
        b = base.get(name)
        if not b or any(i not in b["repeats"] for i in expected):
            why.append("no_baseline")
            base_value = None
        else:
            base_value = b["points"] / b["max"]
            # A baseline that already passes the threshold needs no paid replacement.
            if base_value >= rule["min_score"] or value - base_value < criteria["margin_over_baseline"]:
                why.append("no_material_gain")
        result[name] = {"adopt": not why, "score": round(value, 3), "baseline": base_value and round(base_value, 3), "why": why}
    return result


def renew(result, criteria):
    return sum(result[c]["adopt"] for c in criteria["gap_categories"]) >= criteria["gap_categories_required_to_renew"]


def main(argv=None):
    from .cases import build_cases

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate", required=True, help="results of ONE hosted model")
    p.add_argument("--baseline", help="results of one local model")
    a = p.parse_args(argv)
    criteria = json.loads(CRITERIA.read_text())
    result = verdicts(load(a.candidate), load(a.baseline) if a.baseline else [], criteria, build_cases())
    print(json.dumps({"categories": result, "supports_renewal": renew(result, criteria)}, indent=1))


if __name__ == "__main__":
    main()
