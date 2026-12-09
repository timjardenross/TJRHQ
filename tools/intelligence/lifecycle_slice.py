"""One complete intelligence journey, end to end, from stored events to a controlled publication draft.

Captain direction (9 Dec 2026, delivery phase): demonstrate collection -> selection -> Understand -> Reason -> Synthesise -> controlled
publication using existing capabilities only. Nothing here is new design: it chains the significance selection, the three validated task
contracts (``intelligence.ai_tasks``) and the existing local model endpoint, in that order, and stops at a local draft.

    python3 -I tools/intelligence/lifecycle_slice.py --events EVENTS.jsonl --end 2026-12-05T00:00:00+00:00 --out DIR
        [--model qwen3:8b] [--items 3] [--stub]

Controls (all mandatory, none new):
  * Publisher rights are applied twice before any text reaches a model: the edition gate (title and link only for headline-only sources,
    paused or unresolved dropped) and the scheduler's model gate (``source_use`` must be full or headline). Unreadable rights abort.
  * Only the local endpoint is called, never inside 06:00-07:30 or 17:00-18:30 Melbourne, one call at a time. ``--stub`` makes no call.
  * Every reply goes through its task's deterministic validator. A finding, judgement or synthesis that is not usable never flows on.
  * The draft is written under DIR (mode 700, files 600), is labelled model-generated and not yet human-reviewed, and is never sent,
    committed or printed. The only console output is counts, booleans and timings.
Prod Ops is the sole executor of model runs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from intelligence.ai_tasks import common as cm
from intelligence.ai_tasks import reason, synthesise, understand
from intelligence.brief import significance_edition as se

DRAFT_LABEL = "[model-generated, validated by rule; not yet human-reviewed]"


def load_events(path: Path, end: datetime, hours: int = 24) -> list[dict]:
    start = end - timedelta(hours=hours)
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e.get("suppressed"):
            continue
        if not (start.isoformat() <= str(e.get("collected_at") or "") < end.isoformat()):
            continue
        out.append({"id": e.get("event_id") or e.get("id"), "source": e.get("source_name") or e.get("source") or "",
                    "source_id": e.get("source_id") or "", "title": e.get("raw_title") or e.get("title") or "",
                    "summary": e.get("raw_summary") or e.get("summary") or "", "url": e.get("url") or e.get("canonical_url") or "",
                    "collected_at": e.get("collected_at")})
    return out


def model_gate(events: list[dict], rights) -> tuple[list[dict], dict[str, int]]:
    """The scheduler's own rule for what a model may see, applied after the edition gate: full or headline only; headline loses its summary."""
    from core.security import public_agent_route as restrictions
    kept, counts = [], {"full": 0, "headline": 0, "withheld": 0}
    for e in events:
        try:
            use = restrictions.source_use(str(e.get("source") or ""), str(e.get("source_id") or ""), rights)
        except Exception:  # noqa: BLE001 - fail closed
            use = ""
        if use == "full":
            kept.append(e)
            counts["full"] += 1
        elif use == "headline":
            kept.append({**e, "summary": ""})
            counts["headline"] += 1
        else:
            counts["withheld"] += 1
    return kept, counts


def select(events: list[dict], items: int, rights, beyond_cap: int = 0) -> tuple[list[se.Candidate], dict]:
    domains = se.load_domains()
    edition_events, rights_counts = se.apply_rights(events, rights, set(domains.get("sources") or {}))
    cands = se.breadth_candidates(edition_events, set(), domains)
    for c in cands:
        se.assess(c, None, domains.get("dependencies"))
        c.routine = se.routine(c)
        c.tier = 1 if c.consequence else 2
    shown, held = se.order([c for c in cands if not c.routine])
    shown = shown[:items]
    # opt-in breadth test: the best held item of each domain the page does not carry, only if it meets the edition's own breadth bar
    extra: list[se.Candidate] = []
    seen = {c.domain for c in shown}
    for c in held if beyond_cap else []:
        if len(extra) < beyond_cap and c.domain not in seen and c.criteria >= se.BREADTH_MIN_CRITERIA:
            extra.append(c)
            seen.add(c.domain)
    on_page = shown
    if extra:
        shown = [*shown, *extra]
    return shown, {"beyond_cap": len(extra), "layers_missing_from_page": sum(1 for layer in se.LAYERS if not any(c.layer == layer for c in on_page)),
                   "events": len(events), "candidates": len(cands), "shown": len(shown) - len(extra), **{f"edition_{k}": v for k, v in rights_counts.items()}}


_REPLIES: list = [None]                                            # set by run(): local file of raw model replies, for offline re-validation
_TIMEOUT = [900]                                                   # per-call seconds; --timeout sets it


def call_model(model: str, prompt: str, schema: dict, max_tokens: int, stub, timeout: int | None = None) -> tuple[dict | None, dict]:
    if stub is not None:
        return stub(prompt, schema), {"latency_s": 0.0, "stub": True}
    from tools.intelligence import ai_task_eval as ev
    if ev.in_blackout():
        raise SystemExit("refused: inside a publication window (06:00-07:30, 17:00-18:30 Melbourne)")
    r = ev.call(model, prompt, timeout=timeout or _TIMEOUT[0], max_tokens=max_tokens, fmt=schema)
    if _REPLIES[0] is not None:                                    # reply text is local-only (file 600 in a 700 directory)
        fd = os.open(_REPLIES[0], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"model": model, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()[:16], "text": r["text"],
                                 "latency_s": r["latency_s"]}) + "\n")
    return cm.parse(r["text"]), {"latency_s": r["latency_s"], "output_tokens": r["output_tokens"], "error": r["error"]}


def _item(x) -> str:
    return str(x.get("text") or x.get("statement") or "") if isinstance(x, dict) else str(x)


def _render(syn: dict, findings: list[dict], judgements: list[dict], reviews: list[dict], rep: dict) -> list[str]:
    """Readable draft of every Synthesise section, each line carrying the ids it rests on."""
    dev = {f["id"]: f.get("development") for f in findings}
    out = [DRAFT_LABEL, f"Validators: code {rep['validators']['git_head'][:12]}, ai_tasks hash {rep['validators']['ai_tasks_sha256']}; model {rep['model']}", "",
           "ASSESSMENT"]
    out += [f"- {_item(b)} ({', '.join(b.get('basis') or []) if isinstance(b, dict) else ''})" for b in syn.get("bottom_line") or []]
    if syn.get("developments"):
        out += ["", "WHAT CHANGED AND WHY IT MATTERS"]
        out += [f"- {dev.get(d.get('finding'), d.get('finding'))} -- {d.get('why_it_matters')} ({d.get('finding')})" for d in syn["developments"]]
    if syn.get("connections"):
        out += ["", "CONNECTIONS AND DEPENDENCIES"]
        out += [f"- [{c.get('link')}] {c.get('statement')} ({', '.join(c.get('findings') or [])})" for c in syn["connections"]]
    if reviews:
        out += ["", "STANDING ASSESSMENTS AND INVESTIGATIONS: REVIEW AGAINST TODAY'S FINDINGS"]
        out += [f"- {r.get('id')}: {r.get('review')} -- {r.get('why') or ''} ({', '.join(r.get('basis') or [])})" for r in reviews]
    if judgements:
        out += ["", "NEW JUDGEMENTS (conditional, with the case against)"]
        for j in judgements:
            out += [f"- {j.get('assessment')} [{j.get('confidence')}] ({j['id']}; {', '.join(j.get('basis') or [])})",
                    f"    case against: {j.get('challenge')}", f"    would change if: {j.get('what_would_change')}"]
    if syn.get("emerging"):
        out += ["", "EMERGING"] + [f"- {e.get('statement')} [{e.get('confidence')}]" for e in syn["emerging"]]
    if syn.get("watch"):
        out += ["", "FORWARD WATCH"] + [f"- {w.get('indicator')} -- {w.get('why')} (by {w.get('by')})" for w in syn["watch"]]
    out += ["", "GAPS AND LIMITS"] + [f"- {g}" for g in syn.get("gaps") or []]
    if rep["stages"]["select"].get("beyond_cap"):
        out.append(f"- {rep['stages']['select']['beyond_cap']} item(s) were read beyond the edition's page cap, because the page carried no item "
                   "from their domain; the published rule would not have listed them.")
    out.append(f"- Selection: {rep['stages']['select']['shown']} candidates ranked, {rep['stages']['understand']['usable']} of "
               f"{rep['stages']['understand']['calls']} read items passed validation; the rest are not represented.")
    return out


def validator_revision() -> dict:
    """Which validators produced the verdicts: the git head of this checkout (if it is one) and a hash of the task validator files."""
    import subprocess
    digest = hashlib.sha256()
    for name in ("common", "understand", "reason", "synthesise"):
        digest.update((ROOT / "intelligence" / "ai_tasks" / f"{name}.py").read_bytes())
    try:
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=False).stdout.strip()
    except OSError:
        head = ""
    return {"git_head": head or "unavailable", "ai_tasks_sha256": digest.hexdigest()[:16]}


def run(events: list[dict], *, model: str, items: int, out: Path, rights, stub=None, as_of: date | None = None,
        standing: list[dict] | None = None, edition: str = "morning", beyond_cap: int = 0) -> dict:
    as_of = as_of or datetime.now(ZoneInfo("Australia/Melbourne")).date()
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(out, 0o700)
    _REPLIES[0] = out / "replies.jsonl"
    rep: dict = {"model": model, "validators": validator_revision(), "stages": {}}
    picked, rep["stages"]["select"] = select(events, items, rights, beyond_cap)
    # model gate after the edition gate: what a model may see
    gated, rep["stages"]["model_gate"] = model_gate([{"id": c.ref, "source": c.source, "title": c.title, "summary": c.summary,
                                                      "url": next(iter(c.urls), ""), "collected_at": c.collected_at} for c in picked], rights)
    allowed = {e["id"] for e in gated}
    by_id = {e["id"]: e for e in gated}
    findings, u_rows = [], []
    for n, c in enumerate([c for c in picked if c.ref in allowed], 1):
        e = by_id[c.ref]
        reports = [{"ref": "r1", "publisher": c.source, "kind": c.kind, "published": str(c.collected_at or "")[:10], "title": e["title"],
                    "summary": e["summary"]}]
        inp = understand.build(reports, [], domain={"name": c.domain, "why": (se.load_domains().get("domains") or {}).get(c.domain, "")})
        reply, meta = call_model(model, understand.prompt(inp), understand.schema(inp), 2000, stub)
        chk = understand.validate(cm.unmark(reply), inp) if reply else cm.Check(usable=False, violations=["no reply"])
        u_rows.append({"usable": chk.usable, "violations": len(chk.violations), **meta})
        if chk.usable and not (reply or {}).get("abstain"):
            findings.append({**cm.unmark(reply), "id": f"F{len(findings) + 1}"})
    rep["stages"]["understand"] = {"calls": len(u_rows), "usable": sum(r["usable"] for r in u_rows), "rows": u_rows}
    judgements: list[dict] = []
    reviews: list[dict] = []
    r_row = {"calls": 0, "usable": 0}
    if findings:
        rinp = reason.build(findings, standing or [], as_of=as_of, due_indicators=[], challenge=[])
        reply, meta = call_model(model, reason.prompt(rinp), reason.schema(rinp), 3000, stub)
        chk = reason.validate(cm.unmark(reply), rinp) if reply else cm.Check(usable=False, violations=["no reply"])
        r_row = {"calls": 1, "usable": int(chk.usable), "violations": len(chk.violations), **meta}
        if chk.usable:
            body = cm.unmark(reply)
            judgements = [{**j, "id": f"J{i}"} for i, j in enumerate(body.get("judgements") or [], 1)]
            reviews = body.get("standing_reviews") or []
    rep["stages"]["reason"] = {**r_row, "judgements": len(judgements)}
    s_row = {"calls": 0, "usable": 0}
    synthesis = None
    if findings:
        held = [{"id": h["id"], "assessment": h.get("assessment"), "confidence": h.get("confidence"), "indicators": h.get("indicators"),
                 "change": next((str(r.get("review") or "") for r in reviews if str(r.get("id")) == h["id"]), "")}
                for h in standing or []]
        sinp = synthesise.build(findings, [*judgements, *held], edition=edition, due_indicators=[], as_of=as_of.isoformat())
        reply, meta = call_model(model, synthesise.prompt(sinp), synthesise.schema(sinp), 3000, stub)
        chk = synthesise.validate(cm.unmark(reply), sinp) if reply else cm.Check(usable=False, violations=["no reply"])
        s_row = {"calls": 1, "usable": int(chk.usable), "violations": len(chk.violations), **meta}
        synthesis = cm.unmark(reply) if chk.usable else None
    rep["stages"]["synthesise"] = s_row
    # controlled publication: a local draft only, labelled; nothing is sent
    published = bool(synthesis)
    if published:
        lines = _render(synthesis, findings, judgements, reviews, rep)
        path = out / "publication-draft.txt"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    rep["published_draft"] = published
    rep["complete_journey"] = bool(findings) and bool(synthesis) and bool(r_row["usable"])
    (out / "run.json").write_text(json.dumps(rep), encoding="utf-8")
    os.chmod(out / "run.json", 0o600)
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--events", required=True)
    ap.add_argument("--end", required=True, help="ISO end of the 24 h window, e.g. 2026-12-05T00:00:00+00:00")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--items", type=int, default=3)
    ap.add_argument("--beyond-cap", type=int, default=0, help="also also read the N best held items from domains the page lacks, each meeting the edition's breadth bar (breadth test)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per model call (CPU-only qwen3:8b needs more for Reason and Synthesise)")
    ap.add_argument("--edition", default="morning", choices=["morning", "evening"])
    ap.add_argument("--standing", action="store_true", help="review the standing judgements and investigations in the register as of the window end")
    args = ap.parse_args(argv)
    from core.security import public_agent_route as restrictions
    try:
        rights = restrictions.source_rights()
    except Exception as exc:
        raise SystemExit(f"refused: publisher rights unreadable ({type(exc).__name__})") from exc
    events = load_events(Path(args.events), datetime.fromisoformat(args.end))
    _TIMEOUT[0] = max(60, min(args.timeout, 3600))
    end = datetime.fromisoformat(args.end)
    standing = [{"id": r["id"], "area": r.get("area"), "assessment": r.get("assessment"), "confidence": r.get("confidence"),
                 "indicators": r.get("indicators")} for r in se.load_records(end.date())] if args.standing else []
    rep = run(events, model=args.model, items=args.items, out=Path(args.out), rights=rights, standing=standing, edition=args.edition, beyond_cap=args.beyond_cap,
              as_of=end.date())
    print(json.dumps({k: v for k, v in rep.items() if k != "stages"} | {"stages": {k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in rep["stages"].items()}}))
    return 0 if rep["complete_journey"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
