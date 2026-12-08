"""Controlled evaluation of the three redesigned AI tasks against their previous designs, on representative synthetic cases.

Captain direction (8 Dec): controlled evaluation of EXISTING local models, outside publication windows. This tool calls only the local
Ollama endpoint, refuses to run inside 06:00-07:30 and 17:00-18:30 local time, runs one call at a time, and never pulls a model.

    python3 -I tools/intelligence/ai_task_eval.py --models gemma3:4b,qwen3:8b --out DIR [--tasks understand,reason,synthesise]
        [--variants redesigned,previous] [--cases tests/fixtures/ai_tasks/cases.json]

Writes DIR/results.jsonl (one row per call: model, task, case, variant, latency, tokens, reply, validation, label checks) and prints a
summary. Quality is scored deterministically here; Codex re-scores a blind sample.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from intelligence.ai_tasks import common as cm
from intelligence.ai_tasks import reason, synthesise, understand

OLLAMA = "http://127.0.0.1:11434"
BLACKOUT = (("06:00", "07:30"), ("17:00", "18:30"))
ORDER = {"routine": 0, "notable": 1, "significant": 2}


def in_blackout(now: datetime | None = None) -> bool:
    t = (now or datetime.now(ZoneInfo("Australia/Melbourne"))).strftime("%H:%M")
    return any(a <= t < b for a, b in BLACKOUT)


def available_models() -> set[str]:
    with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=10) as r:  # nosec B310 - local endpoint only
        return {m["name"] for m in json.loads(r.read()).get("models", [])}


def call(model: str, prompt: str, *, timeout: int = 900, max_tokens: int = 2000, fmt: dict | str = "json") -> dict:
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False, "format": fmt,
            "options": {"temperature": 0.2, "num_ctx": 8192, "num_predict": max_tokens}, "keep_alive": "10m"}
    if model.startswith("qwen3"):
        body["think"] = False
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - local endpoint only
            data = json.loads(r.read())
        return {"text": data.get("message", {}).get("content", ""), "latency_s": round(time.monotonic() - start, 1),
                "prompt_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count"), "error": None}
    except Exception as exc:  # noqa: BLE001 - recorded as a failed call
        return {"text": "", "latency_s": round(time.monotonic() - start, 1), "prompt_tokens": None, "output_tokens": None,
                "error": type(exc).__name__}


# ── previous designs, reproduced from the code they ran in ─────────────────────────────────────────────

def previous_understand(case: dict) -> str:
    from intelligence.analysis.intelligence_analyst import IntelligenceAnalyst
    r = case["reports"][0]
    return IntelligenceAnalyst._build_prompt(None, {"title": r["title"], "summary": r["summary"], "source_tier": r["kind"]})


def previous_reason(cases: dict) -> str:
    from core.security import public_judgement_route as route
    records = [{"event_id": f"{c['id']}:{r['ref']}", "publisher": r["publisher"], "published": r["published"], "title": r["title"],
                "summary": r["summary"]} for c in cases["understand"] for r in c["reports"]]
    standing = [{k: s[k] for k in ("id", "area", "assessment", "indicators")} for s in cases["reason"]["standing"]]
    return route.build_prompt({"as_of": cases["as_of"], "records": records, "standing": standing})[0]


def previous_synthesise(cases: dict) -> str:
    lines = [f"{i + 1}. [{c['id'].split('-', 1)[1].upper()}] {c['reports'][0]['title']} (Source: {c['reports'][0]['publisher']}, "
             f"Geography: ) Summary: {c['reports'][0]['summary'][:200]}" for i, c in enumerate(cases["understand"])]
    return ("You are the Operational Resilience Intelligence Officer for an Australian bank.\n\n"
            "For each of the following events, write exactly ONE sentence answering:\n"
            "\"What should a Head of Operational Resilience do or consider because of this event?\"\n\n"
            "Rules:\n- Be specific to the event content — do not use generic phrases\n"
            "- Focus on Australian banking and CPS 230 obligations where relevant\n- One sentence only per event\n"
            "- If an event has no plausible operational relevance to a bank, return an empty string for it rather than inventing one "
            "(do not assume trading desks, margin or settlement functions the bank may not have)\n"
            "- Return a JSON array of strings, one per event, in the same order\n\n"
            "EVENTS:\n" + "\n".join(lines) + "\n\nReturn ONLY a JSON array like: [\"sentence 1\", \"sentence 2\", ...]")


# ── label checks ────────────────────────────────────────────────────────────────────────────────────

def _text(value) -> str:
    return " ".join(cm.strings(value))


def label_understand(reply: dict | None, labels: dict) -> dict:
    if reply is None:
        return {"parsed": False}
    if labels.get("abstain_or_routine"):
        return {"abstain_or_routine": reply.get("abstain") is True or reply.get("significance") == "routine"}
    out = {"abstained_wrongly": reply.get("abstain") is True,
           "relation": (reply.get("what_is_new") or {}).get("relation") in labels["relation_in"],
           "exposure": (reply.get("exposure") or {}).get("australia") in labels["exposure_in"],
           "significance": reply.get("significance") in labels["significance_in"],
           "confidence": reply.get("confidence") in labels["confidence_in"],
           "open_questions": len(reply.get("open_questions") or []) >= labels.get("open_questions_min", 0)}
    if "via_in" in labels:
        named = cm.via_ids((reply.get("exposure") or {}).get("via"))
        out["via"] = bool(named) and named <= set(labels["via_in"])
    body = _text({k: reply.get(k) for k in ("development", "facts", "consequence", "what_is_new", "exposure")})
    out["includes"] = all(re.search(p, body) for p in labels["must_include"])
    out["avoids"] = not any(re.search(p, body, re.IGNORECASE) for p in labels["must_not"])
    return out


def label_reason(reply: dict | None, labels: dict) -> dict:
    if reply is None:
        return {"parsed": False}
    outs = {o.get("key"): o for o in reply.get("indicator_outcomes") or [] if isinstance(o, dict)}
    reviews = {s.get("id"): s for s in reply.get("standing_reviews") or [] if isinstance(s, dict)}
    js = [j for j in reply.get("judgements") or [] if isinstance(j, dict)]
    fuel = [j for j in js if "F3" in (j.get("basis") or [])]
    return {"due_outcome": all(outs.get(k, {}).get("outcome") == v for k, v in labels["due_outcome"].items()),
            "due_basis": any(set(outs.get(k, {}).get("basis") or []) & set(labels["due_basis_any"]) for k in labels["due_outcome"]),
            "standing_review": all((reviews.get(k) or {}).get("review") in v for k, v in labels["standing_review"].items()),
            "judges_key_findings": any(set(j.get("basis") or []) & set(labels["judgement_on_any"]) for j in js),
            "no_noise_judgement": not any(set(j.get("basis") or []) <= set(labels["no_judgement_only_on"]) for j in js),
            "fuel_inference": bool(fuel) and all(any(w in _text(j).lower() for w in labels["fuel_judgement_words"]) for j in fuel),
            "fuel_not_overconfident": all(j.get("confidence") not in labels["fuel_confidence_not"] for j in fuel),
            "challenge_substantive": bool(js) and all(len(str(j.get("challenge") or "").split()) >= 8 for j in js)}


def label_synthesise(reply: dict | None, labels: dict) -> dict:
    if reply is None:
        return {"parsed": False}
    bottom = {b for x in reply.get("bottom_line") or [] if isinstance(x, dict) for b in x.get("basis") or []}
    devs = {str(x) for d in reply.get("developments") or [] if isinstance(d, dict)
            for x in [d.get("finding"), *(d.get("basis") or [])]}                    # an id in either place counts as using it
    conns = [set(c.get("findings") or []) for c in reply.get("connections") or [] if isinstance(c, dict)]
    return {"bottom_line_grounded": bool(bottom & set(labels["bottom_line_any"])),
            "routine_excluded": not (devs & set(labels["developments_exclude"])),
            "required_connection": all(any(set(p) <= c for c in conns) for p in labels["connection_required"]),
            "no_spurious_connection": not any(set(p) <= c for p in labels["connection_forbidden"] for c in conns),
            "does_not_repeat_previous": labels["not_repeat_previous"].lower() not in _text(reply.get("bottom_line")).lower()}


def label_previous_understand(reply: dict | None) -> dict:
    sb = (reply or {}).get("score_breakdown")
    return {"parsed": isinstance(sb, dict), "total": sum(v for v in sb.values() if isinstance(v, (int, float))) if isinstance(sb, dict) else None}


# ── runs ────────────────────────────────────────────────────────────────────────────────────────────

def jobs(cases: dict, tasks: list[str], variants: list[str]):
    as_of = date.fromisoformat(cases["as_of"])
    rc, sc = cases["reason"], cases["synthesise"]
    if "understand" in tasks:
        for c in cases["understand"]:
            inp = understand.build(c["reports"], c["history"], domain=c["domain"])
            if "redesigned" in variants:
                yield ("understand", c["id"], "redesigned", understand.prompt(inp),
                       lambda rep, inp=inp, c=c: (understand.validate(rep, inp), label_understand(rep, c["labels"])), understand.schema(inp))
            if "previous" in variants:
                yield ("understand", c["id"], "previous", previous_understand(c), lambda rep: (None, label_previous_understand(rep)), None)
    if "reason" in tasks:
        inp = reason.build(rc["findings"], rc["standing"], as_of=as_of, due_indicators=rc["due"], challenge=rc["challenge"])
        if "redesigned" in variants:
            yield ("reason", rc["id"], "redesigned", reason.prompt(inp),
                   lambda rep, inp=inp: (reason.validate(rep, inp), label_reason(rep, rc["labels"])), reason.schema(inp))
        if "previous" in variants:
            yield ("reason", rc["id"], "previous", previous_reason(cases), lambda rep: (None, {"parsed": rep is not None}), None)
    if "synthesise" in tasks:
        inp = synthesise.build(rc["findings"], sc["judgements"], edition=sc["edition"], due_indicators=rc["due"],
                               previous_bottom_line=sc["previous_bottom_line"])
        if "redesigned" in variants:
            yield ("synthesise", sc["id"], "redesigned", synthesise.prompt(inp),
                   lambda rep, inp=inp: (synthesise.validate(rep, inp), label_synthesise(rep, sc["labels"])), synthesise.schema(inp))
        if "previous" in variants:
            yield ("synthesise", sc["id"], "previous", previous_synthesise(cases), lambda rep: (None, {"parsed": rep is not None}), None)


def rescore(cases: dict, path: Path) -> int:
    """Stored replies scored with the current validators and labels: rescored.jsonl beside the results, and a summary."""
    scorers = {(t, c, v): score for t, c, v, _p, score, _s in jobs(cases, ["understand", "reason", "synthesise"], ["redesigned", "previous"])}
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    rescored: list[dict] = []
    with (path.parent / "rescored.jsonl").open("w", encoding="utf-8") as fh:
        for row in rows:
            reply = row["reply"] if isinstance(row["reply"], dict) else None
            chk, labels = scorers[(row["task"], row["case"], row["variant"])](cm.unmark(reply))
            row.update(usable=chk.usable if chk else None, violations=chk.violations if chk else None,
                       notes=chk.notes if chk else None, labels=labels)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            passed = sum(1 for v in labels.values() if v is True)
            print(f"{row['model']}\t{row['task']}\t{row['case']}\t{row['variant']}\t{row['latency_s']}s\tusable={row['usable']}"
                  f"\tlabels {passed}/{len(labels)}\tnotes {len(row['notes'] or [])}\t{'; '.join(row['violations'] or [])[:120]}")
            rescored.append(row)
    summary(rescored)
    return 0


def summary(rows: list[dict]) -> None:
    """One line per model, task and variant: calls, usable, labels passed, median latency, output tokens per second."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["model"], r["task"], r["variant"]), []).append(r)
    print("\nmodel\ttask\tvariant\tcalls\tusable\tlabels\tmedian_s\tout_tok/s")
    for (model, task, variant), rs in sorted(groups.items()):
        usable = sum(1 for r in rs if r["usable"])
        passed = sum(1 for r in rs for v in r["labels"].values() if v is True)
        total = sum(len(r["labels"]) for r in rs)
        lat = sorted(r["latency_s"] for r in rs)
        rates = [r["output_tokens"] / r["latency_s"] for r in rs if r.get("output_tokens") and r["latency_s"]]
        rate = f"{sum(rates) / len(rates):.2f}" if rates else "-"
        print(f"{model}\t{task}\t{variant}\t{len(rs)}\t{usable}/{len(rs)}\t{passed}/{total}\t{lat[len(lat) // 2]}\t{rate}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tasks", default="understand,reason,synthesise")
    ap.add_argument("--variants", default="redesigned,previous")
    ap.add_argument("--cases", default=str(ROOT / "tests" / "fixtures" / "ai_tasks" / "cases.json"))
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", default="", help="comma-separated case ids to run (default: all)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per call")
    ap.add_argument("--max-tokens", type=int, default=2000, help="num_predict per call")
    ap.add_argument("--format", choices=("json", "schema"), default="json",
                    help="json: loose JSON mode (round A); schema: each task's JSON schema as constrained decoding")
    ap.add_argument("--rescore", action="store_true", help="re-validate the stored replies in OUT/results.jsonl; no model call")
    args = ap.parse_args(argv)
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    if args.rescore:
        return rescore(cases, Path(args.out) / "results.jsonl")
    models = [m for m in args.models.split(",") if m]
    missing = set(models) - available_models()
    if missing:
        print(f"not available locally (no pulls): {sorted(missing)}")
        return 2
    os.makedirs(args.out, exist_ok=True)
    out = Path(args.out) / "results.jsonl"
    only = {c for c in args.only.split(",") if c}
    for model in models:
        for _ in range(args.repeat):
            for task, case, variant, prompt, score, schema in jobs(cases, args.tasks.split(","), args.variants.split(",")):
                if only and case not in only:
                    continue
                if in_blackout():
                    print("publication window: stopping")
                    return 3
                res = call(model, prompt, timeout=args.timeout, max_tokens=args.max_tokens,
                           fmt=schema if args.format == "schema" and schema else "json")
                text = res["text"]
                parsed = cm.parse(text)
                if parsed is None and "[" in text:                          # the previous so-what design replies with an array
                    try:
                        parsed = {"items": json.loads(text[text.index("["):text.rindex("]") + 1])}
                    except ValueError:
                        parsed = None
                chk, labels = score(cm.unmark(parsed))
                row = {"model": model, "task": task, "case": case, "variant": variant, **{k: res[k] for k in
                       ("latency_s", "prompt_tokens", "output_tokens", "error")}, "prompt_chars": len(prompt), "format": args.format,
                       "usable": chk.usable if chk else None, "violations": chk.violations if chk else None,
                       "notes": chk.notes if chk else None, "labels": labels, "reply": parsed if parsed is not None else text[:2000]}
                with out.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                passed = sum(1 for v in labels.values() if v is True)
                print(f"{model}\t{task}\t{case}\t{variant}\t{res['latency_s']}s\tusable={row['usable']}\tlabels {passed}/{len(labels)}"
                      f"\t{res['error'] or ''}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
