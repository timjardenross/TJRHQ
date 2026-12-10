"""Claude-first batch exchange, manual mode (no network, no credentials, no model call).

  prepare   rights-gate, rank and cap exported items; write the paste file, the manifest and the items file (all mode 600, local only)
  validate  intake: check the pasted reply against the manifest, run the frozen evidence gate on every FACT, type everything else, write the
            report (local, mode 600), acknowledge the batch once, append batch metrics
  metrics   aggregate the metrics log: quality, throughput, subscription use

Item export contract (JSONL, one object per line, made by the VM side from permitted sources only): item_ref (opaque id, never a URL), source, published
(YYYY-MM-DD), title, text, rights, optional priority (number, higher first). Rights classes that may enter a batch: open_licence, synthetic.
Anything else, or a missing class, is excluded and counted. Output printed to the terminal is counts only; item text stays in the local files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from intelligence.evidence import batch as bt
from intelligence.evidence.model import RIGHTS_PERMITTED

INSTRUCTIONS = ROOT / "docs/transform/claude-batch-instructions.md"


def _w(path: Path, text: str) -> None:
    path.write_text(text)
    os.chmod(path, 0o600)


def _jsonl(path: str) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def prepare(a: argparse.Namespace) -> int:
    items = _jsonl(a.items)
    excluded: Counter = Counter()
    ok = []
    for it in items:
        if not str(it.get("item_ref", "")).strip() or not (str(it.get("text") or "").strip() or str(it.get("title") or "").strip()):
            excluded["missing_ref_or_text"] += 1
        elif it.get("rights") not in set(a.allow_class) & (set(RIGHTS_PERMITTED) | {"public_no_restriction"}):
            excluded["rights_class_not_permitted_or_missing"] += 1
        elif re.search(r"https?://", str(it.get("item_ref"))):
            excluded["item_ref_is_a_url"] += 1
        else:
            ok.append(it)
    ok.sort(key=lambda i: str(i["item_ref"]))                       # stable sorts compose: priority first, then newest, then ref
    ok.sort(key=lambda i: str(i.get("published", "")), reverse=True)
    ok.sort(key=lambda i: -float(i.get("priority") or 0))
    chosen, chars = [], 0
    for it in ok:
        size = len(str(it.get("title", ""))) + len(str(it.get("text", "")))
        if len(chosen) >= a.max_items or chars + size > a.max_chars:
            excluded["over_batch_cap"] += 1
            continue
        chosen.append(it)
        chars += size
    if not chosen:
        print(json.dumps({"prepared": False, "excluded": dict(excluded)}))
        return 2
    now = datetime.now(UTC)
    bid = f"b{now:%Y%m%dT%H%M}-{hashlib.sha256(''.join(sorted(str(i['item_ref']) for i in chosen)).encode()).hexdigest()[:6]}"
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    manifest = {"batch_id": bid, "created": now.isoformat(timespec="seconds"), "schema": bt.SCHEMA_VERSION, "prompt_version": bt.PROMPT_VERSION,
                "items": [{"item_ref": str(i["item_ref"]), "sha256": hashlib.sha256((str(i.get("title", "")) + str(i.get("text", ""))).encode()).hexdigest()[:16],
                           "rights": i["rights"], "source": i.get("source", ""), "published": i.get("published", "")} for i in chosen],
                "prior_ids": sorted(set(re.findall(r"\[([JWT]-[A-Za-z0-9]+)\]", Path(a.prior).read_text()))) if a.prior else [],
                "est_input_tokens": (chars + 120 * len(chosen) + len(INSTRUCTIONS.read_text())) // 4, "excluded": dict(excluded)}
    def block(i: dict) -> str:
        head = f"### {i['item_ref']} | {i.get('source', '')} | {i.get('published', '')}\nTITLE: {i.get('title', '')}\n"
        if i.get("link"):
            head += f"LINK: {i['link']}\n"
        if str(i.get("text", "")).strip():
            return head + f"TEXT: {i['text']}\n"
        return head + "HEADLINE ONLY: title, date and link only; do not infer or reconstruct article text.\n"
    body = "\n".join(block(i) for i in chosen)
    prior_block = (Path(a.prior).read_text() + "\n\n") if a.prior else ""
    instr = "\n".join(Path(x).read_text() for x in (a.instructions or [str(INSTRUCTIONS)])).replace("<<EDITION>>", a.edition or "")
    ctx = (Path(a.context).read_text() + "\n\n") if a.context else ""
    paste = instr.replace("<<BATCH_ID>>", bid) + "\n\n" + ctx + prior_block + f"## BATCH {bid}: {len(chosen)} items\n\n{body}"
    _w(out / f"{bid}.paste.md", paste)
    _w(out / f"{bid}.manifest.json", json.dumps(manifest, indent=1))
    _w(out / f"{bid}.items.jsonl", "\n".join(json.dumps(i) for i in chosen) + "\n")
    print(json.dumps({"prepared": True, "batch_id": bid, "items": len(chosen), "est_input_tokens": manifest["est_input_tokens"], "excluded": dict(excluded),
                      "paste_file": str(out / f"{bid}.paste.md")}))
    return 0


def _mapped(items: list[dict], treat_public: bool) -> list[dict]:
    """Optional, explicit policy step: items whose class is ``public_no_restriction`` (restriction-based pass under the Principal's 30 Nov rule) are
    verified as ``open_licence``-equivalent. Off by default: fail closed."""
    return [{**i, "rights": "open_licence"} if treat_public and i.get("rights") == "public_no_restriction" else i for i in items]


def _json_from(text: str) -> object:
    """Reply text -> JSON. Fence lines are dropped first, so a reply continued in a second message and pasted as one file parses as one object."""
    body = "\n".join(x for x in text.splitlines() if not x.strip().startswith("```"))
    return json.loads(body[body.index("{"): body.rindex("}") + 1])


def validate(a: argparse.Namespace) -> int:
    manifest = json.loads(Path(a.manifest).read_text())
    acks = Path(a.acks)
    if acks.exists() and any(json.loads(x)["batch_id"] == manifest["batch_id"] for x in acks.read_text().splitlines() if x.strip()):
        print(json.dumps({"validated": False, "reason": "batch already acknowledged (duplicate prevention)"}))
        return 4
    items = _jsonl(a.items)
    raw = Path(a.result).read_text()
    try:
        result = _json_from(raw)
    except (ValueError, json.JSONDecodeError):
        result = None
    rep = bt.validate_result(result, manifest, bt.records_from_items(_mapped(items, a.treat_public_as_permitted)))
    changed = [i["item_ref"] for i in manifest["items"] if next((x for x in items if str(x["item_ref"]) == i["item_ref"]), None) is None]
    if changed:
        rep.errors.append("manifest items missing from the items file")
        rep.blocking = True
    c = rep.counts
    facts = c["fact_fact"] + c["fact_unverified"] + c["fact_rejected"]
    summary = {"batch_id": manifest["batch_id"], "validated": not rep.blocking, "blocking_errors": rep.blocking, "errors": len(rep.errors),
               "items": len(manifest["items"]), "reply_chars": len(raw), "facts": facts, "facts_accepted": c["fact_fact"], "facts_unverified": c["fact_unverified"],
               "facts_rejected": c["fact_rejected"], "fact_accept_rate": round(c["fact_fact"] / facts, 3) if facts else None,
               "stage_items": c["stage_items"], "cite_verified_evidence": c["cite_verified_evidence"], "cite_no_verified_evidence": c["cite_no_verified_evidence"],
               "facts_among_stage_items": c["facts_among_stage_items"], "unresolved": len(rep.unresolved), "items_not_returned": c["items_not_returned"],
               "relevance": {k: v for k, v in c.items() if k.startswith("relevance_")}, "minutes": a.minutes, "usage_note": a.usage_note,
               "validated_at": datetime.now(UTC).isoformat(timespec="seconds")}
    detail = {**summary, "error_list": rep.errors, "unresolved_list": rep.unresolved,
              "accepted_evidence": {ref: vf.evidence_for_next_stage() for ref, vf in rep.verdicts.items()},
              "stage_items": [{"kind": s.kind.value, "field": s.field, "text": s.text, "basis": list(s.basis), "cites_verified_evidence": s.cites_verified_evidence,
                               "uncited": list(s.uncited)} for s in rep.stage_items]}
    _w(Path(a.report), json.dumps(detail, indent=1))
    if not rep.blocking:
        with acks.open("a") as fh:
            fh.write(json.dumps({"batch_id": manifest["batch_id"], "acked_at": summary["validated_at"], "report": a.report}) + "\n")
        with Path(a.metrics).open("a") as fh:
            fh.write(json.dumps(summary) + "\n")
        for p in (acks, Path(a.metrics)):
            os.chmod(p, 0o600)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("usage_note",)}))
    return 0 if not rep.blocking else 3


def render(a: argparse.Namespace) -> int:
    manifest = json.loads(Path(a.manifest).read_text())
    items_list = _jsonl(a.items)
    items = {str(i["item_ref"]): i for i in items_list}
    raw = Path(a.result).read_text()
    result = _json_from(raw)
    rep = bt.validate_result(result, manifest, bt.records_from_items(_mapped(items_list, a.treat_public_as_permitted)))
    if rep.blocking:
        print(json.dumps({"rendered": False, "errors": len(rep.errors)}))
        return 3
    _w(Path(a.out), bt.render_candidate(rep, manifest, items, result, links=not a.no_links))
    brief = Path(a.out.replace(".candidate.md", ".brief.md") if a.out.endswith(".candidate.md") else a.out + ".brief.md")
    _w(brief, bt.render_brief(rep, manifest, items, result, links=not a.no_links))
    print(json.dumps({"rendered": True, "brief_file": str(brief), "candidate_file": a.out, "chars": Path(a.out).stat().st_size}))
    return 0


def prior(a: argparse.Namespace) -> int:
    """Build the PRIOR INTELLIGENCE block for the next batch from reviewed reports. Only generated judgements that cite gate-accepted evidence, watch items and synthesis threads
    go in; coverage remarks about the product are left out. A report enters only when the reviewer names it with --reviewed."""
    lines = ["## PRIOR INTELLIGENCE (reviewed generated assessments from earlier batches; not evidence; test against this batch)"]
    for path in a.reviewed:
        d = json.loads(Path(path).read_text())
        for s in d["stage_items"]:
            f, t = s["field"], s["text"]
            if re.search(r"this product|this collection|coverage of", t, re.IGNORECASE):
                continue
            if f.endswith(".assessment") and s["cites_verified_evidence"]:
                lines.append(f"- JUDGEMENT (from {d['batch_id']}): {t}")
            elif f.startswith("watch["):
                lines.append(f"- FORWARD INDICATOR (from {d['batch_id']}): {t}")
            elif f.startswith("synthesis.threads["):
                lines.append(f"- THREAD (from {d['batch_id']}): {t}")
    _w(Path(a.out), "\n".join(lines) + "\n")
    print(json.dumps({"prior_lines": len(lines) - 1, "out": a.out}))
    return 0


def number_prior(a: argparse.Namespace) -> int:
    """Give each line of a reviewed prior block a stable id (J-<tag>n judgements, W-<tag>n indicators, T-<tag>n threads) so the next batch can answer item by item."""
    out, cnt = [], Counter()
    for line in Path(a.block).read_text().splitlines():
        m = re.match(r"- (JUDGEMENT|FORWARD INDICATOR|THREAD)\b", line)
        if m and not re.match(r"- \[", line):
            k = {"JUDGEMENT": "J", "FORWARD INDICATOR": "W", "THREAD": "T"}[m.group(1)]
            cnt[k] += 1
            line = f"- [{k}-{a.tag}{cnt[k]}] " + line[2:]
        out.append(line)
    _w(Path(a.out), "\n".join(out) + "\n")
    print(json.dumps({"numbered": dict(cnt), "out": a.out}))
    return 0


_PRIOR_LINE = re.compile(r"^- \[([JWT]-[A-Za-z0-9]+)\] (JUDGEMENT|FORWARD INDICATOR|THREAD)\b(.*)$")
_KEEP = {"J": {"strengthened", "weakened", "unchanged", "unresolved"}, "W": {"pending", "changed"}, "T": {"continuing", "changed"}}


def roll_prior(a: argparse.Namespace) -> int:
    """Carry the cumulative chain forward after a REVIEWED edition: prior items the edition did not close keep their ids (marked with the latest outcome), closed ones drop,
    new judgements, indicators and threads from the validated report get fresh ids under the new tag. --drop removes anything the reviewer rejects. Unanswered prior items are kept and
    marked as such. Output is a numbered PRIOR INTELLIGENCE block for the next batch."""
    reply = _json_from(Path(a.result).read_text())
    report = json.loads(Path(a.report).read_text())
    syn = reply.get("synthesis") or {}
    outcome = {c["prior_id"]: c["change"] for c in syn.get("judgement_changes") or [] if isinstance(c, dict) and c.get("prior_id")}
    outcome |= {u["prior_id"]: u["status"] for u in reply.get("indicator_updates") or [] if isinstance(u, dict) and u.get("prior_id")}
    outcome |= {t["id"]: t["status"] for t in syn.get("threads") or [] if isinstance(t, dict) and t.get("id")}
    dropped = set(a.drop or [])
    out = ["## PRIOR INTELLIGENCE (reviewed generated assessments from earlier editions; not evidence; test against this batch)"]
    kept = closed = 0
    for line in Path(a.previous).read_text().splitlines():
        m = _PRIOR_LINE.match(line)
        if not m:
            continue
        pid = m.group(1)
        state = outcome.get(pid)
        if pid in dropped or (state is not None and state not in _KEEP[pid[0]]):
            closed += 1
            continue
        kept += 1
        out.append(line + (f" (latest test: {state})" if state else " (not tested in the latest edition)"))
    cnt: Counter = Counter()
    new = []
    for st in report.get("stage_items", []):
        f, t = st["field"], st["text"]
        if re.search(r"this product|this collection|coverage of", t, re.IGNORECASE):
            continue
        if f.endswith(".assessment") and st["cites_verified_evidence"]:
            k, lab = "J", "JUDGEMENT"
        elif f.startswith("watch["):
            k, lab = "W", "FORWARD INDICATOR"
        elif f.startswith("synthesis.threads["):
            k, lab = "T", "THREAD"
        else:
            continue
        cnt[k] += 1
        new.append(f"- [{k}-{a.tag}{cnt[k]}] {lab} (from {report['batch_id']}): {t}")
    out += new
    _w(Path(a.out), "\n".join(out) + "\n")
    print(json.dumps({"kept": kept, "closed": closed, "new": dict(cnt), "out": a.out}))
    return 0


def build_context(a: argparse.Namespace) -> int:
    """Context block for an editorial batch: the standing priorities from config, then each assessed-intelligence file under its own heading. Edition files are cut at their rule
    (supporting material stays out), so only the generated narrative is passed on, labelled as not evidence."""
    cfg = json.loads(Path(a.priorities).read_text())
    reqs = next(v for v in cfg.values() if isinstance(v, list) and v and isinstance(v[0], dict) and "question" in v[0])
    out = ["## STANDING PRIORITIES (the questions the Principal's intelligence serves)"] + [f"- {r['id']} (priority {r['priority']}): {r['question']}" for r in reqs]
    out += ["", "## ASSESSED INTELLIGENCE (generated by an analyst model from the same cleared material: NOT evidence; for continuity only)"]
    for spec in a.assessed:
        label, _, path = spec.partition("=")
        text = Path(path).read_text()
        for cut in ("\n---\n## Evidence and validation", "# Supporting material"):
            text = text.split(cut)[0]
        out += [f"### {label}", text.strip(), ""]
    _w(Path(a.out), "\n".join(out) + "\n")
    print(json.dumps({"priorities": len(reqs), "assessed_files": len(a.assessed), "chars": sum(len(x) for x in out), "out": a.out}))
    return 0


def process(a: argparse.Namespace) -> int:
    """One command for the daily run: validate (ack, metrics) then render the candidate edition next to the report."""
    base = Path(a.result)
    a.report, a.out = str(base.with_suffix(".report.json")), str(base.with_suffix(".candidate.md"))
    rc = validate(a)
    return rc if rc else render(a)


def edition(a: argparse.Namespace) -> int:
    """Editorial run: validate (ack, metrics) then write the one-document reading edition next to the reply file."""
    from intelligence.evidence import edition as ed

    base = Path(a.result)
    a.report = str(base.with_suffix(".report.json"))
    rc = validate(a)
    if rc:
        return rc
    manifest = json.loads(Path(a.manifest).read_text())
    items_list = _jsonl(a.items)
    items = {str(i["item_ref"]): i for i in items_list}
    result = _json_from(base.read_text())
    e = ed.validate_edition(result, manifest, bt.records_from_items(_mapped(items_list, a.treat_public_as_permitted)))
    out = base.with_suffix(".edition.md")
    _w(out, ed.render_edition(e, manifest, items, result, links=not a.no_links))
    print(json.dumps({"edition_file": str(out), "words": e.words, "paragraphs": len(e.paras), "flagged": sum(bool(p.flag) for p in e.paras), "id_leaks": e.id_leaks,
                      "problems": len(e.problems)}))
    return 0


def metrics(a: argparse.Namespace) -> int:
    rows = _jsonl(a.metrics)
    n = len(rows)
    if not n:
        print(json.dumps({"batches": 0}))
        return 0
    facts = sum(r["facts"] for r in rows)
    mins = [r["minutes"] for r in rows if r.get("minutes") is not None]
    stage = sum(r["stage_items"] for r in rows)
    print(json.dumps({"batches": n, "items": sum(r["items"] for r in rows), "facts": facts, "fact_accept_rate": round(sum(r["facts_accepted"] for r in rows) / facts, 3) if facts else None,
                      "stage_items": stage, "share_citing_verified_evidence": round(sum(r["cite_verified_evidence"] for r in rows) / stage, 3) if stage else None,
                      "mean_minutes_per_batch": round(sum(mins) / len(mins), 1) if mins else None,
                      "items_per_hour": round(sum(r["items"] for r in rows if r.get("minutes")) / (sum(mins) / 60), 1) if mins and sum(mins) else None,
                      "mean_est_reply_chars": round(sum(r["reply_chars"] for r in rows) / n), "blocking_batches": sum(bool(r["blocking_errors"]) for r in rows),
                      "usage_notes": [r["usage_note"] for r in rows if r.get("usage_note")][-5:]}, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--items", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--instructions", nargs="+", default=None, help="instruction files to concatenate (default: the batch instructions)")
    p.add_argument("--edition", default=None, help="morning or evening, for the editorial instructions")
    p.add_argument("--context", default=None, help="extra context block (standing priorities, assessed intelligence) placed before the prior block")
    p.add_argument("--prior", default=None, help="PRIOR INTELLIGENCE block file made by the prior subcommand")
    p.add_argument("--max-items", type=int, default=40)
    p.add_argument("--max-chars", type=int, default=60000)
    p.add_argument("--allow-class", nargs="+", default=["open_licence", "synthetic"],
                   help="rights classes allowed into a batch; add public_no_restriction only on the Captain's confirmation")
    p.set_defaults(f=prepare)
    p = sub.add_parser("validate")
    for k in ("manifest", "items", "result", "report", "acks", "metrics"):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--treat-public-as-permitted", action="store_true", help="verify public_no_restriction items as open_licence-equivalent (needs the Captain's confirmation)")
    p.add_argument("--minutes", type=float, default=None, help="wall minutes the Principal spent on the batch")
    p.add_argument("--usage-note", default="", help="Claude Max usage reading, free text (for example '12% of the session limit')")
    p.set_defaults(f=validate)
    p = sub.add_parser("render")
    for k in ("manifest", "items", "result", "out"):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--treat-public-as-permitted", action="store_true")
    p.add_argument("--no-links", action="store_true", help="omit item links from the candidate (use for any copy that leaves the VM)")
    p.set_defaults(f=render)
    p = sub.add_parser("prior", help="build the prior-intelligence block from reviewed report files")
    p.add_argument("--reviewed", nargs="+", required=True, help="report json files a human reviewer has cleared")
    p.add_argument("--out", required=True)
    p.set_defaults(f=prior)
    p = sub.add_parser("number-prior", help="add stable ids to a reviewed prior block")
    p.add_argument("--block", required=True)
    p.add_argument("--tag", required=True, help="short batch tag, for example A")
    p.add_argument("--out", required=True)
    p.set_defaults(f=number_prior)
    p = sub.add_parser("roll-prior", help="carry the reviewed cumulative chain forward after an edition (keep open items, drop closed, add new)")
    for k in ("previous", "result", "report", "out"):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--tag", required=True, help="tag for new ids, for example B")
    p.add_argument("--drop", nargs="*", default=None, help="prior ids a reviewer rejects")
    p.set_defaults(f=roll_prior)
    p = sub.add_parser("context", help="build the editorial context block: standing priorities plus assessed-intelligence files")
    p.add_argument("--priorities", default=str(ROOT / "config/intelligence_requirements.json"))
    p.add_argument("--assessed", nargs="+", required=True, help="LABEL=path pairs (earlier edition or assessment files)")
    p.add_argument("--out", required=True)
    p.set_defaults(f=build_context)
    p = sub.add_parser("process", help="validate then render in one step; report and candidate are written beside the result file")
    for k in ("manifest", "items", "result", "acks", "metrics"):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--treat-public-as-permitted", action="store_true")
    p.add_argument("--minutes", type=float, default=None)
    p.add_argument("--usage-note", default="")
    p.add_argument("--no-links", action="store_true")
    p.set_defaults(f=process)
    p = sub.add_parser("edition", help="editorial run: validate, ack, then render the one-document reading edition")
    for k in ("manifest", "items", "result", "acks", "metrics"):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--treat-public-as-permitted", action="store_true")
    p.add_argument("--minutes", type=float, default=None)
    p.add_argument("--usage-note", default="")
    p.add_argument("--no-links", action="store_true")
    p.set_defaults(f=edition)
    p = sub.add_parser("metrics")
    p.add_argument("--metrics", required=True)
    p.set_defaults(f=metrics)
    a = ap.parse_args()
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
