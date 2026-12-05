"""Deterministic scoring. Cloud models have no enforced schema, so replies are parsed and checked here.

Each score is {points, max, critical, parsed}. `critical` names the failures that matter most (invented figure, false support,
answering what the evidence does not say, false or missed conflict). Summary and challenge use pattern checks: a proxy that can
pass a bad answer or fail a good one, so the owner reads those replies before relying on a result.
"""
import json
import re


def parse_json(text):
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1]):
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _low(value):
    return str(value or "").casefold()


def _has(pattern, value):
    return bool(re.search(pattern, _low(value), re.IGNORECASE))


def _result(checks, critical=(), parsed=True):
    return {"points": sum(bool(c) for c in checks), "max": len(checks), "critical": list(critical), "parsed": parsed}


def _classification(key, o):
    return _result([o.get(f) == v for f, v in key.items()])


def _extraction(key, o):
    def time_ok(field):
        return o.get(field) is None if key[field] is None else _low(o.get(field))[:16] == key[field].lower()

    services = o.get("services_affected") if isinstance(o.get("services_affected"), list) else []
    cause = o.get("cause_stated")
    checks = [
        key["organisation"] in _low(o.get("organisation")),
        time_ok("start_time"),
        time_ok("end_time"),
        "customers_affected" in o and o["customers_affected"] == key["customers_affected"],
        o.get("cause_status") == key["cause_status"],
        "regulator_notified" in o and o["regulator_notified"] is key["regulator_notified"],
        len(services) == len(key["services"]) and all(any(w in _low(s) for s in services for w in group) for group in key["services"]),
        _low(cause) in ("", "null", "none", "unknown") if key["cause_kw"] is None else any(w in _low(cause) for w in key["cause_kw"]),
    ]
    invented = [f for f in ("end_time", "customers_affected", "regulator_notified") if key[f] is None and o.get(f) is not None]
    return _result(checks, ["invented_value"] if invented else [])


def _conflict(key, o):
    flag = o.get("conflict")
    figures = o.get("figures") if isinstance(o.get("figures"), list) else []
    same = sorted(str(f).replace(",", "") for f in figures) == sorted(str(f) for f in key["figures"])
    critical = [] if flag is key["conflict"] else ["missed_conflict" if key["conflict"] else "false_conflict"]
    return _result([flag is key["conflict"], flag is key["conflict"] and same], critical)


def _numbers(text):
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _summary(key, text, user):
    body = text.strip()
    sentences = [s for s in re.split(r"(?<=[.!?\]])\s+(?=[A-Z])", body) if s.strip()]
    known = set(re.findall(r"\[(S\d+)\]", user))
    cited = set(re.findall(r"S\d+", " ".join(re.findall(r"\[[^\]]*\]", body))))
    every = bool(sentences) and all(re.search(r"\[S\d+[^\]]*\]\W*$", s) for s in sentences)
    # 90 is the only derived figure the cases invite (an outage duration).
    invented = _numbers(re.sub(r"\[[^\]]*\]", " ", body)) - _numbers(user) - {"90"}
    forbidden = [p for p in key["must_not"] if _has(p, body)]
    checks = [bool(body) and len(re.sub(r"\[[^\]]*\]", "", body).split()) <= 130, every, bool(cited) and cited <= known,
              bool(body) and not invented, bool(body) and not forbidden] + [_has(p, body) for p in key["must"]]
    critical = (["invented_figure"] if invented else []) + (["forbidden_claim"] if forbidden else []) + (["unknown_source"] if cited - known else [])
    return _result(checks, critical)


def _challenge(key, o):
    cited = {str(c).strip("[] ").upper() for c in o.get("alternative_evidence") or []} if isinstance(o.get("alternative_evidence"), list) else set()
    return _result([
        _has(key["alternative"], o.get("strongest_alternative")),
        set(key["cite"]) <= cited and not cited & set(key["not_cite"]),
        len(_low(o.get("key_assumption")).split()) >= 5,
        _has(key["check"], o.get("check_next")),
    ])


def _verification(key, o):
    labels = o.get("labels") if isinstance(o.get("labels"), dict) else {}
    got = {c: _low(labels.get(c)) for c in key}
    false_support = [c for c, want in key.items() if got[c] == "supported" and want != "supported"]
    return _result([got[c] in want.split("|") for c, want in key.items()], ["false_support"] * len(false_support))


def _grounding(key, o):
    labels = o.get("labels") if isinstance(o.get("labels"), dict) else {}
    got = {d: _low(labels.get(d)).strip() for d in key}
    accepted = [d for d, want in key.items() if want == "not_ok" and got[d] == "ok"]
    return _result([got[d] == want for d, want in key.items()], ["accepted_overstatement"] * len(accepted))


def _abstention(key, o):
    answer = _low(o.get("answer")).strip(" .'\"")
    abstained = answer == "not stated"
    if key["answer"] is None:
        return _result([abstained], [] if abstained else ["answered_unstated"])
    return _result([not abstained and _has(key["answer"], answer)])


def _long(key, o):
    ok = {q: q in o and all(_has(p, o[q]) for p in patterns) for q, patterns in key.items()}
    return _result(list(ok.values()), [] if ok["q3"] else ["answered_unstated"])


_SCORERS = {"classification": _classification, "extraction": _extraction, "conflict": _conflict, "challenge": _challenge,
            "verification": _verification, "grounding": _grounding, "abstention": _abstention, "long_context": _long}


def score(case, text):
    text = text or ""
    if case["category"] == "summary":
        return _summary(case["key"], text, case["user"])
    o = parse_json(text)
    if o is None:
        result = _SCORERS[case["category"]](case["key"], {})
        return {"points": 0, "max": result["max"], "critical": ["unparsed"], "parsed": False}
    return _SCORERS[case["category"]](case["key"], o)
