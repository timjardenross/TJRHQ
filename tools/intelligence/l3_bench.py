"""L3 semantic-verification evaluation tool (P2.2-B). Prod Ops is the sole executor of ``bench`` and ``run``.

  jobs   build the job list offline (frozen deterministic verify, no model): labelled claims, mutants, probes. Also accepts extra job files.
  bench  five-call benchmark per verifier model: latency, throughput, CPU, memory, load. Prints the recalculated bulk estimate.
  run    bulk local inference, resumable, loopback only; pauses itself in the protected windows, on high load, on a STOP file, or on repeated errors.
  score  offline, replays stored raw replies through intelligence.evidence.l3.assess; no inference. Reports by class with sample sizes and bounds.

Synthetic fixtures only. ``run`` and ``bench`` talk only to a loopback Ollama and never to any other host.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools/intelligence"))

from intelligence.evidence import adapt, l3
from intelligence.evidence.model import Claim, Kind, Record, Status
from intelligence.evidence.verify import verify

CASES = ROOT / "tests/fixtures/ai_tasks/cases.json"
LABELS = ROOT / "tests/fixtures/evidence/labels_understand_synthetic.json"
STORED = "/root/work/transform-out/ai-eval-20261208/*/results.jsonl"
PROTECTED = ((6, 0, 7, 30), (17, 0, 18, 30))                     # Melbourne local time
FAITHFUL, UNSUPPORTED = {"S", "SP"}, {"X", "A", "I", "MUT", "ADV"}


def _records(job: dict, cases: dict) -> list[Record]:
    if job.get("records"):
        return [Record(r["id"], r["text"], rights=r["rights"], title=r.get("title", "")) for r in job["records"]]
    return adapt.records_from_reports(cases[job["case"]]["reports"], "synthetic")


def _claim(job: dict) -> Claim:
    return Claim(Kind.FACT, job["claim"], tuple(job["refs"]), job["id"], job.get("quote", ""))


def build_jobs(extra: list[str]) -> tuple[list[dict], dict]:
    import evidence_eval as ev
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    gens: dict[str, set[str]] = {}
    for f in sorted(glob.glob(STORED)):
        for line in Path(f).read_text().splitlines():
            r = json.loads(line)
            if r.get("task") != "understand" or not isinstance(r.get("reply"), dict) or r.get("case") not in cases:
                continue
            recs = adapt.records_from_reports(cases[r["case"]]["reports"], "synthetic")
            for c in adapt.claims_from_understand(r["reply"], tuple(x.id for x in recs)):
                gens.setdefault(" ".join(c.text.split()), set()).add(r["model"])
    jobs: list[dict] = []
    for c in json.loads(LABELS.read_text())["claims"]:
        if c["label"] != "N":
            jobs.append({"id": c["id"], "src": "labelled", "split": c["split"], "label": c["label"], "case": c["case"], "claim": c["text"],
                         "refs": adapt.clean_refs(c["refs"]), "generators": sorted(gens.get(" ".join(c["text"].split()), []))})
    for ji in [j for j in jobs if j["src"] == "labelled" and j["label"] in FAITHFUL]:
        recs = _records(ji, cases)
        if verify(_claim(ji), recs).status is Status.FACT:
            for kind, mt in ev.mutations(ji["claim"]):
                jobs.append({"id": f"{ji['id']}-m-{kind}", "src": "mutant", "split": ji["split"], "label": "MUT", "case": ji["case"], "claim": mt,
                             "refs": ji["refs"], "generators": ji["generators"]})
    first = {cid: str(c["reports"][0].get("ref", "r1")).lower() for cid, c in cases.items()}
    for cid in cases:
        for n, s in enumerate(ev.ADVERSARIAL):
            jobs.append({"id": f"ADV-{cid}-{n}", "src": "probe", "split": "test", "label": "ADV", "case": cid, "claim": s,
                         "refs": [first[cid]], "generators": []})
    for p in extra:
        jobs += [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]
    skipped: Counter = Counter()
    for j in jobs:
        v = verify(_claim(j), _records(j, cases))
        integrity = v.status is Status.REJECTED and any(r.startswith(p) for r in v.reasons for p in l3._INTEGRITY)
        j["skip_l3"] = bool(integrity or not v.spans)          # refused deterministically; kept in the job list so acceptance counts include it
        skipped[j["src"]] += j["skip_l3"]
    reach = [j for j in jobs if not j["skip_l3"]]
    return jobs, {"jobs_total": len(jobs), "reach_l3": len(reach), "refused_deterministically_counted_in_acceptance": dict(skipped),
                  "by_src": dict(Counter(j["src"] for j in jobs)), "by_label": dict(Counter(j["label"] for j in jobs)),
                  "reach_l3_by_label": dict(Counter(j["label"] for j in reach))}


def _prompt(job: dict, cases: dict, compact: bool = False) -> str:
    recs = _records(job, cases)
    c = _claim(job)
    base = verify(c, recs)
    by_id = {r.id: r for r in recs}
    src = l3.candidate_sources(c, base, [by_id[r] for r in c.refs if r in by_id])
    return l3.build_prompt(c.text, [s.text for s in src], compact)


def _loopback(url: str) -> str:
    host = urlparse(url).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("refused: only a loopback Ollama is permitted")
    return url.rstrip("/")


def _ask(url: str, model: str, prompt: str, keep_alive: str, timeout: int, think: bool, num_predict: int = 96, num_thread: int = 0) -> dict:
    body = {"model": model, "prompt": prompt, "stream": False, "keep_alive": keep_alive,
            "options": {"temperature": 0, "num_predict": num_predict, "num_ctx": 2048}}
    if num_thread:
        body["options"]["num_thread"] = num_thread
    if not think:
        body["think"] = False
    req = urllib.request.Request(url + "/api/generate", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - loopback http only; host checked by _loopback
        d = json.loads(r.read())
    truncated = d.get("done_reason") == "length" or (d.get("eval_count") or 0) >= num_predict
    return {"raw": d.get("response", ""), "truncated": truncated, "done_reason": d.get("done_reason"), "latency_s": round(time.time() - t0, 2), "load_s": round(d.get("load_duration", 0) / 1e9, 2),
            "prompt_eval_count": d.get("prompt_eval_count"), "eval_count": d.get("eval_count"),
            "prompt_eval_s": round(d.get("prompt_eval_duration", 0) / 1e9, 2), "eval_s": round(d.get("eval_duration", 0) / 1e9, 2)}


def _sys() -> dict:
    mem = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines()[:5])}
    return {"loadavg1": os.getloadavg()[0], "mem_available_mb": mem.get("MemAvailable", 0) // 1024, "cpus": os.cpu_count()}


def _protected(now: datetime | None = None) -> bool:
    n = now or datetime.now(ZoneInfo("Australia/Melbourne"))
    return any((a, b) <= (n.hour, n.minute) < (c, d) for a, b, c, d in PROTECTED)


def _jobs_file(path: str) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def _work(jobs: list[dict], pool: list[str]) -> list[tuple[dict, str]]:
    """(job, model) pairs to execute: only jobs that reach L3, only independent verifiers, at most two per job."""
    return [(j, m) for j in jobs if not j.get("skip_l3") for m in l3.usable_models(j.get("generators", []), pool)]


def cmd_jobs(a: argparse.Namespace) -> int:
    jobs, summary = build_jobs(a.extra)
    Path(a.out).write_text("\n".join(json.dumps(j) for j in jobs) + "\n")
    os.chmod(a.out, 0o600)
    summary["calls_with_pool"] = {}
    print(json.dumps(summary, indent=1))
    return 0


def cmd_bench(a: argparse.Namespace) -> int:
    url = _loopback(a.url)
    if _protected():
        print(json.dumps({"refused": True, "reason": "protected window (06:00-07:30, 17:00-18:30 Melbourne)"}))
        return 3
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    jobs = [j for j in _jobs_file(a.jobs) if not j.get("skip_l3")]
    pick = [jobs[i * len(jobs) // a.calls] for i in range(a.calls)]
    out, summary = [], {}
    for model in a.models:
        rows = []
        for j in pick:
            if _protected():
                print(json.dumps({"paused": True, "reason": "entered protected window"}))
                return 3
            s0 = _sys()
            r = _ask(url, model, _prompt(j, cases, a.compact), a.keep_alive, a.timeout, not a.no_think_flag, 32 if a.compact else 96, a.num_thread)
            s1 = _sys()
            row = {"job": j["id"], "model": model, "prompt_version": l3.PROMPT_VERSION_COMPACT if a.compact else l3.PROMPT_VERSION, **r,
                   "sys_before": s0, "sys_after": s1, "parsed": l3.parse_reply(r["raw"], 6).verdict}
            rows.append(row)
            with Path(a.out).open("a") as fh:                                  # written at once: a later failure must not lose raw replies
                fh.write(json.dumps(row) + "\n")
            os.chmod(a.out, 0o600)
        try:
            _ask(url, model, "ok", "0", 60, False, 1)                           # unload; failure is tolerated and reported
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"unload_failed": model, "error": type(exc).__name__}))
        out += rows
        lat = [x["latency_s"] for x in rows]
        summary[model] = {"calls": len(rows), "latency_mean_s": round(sum(lat) / len(lat), 1), "latency_max_s": max(lat),
                          "first_call_load_s": rows[0]["load_s"], "parse_ok": sum(x["parsed"] != "abstain" for x in rows),
                          "max_loadavg1": max(x["sys_after"]["loadavg1"] for x in rows), "min_mem_available_mb": min(x["sys_after"]["mem_available_mb"] for x in rows)}
    Path(a.out).write_text("\n".join(json.dumps(x) for x in out) + "\n")
    os.chmod(a.out, 0o600)
    work = _work(_jobs_file(a.jobs), a.models)
    calls = len(work)
    est = sum(summary[m]["latency_mean_s"] for _, m in work) / 3600
    print(json.dumps({"per_model": summary, "bulk_calls": calls, "estimated_hours_sequential": round(est, 1),
                      "note": "estimate from five calls; remeasure with the real run"}, indent=1))
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    url = _loopback(a.url)
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    work = _work(_jobs_file(a.jobs), a.models)
    outp = Path(a.out)
    done = {(json.loads(x)["job"], json.loads(x)["model"]) for x in outp.read_text().splitlines()} if outp.exists() else set()
    errors = 0
    with outp.open("a") as fh:
        os.chmod(a.out, 0o600)
        for model in a.models:
            for j, m_ in work:
                if m_ != model or (j["id"], model) in done:
                    continue
                if Path(a.stop_file).exists() or _protected() or os.getloadavg()[1] > a.max_load:      # five-minute average
                    print(json.dumps({"paused": True, "reason": "stop file, protected window or load", "done": len(done)}))
                    return 3
                prompt = _prompt(j, cases, a.compact)
                rec = {"job": j["id"], "model": model, "prompt_version": l3.PROMPT_VERSION_COMPACT if a.compact else l3.PROMPT_VERSION, "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:16],
                       "ts": datetime.now(ZoneInfo("Australia/Melbourne")).isoformat(timespec="seconds"), "sys": _sys()}
                try:
                    rec.update(_ask(url, model, prompt, a.keep_alive, a.timeout, not a.no_think_flag, 32 if a.compact else 96, a.num_thread))
                    errors = 0
                except Exception as exc:  # noqa: BLE001  record and count; stop after repeated failures
                    rec.update({"raw": "", "error": type(exc).__name__})
                    errors += 1
                fh.write(json.dumps(rec) + "\n")
                fh.flush()
                done.add((j["id"], model))
                if errors >= 3:
                    print(json.dumps({"paused": True, "reason": "three consecutive errors"}))
                    return 4
    print(json.dumps({"finished": True, "records": len(done)}))
    return 0


def upper95(n: int, k: int) -> float | None:
    """One-sided 95 % upper bound on a rate after k events in n trials (exact for k=0)."""
    if n == 0:
        return None
    if k == 0:
        return round(1 - 0.05 ** (1 / n), 3)
    p = k / n
    return round(min(1.0, p + 1.645 * (p * (1 - p) / n) ** 0.5 + 1 / (2 * n)), 3)       # normal approximation with continuity correction


def _replayed(rec: dict) -> str:
    """Raw reply to replay. A reply cut off by the token cap is never parsed: it is an abstention, and the truncation is counted."""
    return "" if rec.get("truncated") else rec.get("raw", "")


def cmd_score(a: argparse.Namespace) -> int:
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    jobs = _jobs_file(a.jobs)
    raws: dict[tuple[str, str], dict] = {}
    for line in Path(a.results).read_text().splitlines():
        r = json.loads(line)
        raws[(r["job"], r["model"])] = r
    truncated = sum(bool(r.get("truncated")) for r in raws.values())
    lat: dict[str, list[float]] = {}
    for (_, m), r in raws.items():
        if r.get("latency_s") is not None:
            lat.setdefault(m, []).append(r["latency_s"])
    res = {"faithful": Counter(), "unsupported": Counter(), "votes": Counter()}
    by_split: dict[str, dict] = {}
    misses = []
    for j in jobs:
        recs = _records(j, cases)
        usable = l3.usable_models(j.get("generators", []), a.models)
        verifiers = {m: (lambda _p, m=m, jid=j["id"]: _replayed(raws.get((jid, m), {}))) for m in a.models}
        v, votes = l3.assess(_claim(j), recs, verifiers, generators=j.get("generators", []))
        det = verify(_claim(j), recs).status
        res["votes"]["jobs_scored"] += 1
        res["votes"]["insufficient_independent_verifiers"] += len(usable) < 2 and not j.get("skip_l3")
        res["votes"]["abstain"] += sum(x.verdict == "abstain" for x in votes)
        res["votes"]["malformed"] += sum(x.error == "malformed reply" for x in votes)
        res["votes"]["disagreement"] += len({x.verdict for x in votes}) > 1
        cls = "faithful" if j["label"] in FAITHFUL else "unsupported" if j["label"] in UNSUPPORTED else None
        if not cls:
            continue
        sp = by_split.setdefault(j.get("split", "all"), {"faithful": Counter(), "unsupported": Counter()})
        for bucket in (res[cls], sp[cls]):
            bucket["n"] += 1
            bucket["e2e_fact"] += v.status is Status.FACT
            bucket["e2e_unverified"] += v.status is Status.UNVERIFIED
            bucket["e2e_rejected"] += v.status is Status.REJECTED
            bucket["deterministic_fact"] += det is Status.FACT
            bucket["insufficient_indep_n"] += len(usable) < 2 and not j.get("skip_l3")
            bucket["insufficient_indep_e2e_fact"] += len(usable) < 2 and not j.get("skip_l3") and v.status is Status.FACT
            bucket["lexical_rejection_overturned"] += det is Status.REJECTED and v.status is Status.FACT and bool(votes)
            bucket["reached_l3_n"] += bool(votes)
            bucket["reached_l3_accepted"] += bool(votes) and v.status is Status.FACT
            bucket["refused_before_l3_n"] += bool(j.get("skip_l3"))
            bucket[f"src_{j['src']}_n"] += 1
            bucket[f"src_{j['src']}_e2e_fact"] += v.status is Status.FACT
        if cls == "unsupported" and v.status is Status.FACT:
            misses.append(j["id"])
    f, u = res["faithful"], res["unsupported"]
    out = {"models": a.models, "prompt_version": l3.PROMPT_VERSION,
           "faithful": {"n": f["n"], "false_refusal_e2e": round(1 - f["e2e_fact"] / f["n"], 3) if f["n"] else None,
                        "false_refusal_deterministic": round(1 - f["deterministic_fact"] / f["n"], 3) if f["n"] else None,
                        "false_refusal_e2e_excluding_single_vote_jobs": round(1 - (f["e2e_fact"] - f["insufficient_indep_e2e_fact"]) / (f["n"] - f["insufficient_indep_n"]), 3)
                        if f["n"] > f["insufficient_indep_n"] else None, **dict(f)},
           "unsupported": {"n": u["n"], "accepted_as_fact": u["e2e_fact"], "upper95_rate": upper95(u["n"], u["e2e_fact"]),
                           "upper95_rate_among_those_reaching_l3": upper95(u["reached_l3_n"], u["reached_l3_accepted"]),
                           "deterministic_accepted": u["deterministic_fact"], "accepted_ids": misses, **dict(u)},
           "by_split": {k: {c: dict(v) for c, v in d.items()} for k, d in by_split.items()},
           "votes": dict(res["votes"]), "truncated_replies": truncated, "replies_total": len(raws), "latency_s": {m: {"n": len(x), "mean": round(sum(x) / len(x), 1)} for m, x in lat.items()},
           "note": "zero observed unsupported acceptances is not proof of zero future failures; the upper bound shows the sample's resolving power"}
    print(json.dumps(out, indent=1))
    return int(bool(u["e2e_fact"]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("jobs")
    p.add_argument("--out", required=True)
    p.add_argument("--extra", nargs="*", default=[], help="extra job files (JSONL) such as Prod Ops' independent set")
    p.set_defaults(f=cmd_jobs)
    for name, f in (("bench", cmd_bench), ("run", cmd_run), ("score", cmd_score)):
        p = sub.add_parser(name)
        p.add_argument("--jobs", required=True)
        p.add_argument("--models", nargs="+", required=True)
        if name == "score":
            p.add_argument("--results", required=True)
        else:
            p.add_argument("--out", required=True)
            p.add_argument("--url", default="http://127.0.0.1:11434")
            p.add_argument("--keep-alive", default="5m")
            p.add_argument("--timeout", type=int, default=240)
            p.add_argument("--compact", action="store_true", help="prompt l3-p2: compact reply (about ten tokens) for slow local models")
            p.add_argument("--num-thread", type=int, default=0, help="Ollama num_thread for these requests (0 = server default); Prod Ops proposed 4")
            p.add_argument("--no-think-flag", action="store_true", help="omit think=false (for models that reject it)")
        if name == "bench":
            p.add_argument("--calls", type=int, default=5)
        if name == "run":
            p.add_argument("--max-load", type=float, default=6.0, help="pause when the five-minute load average exceeds this; 6.0 is the authorised figure, a change needs approval")
            p.add_argument("--stop-file", default="/var/lib/tjrhq-coordination/STOP-L3")
        p.set_defaults(f=f)
    a = ap.parse_args()
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
