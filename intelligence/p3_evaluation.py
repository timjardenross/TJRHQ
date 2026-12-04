"""Evaluation that runs throughout Priority 3 (WP3.6). No new store: everything is appended to the existing judgements register
(``judgements.Register``), improvement proposals use the existing opportunity format, and nothing is ever applied automatically.

  miss log      the existing ``judgements miss`` record; ``misses`` lists the two seed entries and ``misses --write`` records them
  reject sample about ten rejected or suppressed items a week, offered for OPTIONAL rating. Silence records nothing and means nothing
  claim audit   up to twenty judgement claims a month, each with its cited sources, for a supported / not supported check
  proposals     the HQ Evolution opportunity record, in its own file beside the register so no remediation engine reads it; a rejected
                proposal is kept with its reason
  drop rule     a sample or audit offered for two months with no response is no longer offered

The automatic offers (``weekly_offer``, ``monthly_audit_offer``) are off unless PDB_P3_EVALUATION is set. The command line records only
what a person types. Rating capture for a chat surface: ``record_rating(week, number, rating)``.

CLI:  python -m intelligence.p3_evaluation misses [--write]
      python -m intelligence.p3_evaluation sample [--record]
      python -m intelligence.p3_evaluation rate <week> <number> wanted|not_needed [--note TEXT]
      python -m intelligence.p3_evaluation audit [--record]
      python -m intelligence.p3_evaluation check <month> <claim_id> supported|partly|not_supported|unavailable [--note TEXT]
      python -m intelligence.p3_evaluation propose --title T --cause C --evidence E --change X
      python -m intelligence.p3_evaluation proposals [--all]
      python -m intelligence.p3_evaluation accept <proposal_id>      (records the answer; nothing is applied)
      python -m intelligence.p3_evaluation reject <proposal_id> --reason TEXT
      python -m intelligence.p3_evaluation status

From XO, pull only (flag set; nothing is ever sent unasked): ``/sample``, ``/sample <number> wanted|not_needed [note]``, ``/audit``,
``/audit <claim_id> supported|partly|not_supported|unavailable [note]``, ``/improvements [all]``,
``/improvements <id> accept`` and ``/improvements <id> reject <reason>``.

A miss is recorded on the host with the existing command:
      python -m intelligence.judgements miss "WHAT HAPPENED" --materiality LEVEL --consequence TEXT --cause TEXT
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import shlex
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from intelligence import collection_permissions as permissions
from intelligence import judgements as jd

log = logging.getLogger("p3_evaluation")

FLAG = "PDB_P3_EVALUATION"
SAMPLE_SIZE = 10
AUDIT_SIZE = 20
DROP_AFTER_DAYS = 60
RATINGS = ("wanted", "not_needed")
VERDICTS = ("supported", "partly", "not_supported", "unavailable")
MEASURES = {"reject_sample": ("sample_offer", "sample_rating"), "claim_audit": ("claim_offer", "claim_check")}

# Seed entries for the one miss log, in our own words. They are written only by ``misses --write``, at activation.
SEED_MISSES = (
    {"text": "4 Dec 2026: major incident in AEMO API systems on 3 Dec, collected 09:34 AEDT after the morning brief; in neither the midday "
             "nor the evening product",
     "materiality": "material",
     "consequence": "A reported major incident at the energy market operator was not put to the reader; operational effect not established",
     "cause": "Partly established. Midday check requires rank_score 50 (item about 20). Replay of held data: evidence layer rates it low "
              "materiality with no stated impact. Evening selection path still to be traced"},
    {"text": "4 Dec 2026: cyber attack on the French bank BRED (customer data, transactions), collected 09:20 AEDT after the morning brief; "
             "in neither the midday nor the evening product",
     "materiality": "material",
     "consequence": "A reported attack on a bank with data exposure and disrupted transactions was not put to the reader",
     "cause": "Partly established. Midday check requires rank_score 50 (item about 16). Replay of held data: high materiality, impact "
              "stated, one publisher, priority REFERENCE, which no section shows. Evening selection path still to be traced"},
)


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


# ── miss log (the existing command) ───────────────────────────────────────────

def miss_commands() -> list[str]:
    return [shlex.join(["python", "-m", "intelligence.judgements", "miss", m["text"], "--materiality", m["materiality"],
                        "--consequence", m["consequence"], "--cause", m["cause"]]) for m in SEED_MISSES]


def record_seed_misses(register: jd.Register | None = None) -> int:
    """Append the seed entries not already logged. Returns how many were written."""
    register = register or jd.Register()
    held = {r.get("text") for r in register.records() if r.get("type") == "miss"}
    new = [{"type": "miss", **m} for m in SEED_MISSES if m["text"] not in held]
    if new:
        register.append(new)
    return len(new)


# ── the drop rule ─────────────────────────────────────────────────────────────

def _at(record: dict) -> datetime:
    try:
        at = datetime.fromisoformat(str(record.get("at")))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def measure_active(records: list[dict], name: str, now: datetime) -> bool:
    """False once a measure has been on offer for two months and nothing was done with it in the last two. Says nothing about the items."""
    offer, use = MEASURES[name]
    cutoff = now - timedelta(days=DROP_AFTER_DAYS)
    offered = [_at(r) for r in records if r.get("type") == offer]
    if not offered or min(offered) > cutoff:
        return True
    return any(r.get("type") == use and _at(r) > cutoff for r in records)


# ── weekly sample of rejected or suppressed items ─────────────────────────────

def week_key(now: datetime) -> str:
    year, week, _ = now.astimezone(jd.TZ).isocalendar()
    return f"{year}-W{week:02d}"


def _reason(row: dict) -> str:
    if row.get("suppressed"):
        return "suppressed: " + (str(row.get("suppression_reason") or "no reason stored").split(":")[0].split("(")[0].strip()[:60])
    return f"not briefed: {row.get('disposition') or 'no disposition'}"


def _source_name(row: dict) -> str:
    return str((row.get("intelligence_source_registry") or {}).get("source_name") or row.get("source_name") or "")


def pick_sample(rows: list[dict], week: str, *, size: int = SAMPLE_SIZE) -> list[dict]:
    """Pure. Rejected or suppressed rows, taken in turn from each reason so one loud reason cannot fill the sample. The order within a
    reason is a hash of the week and the id: repeatable, and not chosen by any score."""
    def order(value: str) -> str:
        return hashlib.sha256(f"{week}|{value}".encode()).hexdigest()

    groups: dict[str, list[dict]] = {}
    for row in rows:
        if permissions.excluded_publisher(_source_name(row), row.get("source_id"), row.get("canonical_url")):
            continue
        if (row.get("suppressed") or row.get("disposition") in ("SUPPRESS", "REFERENCE", "WATCH")) and row.get("raw_title") and not row.get("brief_id"):
            groups.setdefault(_reason(row), []).append(row)
    for members in groups.values():
        members.sort(key=lambda r: order(str(r.get("event_id"))))
    out, titles = [], set()
    reasons = sorted(groups, key=order)
    while reasons and len(out) < size:
        for reason in list(reasons):
            if not groups[reason]:
                reasons.remove(reason)
                continue
            row = groups[reason].pop(0)
            title = " ".join(str(row["raw_title"]).split())
            if title.casefold() in titles or len(out) >= size:
                continue
            titles.add(title.casefold())
            out.append({"n": len(out) + 1, "event_id": str(row.get("event_id")), "title": title[:200], "source": _source_name(row), "reason": reason})
    return out


def load_sample_rows(sb_get, *, now: datetime | None = None) -> list[dict]:
    """The last seven days' rejected or suppressed rows (newest 5,000), headline and reason only, source permissions applied."""
    from intelligence import paged_read

    since = ((now or datetime.now(timezone.utc)) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = paged_read.read_all(
        sb_get, "intelligence_events",
        f"collected_at=gte.{since}&or=(suppressed.eq.true,disposition.in.(SUPPRESS,REFERENCE,WATCH))"
        "&select=event_id,source_id,raw_title,canonical_url,suppressed,suppression_reason,disposition,brief_id,collected_at,intelligence_source_registry(source_name)",
        id_col="event_id", max_rows=5000)
    return list(permissions.mask_rows(rows))


def sample_lines(week: str, items: list[dict]) -> list[str]:
    items = [i for i in items if not permissions.excluded_record(i)]
    if not items:
        return []
    return ([f"Rejected or suppressed items, week {week}. Rating is optional; no reply means nothing."]
            + [f"{i['n']}. {i['title']} ({i['source']}) [{i['reason']}]" for i in items]
            + [f"To rate one: {week} <number> wanted | not_needed"])


def _offer(records: list[dict], week: str) -> dict | None:
    return next((r for r in records if r.get("type") == "sample_offer" and r.get("week") == week), None)


def weekly_offer(rows, *, register: jd.Register | None = None, now: datetime | None = None, env: dict | None = None) -> list[str]:
    """Lines to offer once a week, and the record of what was offered. [] when off, already offered, dropped as unused, or empty.
    ``rows``: ``load_sample_rows`` output or a function returning it."""
    if not enabled(env):
        return []
    now = now or datetime.now(timezone.utc)
    register = register or jd.Register()
    records, week = register.records(), week_key(now)
    if _offer(records, week) or not measure_active(records, "reject_sample", now):
        return []
    items = pick_sample(rows() if callable(rows) else rows, week)
    if items:
        register.append([{"type": "sample_offer", "week": week, "items": items}])
    return sample_lines(week, items)


def record_rating(week: str, number: int, rating: str, *, note: str = "", register: jd.Register | None = None) -> dict:
    """The capture point for any rating surface. Only an offered item can be rated; a later rating of the same item replaces it."""
    register = register or jd.Register()
    if rating not in RATINGS:
        raise ValueError(f"rating must be one of {RATINGS}")
    offer = _offer(register.records(), week)
    item = next((i for i in (offer or {}).get("items", []) if i["n"] == int(number)), None)
    if not item:
        raise ValueError(f"no item {number} was offered for week {week}")
    record = {"type": "sample_rating", "week": week, "n": item["n"], "event_id": item["event_id"], "rating": rating, "note": note[:300]}
    register.append([record])
    return record


def sample_summary(records: list[dict]) -> dict:
    """Counts of what was actually rated. Unrated items are counted as offered and nothing else."""
    offered = {(r["week"], i["n"]): i for r in records if r.get("type") == "sample_offer" for i in r.get("items", [])}
    rated = {(r["week"], r["n"]): r["rating"] for r in records if r.get("type") == "sample_rating"}
    by_reason: dict[str, dict[str, int]] = {}
    for key, rating in rated.items():
        if key in offered:
            by_reason.setdefault(offered[key]["reason"], dict.fromkeys(RATINGS, 0))[rating] += 1
    return {"offered": len(offered), "rated": len(rated), "by_reason": by_reason}


# ── monthly claim-to-source audit ─────────────────────────────────────────────

def month_key(now: datetime) -> str:
    return now.astimezone(jd.TZ).strftime("%Y-%m")


def pick_claims(records: list[dict], month: str, *, size: int = AUDIT_SIZE) -> list[dict]:
    """Pure. A repeatable sample of the facts stated by the register's judgements, each with the sources it cites."""
    claims: dict[str, dict] = {}
    for j in (r for r in records if r.get("type") == "judgement"):
        evidence = {e.get("ref") or e.get("event_id"): e for e in j.get("evidence", [])}
        for fact in j.get("facts", []):
            claim_id = "C-" + hashlib.sha256(f"{j.get('id')}|{fact.get('text')}".encode()).hexdigest()[:10]
            claims[claim_id] = {"claim_id": claim_id, "judgement": j.get("id"), "text": fact.get("text"),
                                "sources": [{"source": evidence[x].get("source"), "url": evidence[x].get("url")}
                                            for x in fact.get("refs", []) if x in evidence]}
    claims = {k: c for k, c in claims.items() if not permissions.excluded_record(c)}
    return sorted(claims.values(), key=lambda c: hashlib.sha256(f"{month}|{c['claim_id']}".encode()).hexdigest())[:size]


def monthly_audit_offer(*, register: jd.Register | None = None, now: datetime | None = None, env: dict | None = None) -> list[dict]:
    if not enabled(env):
        return []
    now = now or datetime.now(timezone.utc)
    register = register or jd.Register()
    records, month = register.records(), month_key(now)
    if any(r.get("type") == "claim_offer" and r.get("month") == month for r in records) or not measure_active(records, "claim_audit", now):
        return []
    claims = pick_claims(records, month)
    if claims:
        register.append([{"type": "claim_offer", "month": month, "claim_ids": [c["claim_id"] for c in claims]}])
    return claims


def record_claim_check(month: str, claim_id: str, verdict: str, *, note: str = "", register: jd.Register | None = None) -> None:
    register = register or jd.Register()
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    if claim_id not in {c["claim_id"] for c in pick_claims(register.records(), month, size=10_000)}:
        raise ValueError(f"unknown claim: {claim_id}")
    register.append([{"type": "claim_check", "month": month, "claim_id": claim_id, "verdict": verdict, "note": note[:300]}])


# ── improvement proposals (existing opportunity format; never applied here or by any engine) ──

def _proposals(root: str | os.PathLike | None = None):
    engine = str(Path(__file__).resolve().parent.parent / "scripts" / "self_improvement")
    if engine not in sys.path:
        sys.path.append(engine)                          # opportunity_store imports its sibling ``lifecycle`` by bare name
    from opportunity_store import OpportunityStore

    return OpportunityStore(Path(root) if root else jd.Register().dir / "proposals")


def propose(title: str, cause: str, evidence: str, change: str, *, root: str | os.PathLike | None = None) -> str:
    """A proposal put to the principal. It states the weakness, its cause and evidence, and the change suggested."""
    opportunity = _proposals(root).create_new(
        title=title, change_class="product_improvement", discovery_source="internal", lifecycle_state="proposed", summary=change,
        why_relevant=cause, investigation={"cause": cause, "evidence": evidence}, automation_eligibility="needs_signoff")
    return opportunity.opportunity_id


def reject(proposal_id: str, reason: str, *, root: str | os.PathLike | None = None) -> bool:
    return _proposals(root).update(proposal_id, lifecycle_state="rejected", rejection_reason=reason) is not None


def decide_proposal(proposal_id: str, decision: str, *, reason: str = "", root: str | os.PathLike | None = None) -> None:
    """The owner's answer to a waiting proposal. It records the answer and nothing else: no change is made by accepting."""
    if decision not in ("accept", "reject"):
        raise ValueError("decision is accept or reject")
    held = _proposals(root).get(proposal_id)
    if not held or held.get("lifecycle_state") != "to_decide":
        raise ValueError(f"no proposal waiting by that id: {proposal_id}")
    if decision == "accept":
        _proposals(root).update(proposal_id, lifecycle_state="approved")
    elif not reason.strip():
        raise ValueError("a rejection is kept with its reason: give one")
    else:
        reject(proposal_id, reason.strip()[:300], root=root)


def proposal_lines(*, every: bool = False, root: str | os.PathLike | None = None) -> list[str]:
    """Waiting proposals (``every``: decided ones too, rejected kept with their reason). Reading only."""
    out = []
    for p in sorted(_proposals(root).all_current(), key=lambda p: p.get("opportunity_id") or ""):
        state = p.get("stage_detail") or p.get("lifecycle_state")
        if permissions.excluded_record(p) or not (every or p.get("lifecycle_state") == "to_decide"):
            continue
        why = p.get("investigation") or {}
        out.append(f"{p['opportunity_id']} [{state}] {p.get('title')}\n  Cause: {why.get('cause', '')}\n  Evidence: "
                   f"{why.get('evidence', '')}\n  Change: {p.get('summary', '')}"
                   + (f"\n  Rejected because: {p['rejection_reason']}" if p.get("rejection_reason") else ""))
    return out


# ── command line ──────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="intelligence.p3_evaluation")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("misses").add_argument("--write", action="store_true")
    sub.add_parser("sample").add_argument("--record", action="store_true")
    rate = sub.add_parser("rate")
    rate.add_argument("week")
    rate.add_argument("number", type=int)
    rate.add_argument("rating", choices=RATINGS)
    rate.add_argument("--note", default="")
    sub.add_parser("audit").add_argument("--record", action="store_true")
    check = sub.add_parser("check")
    check.add_argument("month")
    check.add_argument("claim_id")
    check.add_argument("verdict", choices=VERDICTS)
    check.add_argument("--note", default="")
    prop = sub.add_parser("propose")
    for name in ("title", "cause", "evidence", "change"):
        prop.add_argument(f"--{name}", required=True)
    rej = sub.add_parser("reject")
    rej.add_argument("proposal_id")
    rej.add_argument("--reason", required=True)
    sub.add_parser("status")
    sub.add_parser("proposals").add_argument("--all", action="store_true")
    sub.add_parser("accept").add_argument("proposal_id")
    args = parser.parse_args(argv)
    register, now = jd.Register(), datetime.now(timezone.utc)

    if args.command == "misses":
        if args.write:
            print(f"recorded {record_seed_misses(register)} miss entr(ies)")
        else:
            print("Not written. Record with --write, or one at a time:\n" + "\n".join(miss_commands()))
    elif args.command == "sample":
        from intelligence import captains_brief as cb
        rows = load_sample_rows(cb._sb_request, now=now)
        if args.record:                                  # a person asking is its own switch; the offer is still once a week
            print("\n".join(weekly_offer(rows, register=register, now=now, env={FLAG: "1"})) or "nothing to offer")
        else:
            print("\n".join(sample_lines(week_key(now), pick_sample(rows, week_key(now)))) or "nothing to offer")
    elif args.command == "audit":
        claims = (monthly_audit_offer(register=register, now=now, env={FLAG: "1"}) if args.record
                  else pick_claims(register.records(), month_key(now)))
        for c in claims:
            print(f"{c['claim_id']} [{c['judgement']}] {c['text']}\n" + "".join(f"    {s['source']}: {s['url']}\n" for s in c["sources"]))
    elif args.command in ("rate", "check", "reject"):
        try:
            if args.command == "rate":
                record_rating(args.week, args.number, args.rating, note=args.note, register=register)
            elif args.command == "check":
                record_claim_check(args.month, args.claim_id, args.verdict, note=args.note, register=register)
            elif not reject(args.proposal_id, args.reason):
                raise ValueError(f"unknown proposal: {args.proposal_id}")
        except ValueError as exc:
            print(f"not recorded: {exc}")
            return 1
    elif args.command == "proposals":
        print("\n".join(proposal_lines(every=args.all)) or "no proposal is waiting")
    elif args.command == "accept":
        try:
            decide_proposal(args.proposal_id, "accept")
        except ValueError as exc:
            print(f"not recorded: {exc}")
            return 1
    elif args.command == "propose":
        print(propose(args.title, args.cause, args.evidence, args.change))
    else:
        records = register.records()
        print({"misses": sum(r.get("type") == "miss" for r in records), "reject_sample": sample_summary(records),
               "claim_checks": {v: sum(r.get("type") == "claim_check" and r.get("verdict") == v for r in records) for v in VERDICTS},
               "active": {name: measure_active(records, name, now) for name in MEASURES}})
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(main())
