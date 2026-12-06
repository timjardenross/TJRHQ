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

With PDB_P3_TRADECRAFT_CHECKS (read only unless ``--file``, which puts each weakness found to the owner as a proposal once):
      python -m intelligence.p3_evaluation tradecraft [--file]              checks on standing assessments and forecasts
      python -m intelligence.p3_evaluation editions FILE... [--file]        checks on stored brief text, oldest first
      python -m intelligence.p3_evaluation measures [FILE...]               counts only; no rate, score or calibration
A rejected proposal is not filed again.

A miss is recorded on the host with the existing command:
      python -m intelligence.judgements miss "WHAT HAPPENED" --materiality LEVEL --consequence TEXT --cause TEXT
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shlex
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from intelligence import collection_permissions as permissions
from intelligence import judgement_checks as checks
from intelligence import judgements as jd
from intelligence import learning
from intelligence.commissioning import tradecraft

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


# ── checks and measures (flag PDB_P3_TRADECRAFT_CHECKS) ───────────────────────

# code -> (title, likely cause, suggested change). The cause is a starting point to examine, not an established finding.
_WEAKNESSES = {
    "warning_misstated": ("A warning is restated at the wrong level, hazard or state", "grouped watch line takes one item's attributes for all",
                          "group watch lines by level, hazard and state; test against the edition's own list"),
    "escalation_already_held": ("Watch asks for an escalation that has already happened", "watch wording does not read the item's level",
                                "word the trigger from the level held"),
    "counts_disagree": ("Counts in one edition disagree", "summary and detail count from different selections", "count once and reuse"),
    "outlook_from_arrivals": ("Outlook change asserted from new items alone", "arrival is treated as deterioration",
                              "say what is new; state a change of position only from its content"),
    "undated_indicators": ("Watch items carry no date or window", "watch lines have no check date", "give each a date or say none is known"),
    "headline_only_priority": ("Priority items with no evidence statement or significance", "priority selection admits headline-only items",
                               "require both, or list them elsewhere"),
    "same_item_across_sections": ("One event fills several sections", "sections select independently", "show an event once and refer to it"),
    "independence_wording": ("AI second pass described as independent", "fixed wording", "say a second AI pass; claim no independence"),
    "repeated_across_editions": ("Later edition repeats earlier items", "no comparison with what was already delivered",
                                 "drop or mark unchanged items"),
    "evidence_assessment": ("Assessments resting on thin or overstated evidence", "origins not weighed when recorded",
                            "state origins; seek a second origin or lower confidence"),
    "alternative_explanation": ("Alternative explanation missing or not distinct", "field filled without a real alternative",
                                "require a different explanation"),
    "assumption": ("Assumption with nothing that would falsify it", "no field asks for it", "record what would show it wrong"),
    "challenge": ("No recorded challenge step and outcome", "assessments are reviewed for facts, not challenged", "record challenge and outcome"),
    "systemic_connection": ("Systemic claim without a named, marked connection", "inference not separated", "name mechanism and mark inference"),
    "indicators": ("Indicators that cannot be observed or dated", "thresholds worded as general change", "name the event that would be seen"),
    "uncertainty": ("Uncertainty not specific", "stock wording", "say what is unknown"),
    "forecast_resolution": ("Forecast that cannot be resolved", "criteria restate the forecast", "name the observation that settles it"),
    "base_rate": ("Forecast base rate unsupported", "no source required in practice", "give a figure with source, or 'not available'"),
    "later_evaluation": ("Indicators or forecasts past their date with no result", "nothing prompts resolution",
                         "record results, or not observable with coverage"),
}


def tradecraft_findings(stores: learning.Stores, today) -> list[dict]:
    """[{"code", "subject", "status", "basis", "detail"}] for every standing assessment and latest forecast that does not pass."""
    out = []
    for subject, versions, status in stores.subjects():
        if status != "standing" or permissions.excluded_record(versions):
            continue
        out += [{"code": r["check"], "subject": subject, **r} for r in tradecraft.assess(versions[-1])]
    for forecast in learning.latest_forecasts(stores):
        out += [{"code": r["check"], "subject": forecast["id"], **r} for r in tradecraft.assess_forecast(forecast)]
    for outcome in learning.readable(stores.cases.records()):
        if outcome.get("type") == "mandate_outcome":
            out += [{"code": r["check"], "subject": outcome["id"], **r} for r in tradecraft.assess_outcome(outcome)]
    out = [r for r in out if r["status"] in ("weak", "fail")]
    late = [(r["subject"], "indicator") for r in learning.overdue(stores, today)["due"]]
    late += [(f["id"], "forecast") for f in learning.overdue_forecasts(stores, today)]
    out += [{"code": "later_evaluation", "subject": s, "status": "weak", "basis": "content", "detail": f"overdue {what}"} for s, what in late]
    return out


def edition_findings(editions: list[tuple[str, str]]) -> list[dict]:
    """``editions``: (label, stored text), oldest first. Labels, counts and section names only come out."""
    out = []
    for n, (label, text) in enumerate(editions):
        out += [{**p, "subject": label} for p in checks.edition_problems(text)]
        if n and (seen := checks.repeated_items(editions[n - 1][1], text))["repeated"]:
            out.append({"code": "repeated_across_editions", "subject": label,
                        "detail": f"{seen['repeated']} of {seen['items']} item(s) already in {editions[n - 1][0]}"})
    return out


def file_weaknesses(found: list[dict], *, root: str | os.PathLike | None = None) -> list[str]:
    """One proposal per kind of weakness, to be accepted or rejected. A kind already on file, decided or not, is not filed again.
    Returns the new ids. Nothing is applied."""
    held = {p.get("title") for p in _proposals(root).all_current()}
    out = []
    for code in dict.fromkeys(f["code"] for f in found):
        title, cause, change = _WEAKNESSES[code]
        if title in held:
            continue
        evidence = "; ".join(f"{f['subject']}: {f['detail']}" for f in found if f["code"] == code)
        out.append(propose(title, f"To be examined: {cause}", evidence[:900], change, root=root))
    return out


def measures(stores: learning.Stores, today, *, editions: list[tuple[str, str]] = (), root: str | os.PathLike | None = None) -> dict:
    """Counts of what is on file. Nothing unanswered is read as an answer, and no rate or score is formed: the numbers are small and
    were not sampled to support one."""
    records = learning.readable(stores.judgements.records())
    everything = learning.readable(stores.records())

    def tally(rows, key: str) -> dict:
        out: dict[str, int] = {}
        for row in rows:
            out[str(row.get(key))] = out.get(str(row.get(key)), 0) + 1
        return out

    def of(kind: str, rows=records) -> list[dict]:
        return [r for r in rows if r.get("type") == kind]

    latest = list({(r.get("month"), r.get("claim_id")): r for r in of("claim_check")}.values())
    ratings = {(r["week"], r["n"]): r for r in of("sample_rating")}
    verdicts = [a for a in of("adjudication", everything)]
    weak = tradecraft_findings(stores, today)
    return {
        "missed_intelligence": {"recorded_misses": tally(of("miss"), "materiality"),
                                "note": "only misses someone recorded; the true number is unknown"},
        "false_positives": {"rejected_by_owner": sum(bool(a.get("rejected")) for a in verdicts),
                            "judged_not_relevant": sum(a.get("relevant") in ("n", False) for a in verdicts),
                            "claims_not_supported": sum(r.get("verdict") == "not_supported" for r in latest)},
        "unsupported_assessments": {"claim_checks": tally(latest, "verdict"),
                                    "with_failed_check": len({f["subject"] for f in weak if f["status"] == "fail"})},
        "repetition": [{"edition": label, **checks.repeated_items(editions[n][1], text)}
                       for n, (label, text) in enumerate(editions[1:])],
        "forecast_outcomes": {**learning.forecast_summary(stores), "past_date_unresolved": len(learning.overdue_forecasts(stores, today))},
        "discovery": {"rejected_items_rated": sample_summary(records)["rated"],
                      "rated_wanted": sum(r["rating"] == "wanted" for r in ratings.values())},
        "value": {"owner_ratings": tally(of("rating", everything), "rating"), "reused_assessments": len(learning.reuse_map(stores)),
                  "note": "ratings are optional; an unrated item says nothing"},
        "proposals": tally(_proposals(root).all_current(), "lifecycle_state"),
    }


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
    sub.add_parser("tradecraft").add_argument("--file", action="store_true")
    editions = sub.add_parser("editions")
    editions.add_argument("paths", nargs="+")
    editions.add_argument("--file", action="store_true")
    sub.add_parser("measures").add_argument("paths", nargs="*")
    args = parser.parse_args(argv)
    register, now = jd.Register(), datetime.now(timezone.utc)

    if args.command in ("tradecraft", "editions", "measures"):
        if not tradecraft.checks_enabled():
            print(f"not available: {tradecraft.FLAG} is off")
            return 1
        stores, today = learning.Stores(register), learning.today_local()
        texts = [(Path(p).name, Path(p).read_text(encoding="utf-8")) for p in getattr(args, "paths", [])]
        if args.command == "measures":
            print(json.dumps(measures(stores, today, editions=texts), indent=1))
            return 0
        found = tradecraft_findings(stores, today) if args.command == "tradecraft" else edition_findings(texts)
        print("\n".join(f"{f['subject']} [{f['code']}] {f['detail']}" for f in found) or "nothing found by these checks")
        if args.file:
            print(f"proposals filed: {', '.join(file_weaknesses(found)) or 'none new'}")
    elif args.command == "misses":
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
