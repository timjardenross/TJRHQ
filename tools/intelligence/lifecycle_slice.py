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


def select(events: list[dict], items: int, rights) -> tuple[list[se.Candidate], dict]:
    domains = se.load_domains()
    edition_events, rights_counts = se.apply_rights(events, rights, set(domains.get("sources") or {}))
    cands = se.breadth_candidates(edition_events, set(), domains)
    for c in cands:
        se.assess(c, None, domains.get("dependencies"))
        c.routine = se.routine(c)
        c.tier = 1 if c.consequence else 2
    shown, _held = se.order([c for c in cands if not c.routine])
    return shown[:items], {"events": len(events), "candidates": len(cands), "shown": len(shown), **{f"edition_{k}": v for k, v in rights_counts.items()}}


def call_model(model: str, prompt: str, schema: dict, max_tokens: int, stub, timeout: int = 900) -> tuple[dict | None, dict]:
    if stub is not None:
        return stub(prompt, schema), {"latency_s": 0.0, "stub": True}
    from tools.intelligence import ai_task_eval as ev
    if ev.in_blackout():
        raise SystemExit("refused: inside a publication window (06:00-07:30, 17:00-18:30 Melbourne)")
    r = ev.call(model, prompt, timeout=timeout, max_tokens=max_tokens, fmt=schema)
    return cm.parse(r["text"]), {"latency_s": r["latency_s"], "output_tokens": r["output_tokens"], "error": r["error"]}


def run(events: list[dict], *, model: str, items: int, out: Path, rights, stub=None, as_of: date | None = None) -> dict:
    as_of = as_of or datetime.now(ZoneInfo("Australia/Melbourne")).date()
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(out, 0o700)
    rep: dict = {"model": model, "stages": {}}
    picked, rep["stages"]["select"] = select(events, items, rights)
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
    r_row = {"calls": 0, "usable": 0}
    if findings:
        rinp = reason.build(findings, [], as_of=as_of, due_indicators=[], challenge=[])
        reply, meta = call_model(model, reason.prompt(rinp), reason.schema(rinp), 3000, stub)
        chk = reason.validate(cm.unmark(reply), rinp) if reply else cm.Check(usable=False, violations=["no reply"])
        r_row = {"calls": 1, "usable": int(chk.usable), "violations": len(chk.violations), **meta}
        if chk.usable:
            judgements = [{**j, "id": f"J{i}"} for i, j in enumerate((cm.unmark(reply)).get("judgements") or [], 1)]
    rep["stages"]["reason"] = {**r_row, "judgements": len(judgements)}
    s_row = {"calls": 0, "usable": 0}
    synthesis = None
    if findings:
        sinp = synthesise.build(findings, judgements, edition="morning", due_indicators=[])
        reply, meta = call_model(model, synthesise.prompt(sinp), synthesise.schema(sinp), 3000, stub)
        chk = synthesise.validate(cm.unmark(reply), sinp) if reply else cm.Check(usable=False, violations=["no reply"])
        s_row = {"calls": 1, "usable": int(chk.usable), "violations": len(chk.violations), **meta}
        synthesis = cm.unmark(reply) if chk.usable else None
    rep["stages"]["synthesise"] = s_row
    # controlled publication: a local draft only, labelled; nothing is sent
    published = bool(synthesis)
    if published:
        lines = ["ASSESSMENT " + DRAFT_LABEL, ""]
        for b in synthesis.get("bottom_line") or []:
            text = b.get("text") if isinstance(b, dict) else str(b)
            basis = ",".join((b.get("basis") or []) if isinstance(b, dict) else [])
            lines.append(f"- {text} ({basis})")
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
    args = ap.parse_args(argv)
    from core.security import public_agent_route as restrictions
    try:
        rights = restrictions.source_rights()
    except Exception as exc:
        raise SystemExit(f"refused: publisher rights unreadable ({type(exc).__name__})") from exc
    events = load_events(Path(args.events), datetime.fromisoformat(args.end))
    rep = run(events, model=args.model, items=args.items, out=Path(args.out), rights=rights)
    print(json.dumps({k: v for k, v in rep.items() if k != "stages"} | {"stages": {k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in rep["stages"].items()}}))
    return 0 if rep["complete_journey"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
