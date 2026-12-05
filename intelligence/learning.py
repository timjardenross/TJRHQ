"""Learning records in the existing judgement and investigation registers (writes: flag ``PDB_P3_LEARNING_V1``, default OFF).

Indicator results, optional ratings, forecasts, coverage changes and recurring patterns are appended beside the assessments they
concern. None of them is a ``judgement``, ``review``, ``retire`` or ``adjudication`` record and each carries its own id (the
assessment is named in ``subject``), so no existing reader changes what it shows: an accepted assessment stays accepted. Nothing is
rewritten; a correction is a later record with its reason.

Where the records live (no schema or persistence change is made here)
  Files    judgements register (``PDB_JUDGEMENTS_DIR``/register.jsonl); investigations register and its state register
           (``INTEL_INVESTIGATIONS_DIR``); improvement proposals (``<judgements>/proposals``). Everything this module writes is a
           file. Production needs those directories writable by the service and backed up; the database migration does not move them.
  Database ``event_id`` references resolve against ``intelligence_events``; patterns read the brief products table; the rejected-item
           sample reads ``intelligence_events``; delivered editions are rows of the briefs table. These depend on whichever store the
           database migration serves reads from. A record keeps its ids either way: if one no longer resolves, it is unavailable,
           not disproved.
  ``export-check DIR`` copies the registers to DIR, reads the copy back and compares it record for record.

Code cannot establish coverage or what evidence shows: both are as stated by the named recorder. What code does refuse: "met" or
"occurred" without evidence; "not met" or "did not occur" from absence unless coverage was complete and the date has passed;
performance counted from a replay; any calibration figure.

CLI (``python -m intelligence.learning``):
  due                                  indicators past their check date with no result
  result SUBJECT --indicator N|TEXT --result met|not_met|not_observable --coverage complete|partial|paused|unknown
         --coverage-note TEXT --actor NAME [--evidence ID_OR_URL]... [--contrary] [--reason TEXT] [--version N]
  forecast FILE.json --actor NAME      a new forecast, or a new version when the file names an existing id
  prediction-optin on|off
  predict FORECAST --expectation TEXT [--probability P]
  resolve FORECAST --outcome occurred|did_not_occur|not_observable --coverage ... --coverage-note TEXT --actor NAME
         [--evidence ID_OR_URL]... [--contrary] [--reason TEXT]
  coverage --date D [--end D] --kind start|rate|timestamp|outage|sources --note TEXT --actor NAME [--not-confounding]
  patterns [--trends RESULT.json] [--write --actor NAME]
  forecasts                            counts of prospective forecasts; replays are listed apart and never counted
  show [SUBJECT]
  knowledge | reuse | export-check DIR     with PDB_P3_TRADECRAFT_CHECKS
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import secrets
import shutil
import string
import sys
import uuid
from datetime import date, datetime
from pathlib import Path

from intelligence import collection_permissions as permissions
from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence.commissioning import tradecraft

log = logging.getLogger("learning")

FLAG = "PDB_P3_LEARNING_V1"
RESULTS = ("met", "not_met", "not_observable")
OUTCOMES = ("occurred", "did_not_occur", "not_observable")
COVERAGE = ("complete", "partial", "paused", "unknown")
RATINGS = {"new": "New to me", "already_knew": "Already knew", "changed_view": "Changed my view",
           "prompted_action": "Prompted action"}
CHANGE_KINDS = ("start", "rate", "timestamp", "outage", "sources")
MODES = ("prospective", "replay")
NOT_AVAILABLE = "not available"
PATTERN_PRODUCTS = ("recurring_provider", "systemic_risk")
NO_CALIBRATION = ("No calibration or accuracy figure is calculated: it is deferred until there are enough resolved prospective "
                  "forecasts.")


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def today_local() -> date:
    return datetime.now(jd.TZ).date()


class Stores:
    """The two existing registers. A line that cannot be read stops the read: an older version must not pass for the current one."""

    def __init__(self, judgements: jd.Register | None = None, cases: ib.Store | None = None):
        self.judgements = judgements or jd.Register()
        self.cases = cases or ib.Store()

    def registers(self) -> list[tuple[jd.Register, list[dict]]]:
        return [(self.judgements, ib.Store(self.judgements.dir).records()), (self.cases.assessments, self.cases.records())]

    def records(self, kind: str = "") -> list[dict]:
        return [r for _, rows in self.registers() for r in rows if not kind or r.get("type") == kind]

    def subject(self, subject: str) -> tuple[jd.Register, list[dict], list[dict]]:
        """(the register holding the assessment, all its records, the assessment's versions oldest first)."""
        for register, rows in self.registers():
            if versions := ib._versions(rows, subject):
                return register, rows, versions
        raise ValueError(f"no assessment is recorded for {subject}")

    def closed_cases(self) -> set[str]:
        latest = {v.id: v.state for v in self.cases.register.versions()}
        return {i for i, state in latest.items() if state == "closed"}

    def subjects(self) -> list[tuple[str, list[dict], str]]:
        """(id, versions, "standing" | "retired" | "rejected" | "closed") for every assessment in either register."""
        closed, out = self.closed_cases(), []
        for _, rows in self.registers():
            for subject in dict.fromkeys(r["id"] for r in rows if r.get("type") == "judgement"):
                status = ib._withdrawn(rows, subject) or ("closed" if subject in closed else "standing")
                out.append((subject, ib._versions(rows, subject), status))
        return out


def _new_id(prefix: str) -> str:
    return prefix + "-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))


def _clean(value, name: str, *, required: bool = True, limit: int = 600) -> str:
    """One line of text. All whitespace is collapsed, including the Unicode separators that would split a register line."""
    text = " ".join(str(value or "").split())
    if required and not text:
        raise ValueError(f"{name} is required")
    if len(text) > limit:
        raise ValueError(f"{name} is longer than {limit} characters")
    return text


def _evidence(items) -> list[str]:
    """References only (a stored report id or a public address): no source text is copied into the register."""
    out = []
    for item in items or []:
        ref = _clean(item, "evidence", limit=500)
        if not re.fullmatch(r"https?://\S+", ref):
            try:
                ref = str(uuid.UUID(ref))
            except ValueError:
                raise ValueError("evidence is a stored report id or a web address") from None
        out.append(ref)
    return list(dict.fromkeys(out))


def _coverage(state: str, note: str) -> dict:
    if state not in COVERAGE:
        raise ValueError(f"coverage is one of {', '.join(COVERAGE)}")
    return {"state": state, "note": _clean(note, "coverage note")}


def _probability(value) -> float | None:
    if value in (None, ""):
        return None
    number = float(value)
    if not 0 <= number <= 1:
        raise ValueError("a probability is between 0 and 1")
    return number


def _absence_rule(negative: str, *, coverage: dict, contrary: bool, evidence: list[str], due: date, today: date) -> str:
    """Basis of a negative result: "contrary evidence" or "absence". Absence counts only when coverage was complete and the date passed."""
    if contrary:
        if not evidence:
            raise ValueError("contrary evidence has to be cited")
        return "contrary evidence"
    if coverage["state"] != "complete":
        raise ValueError(f"coverage was {coverage['state']}: absence cannot show '{negative}'; record not_observable")
    if today <= due:
        raise ValueError(f"the date {due.isoformat()} has not passed: absence cannot yet show '{negative}'")
    return "absence"


# ── indicator results ─────────────────────────────────────────────────────────

def _key(indicator: dict) -> tuple[str, str]:
    return " ".join(str(indicator.get("indicator") or "").split()).casefold(), str(indicator.get("check_by") or "")[:10]


def _results(records: list[dict], subject: str) -> dict[tuple[str, str], dict]:
    """Latest result per indicator. A later record replaces an earlier one for reading; both stay on file."""
    return {_key(r): r for r in records if r.get("type") == "indicator_result" and r.get("subject") == subject}


def _final(result: dict | None) -> bool:
    """A result that settles the indicator. "Not observable" recorded while the window was still open is interim only."""
    return bool(result) and (result.get("result") == "met" or result.get("basis") == "contrary evidence"
                             or bool(result.get("window_closed")))


def _overlapping(stores: Stores, start: str, end: date) -> list[str]:
    try:
        first = min(date.fromisoformat(str(start)[:10]), end)
    except ValueError:
        first = end
    return [c["date"] for c in coverage_changes(stores)
            if date.fromisoformat(c["date"]) <= end and date.fromisoformat(c.get("end") or c["date"]) >= first]


def record_result(stores: Stores, subject: str, indicator, result: str, *, coverage: str, coverage_note: str, actor: str,
                  today: date, evidence=(), contrary: bool = False, reason: str = "", version: int | None = None) -> dict:
    register, rows, versions = stores.subject(subject)
    number = len(versions) if version is None else version
    if not 1 <= number <= len(versions):
        raise ValueError("unknown version")
    indicators = versions[number - 1].get("indicators") or []
    wanted = str(indicator).strip()
    if wanted.isdigit():
        found = indicators[int(wanted) - 1] if 1 <= int(wanted) <= len(indicators) else None
    else:
        found = next((i for i in indicators if _key(i)[0] == " ".join(wanted.split()).casefold()), None)
    if not found:
        raise ValueError(f"version {number} of {subject} has no such indicator")
    if result not in RESULTS:
        raise ValueError(f"result is one of {', '.join(RESULTS)}")
    due = date.fromisoformat(str(found.get("check_by"))[:10])
    seen, refs = _coverage(coverage, coverage_note), _evidence(evidence)
    basis = ""
    if result == "met":
        if not refs:
            raise ValueError("'met' needs evidence")
        basis = "evidence"
    elif result == "not_met":
        basis = _absence_rule("not met", coverage=seen, contrary=contrary, evidence=refs, due=due, today=today)
    earlier = _results(rows, subject).get(_key(found))
    if earlier:
        _clean(reason, "reason for changing the earlier result")
    record = {"type": "indicator_result", "id": _new_id("out"), "subject": subject, "version": number,
              "indicator": found["indicator"], "threshold": found.get("threshold", ""), "check_by": due.isoformat(),
              "result": result, "basis": basis, "coverage": seen, "evidence": refs, "as_of": today.isoformat(),
              "window_closed": today > due, "coverage_changes": _overlapping(stores, versions[number - 1].get("run_date"), due),
              "actor": _clean(actor, "actor"), "reason": _clean(reason, "reason", required=False),
              **({"supersedes": earlier["id"]} if earlier else {})}
    register.append([record])
    return record


def overdue(stores: Stores, today: date) -> dict[str, list[dict]]:
    """{"due": indicators of standing assessments past their date with no settled result;
        "dropped": the same for indicators that a later version left out, or whose assessment no longer stands}."""
    out: dict[str, list[dict]] = {"due": [], "dropped": []}
    records = stores.records()
    for subject, versions, status in stores.subjects():
        if permissions.excluded_record(versions):
            continue
        results = _results(records, subject)
        standing = {_key(i) for i in versions[-1].get("indicators") or []} if status == "standing" else set()
        found = {_key(i): (number, i) for number, v in enumerate(versions, 1) for i in v.get("indicators") or []}
        for key, (number, indicator) in found.items():
            if not key[1] or key[1] >= today.isoformat() or _final(results.get(key)):
                continue
            row = {"subject": subject, "version": number, "indicator": indicator.get("indicator"), "check_by": key[1],
                   "status": status, "interim": (results.get(key) or {}).get("result", "")}
            out["due" if key in standing else "dropped"].append(row)
    for rows in out.values():
        rows.sort(key=lambda r: (r["check_by"], r["subject"], str(r["indicator"])))
    return out


# ── ratings (optional; silence means nothing) ─────────────────────────────────

def reviewed_version(stores: Stores, subject: str) -> tuple[int, dict] | None:
    """(number, record) of the current version when it passed review and still stands; None otherwise."""
    _, rows, versions = stores.subject(subject)
    review = ib._review(rows, subject)
    if ib._withdrawn(rows, subject) or not review or (review.get("facts"), review.get("reasoning")) != ("pass", "pass"):
        return None
    return len(versions), versions[-1]


def rate(stores: Stores, subject: str, version: int, rating: str, *, channel: str = "xo") -> bool:
    """Record one rating of one version. False when that rating is already held. Who pressed is not stored."""
    if rating not in RATINGS:
        raise ValueError("unknown rating")
    register, rows, versions = stores.subject(subject)
    if not 1 <= version <= len(versions):
        raise ValueError("unknown version")
    if any(r.get("type") == "rating" and (r.get("subject"), r.get("version"), r.get("rating")) == (subject, version, rating)
           for r in rows):
        return False
    register.append([{"type": "rating", "id": _new_id("rat"), "subject": subject, "version": version, "rating": rating,
                      "channel": channel}])
    return True


# ── forecasts ─────────────────────────────────────────────────────────────────

def _forecasts(records: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in records:
        if r.get("type") == "forecast":
            out.setdefault(r["id"], []).append(r)
    return out


def _resolutions(records: list[dict]) -> dict[str, dict]:
    return {r["forecast"]: r for r in records if r.get("type") == "forecast_resolution"}


def _predictions(records: list[dict], forecast_id: str) -> list[dict]:
    return [r for r in records if r.get("type") == "user_prediction" and r.get("forecast") == forecast_id]


def record_forecast(stores: Stores, draft: dict, *, actor: str, today: date) -> dict:
    """A new forecast, or a new version of an existing one. The platform's own view is part of the record, so it is on file before any
    prediction from the principal can be added to it."""
    records = stores.records()
    versions = _forecasts(records).get(str(draft.get("id") or ""), [])
    if draft.get("id") and not versions:
        raise ValueError("unknown forecast id; leave id out for a new forecast")
    mode = draft.get("mode") or (versions[-1]["mode"] if versions else "prospective")
    if mode not in MODES or (versions and mode != versions[-1]["mode"]):
        raise ValueError("mode is prospective or replay and never changes")
    resolve_by = date.fromisoformat(str(draft.get("resolve_by")))
    if mode == "prospective":
        if resolve_by <= today:
            raise ValueError("a prospective forecast resolves after today")
        if versions and date.fromisoformat(versions[-1]["resolve_by"]) <= today:
            raise ValueError("the forecast date has passed: it is resolved, not revised")
    if versions and versions[0]["id"] in _resolutions(records):
        raise ValueError("a resolved forecast is not revised")
    base_rate = _clean(draft.get("base_rate"), "base rate (or 'not available')")
    source = _clean(draft.get("base_rate_source"), "base rate source", required=base_rate.casefold() != NOT_AVAILABLE)
    view = draft.get("platform_view") or {}
    subject = _clean(draft.get("subject"), "subject", required=False)
    register = stores.subject(subject)[0] if subject else stores.cases.assessments
    if versions:
        register = next(reg for reg, rows in stores.registers() if _forecasts(rows).get(versions[0]["id"]))
    record = {"type": "forecast", "id": versions[0]["id"] if versions else _new_id("fct"), "version": len(versions) + 1,
              "mode": mode, "subject": subject, "statement": _clean(draft.get("statement"), "statement"),
              "resolution_criteria": _clean(draft.get("resolution_criteria"), "resolution criteria"),
              "resolution_source": _clean(draft.get("resolution_source"), "resolution source"),
              "resolve_by": resolve_by.isoformat(), "base_rate": base_rate, "base_rate_source": source,
              "platform_view": {"expectation": _clean(view.get("expectation"), "platform view"),
                                "probability": _probability(view.get("probability"))},
              "reasoning": _clean(draft.get("reasoning"), "reasoning", limit=2000),
              "supporting_indicators": [_clean(x, "indicator") for x in draft.get("supporting_indicators") or []],
              "contradicting_indicators": [_clean(x, "indicator") for x in draft.get("contradicting_indicators") or []],
              "as_of": today.isoformat(), "actor": _clean(actor, "actor"),
              "change_reason": _clean(draft.get("change_reason"), "change reason", required=bool(versions)),
              "after_user_prediction": bool(versions and _predictions(records, versions[0]["id"]))}
    register.append([record])
    return record


def opted_in(stores: Stores) -> bool:
    found = [r for r in stores.cases.records() if r.get("type") == "prediction_optin"]
    return bool(found) and found[-1].get("on") is True


def set_prediction_optin(stores: Stores, on: bool) -> None:
    stores.cases.assessments.append([{"type": "prediction_optin", "id": _new_id("opt"), "on": bool(on)}])


def _forecast(stores: Stores, forecast_id: str) -> tuple[jd.Register, list[dict], list[dict]]:
    for register, rows in stores.registers():
        if versions := _forecasts(rows).get(forecast_id):
            return register, rows, versions
    raise ValueError(f"unknown forecast: {forecast_id}")


def record_prediction(stores: Stores, forecast_id: str, expectation: str, *, probability=None, today: date) -> dict:
    """The principal's own prediction, only after opting in, only while the outcome is open. Nothing is inferred from it."""
    if not opted_in(stores):
        raise ValueError("prediction recording is off: it is opt-in")
    register, rows, versions = _forecast(stores, forecast_id)
    latest = versions[-1]
    if latest["mode"] != "prospective" or forecast_id in _resolutions(rows) or today > date.fromisoformat(latest["resolve_by"]):
        raise ValueError("a prediction is recorded only for an open prospective forecast")
    record = {"type": "user_prediction", "id": _new_id("prd"), "forecast": forecast_id, "forecast_version": latest["version"],
              "expectation": _clean(expectation, "expectation"), "probability": _probability(probability), "as_of": today.isoformat()}
    register.append([record])
    return record


def resolve_forecast(stores: Stores, forecast_id: str, outcome: str, *, coverage: str, coverage_note: str, actor: str,
                     today: date, evidence=(), contrary: bool = False, reason: str = "") -> dict:
    register, rows, versions = _forecast(stores, forecast_id)
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome is one of {', '.join(OUTCOMES)}")
    due = date.fromisoformat(versions[-1]["resolve_by"])
    seen, refs = _coverage(coverage, coverage_note), _evidence(evidence)
    basis = ""
    if outcome == "occurred":
        if not refs:
            raise ValueError("'occurred' needs evidence")
        basis = "evidence"
    elif outcome == "did_not_occur":
        basis = _absence_rule("did not occur", coverage=seen, contrary=contrary, evidence=refs, due=due, today=today)
    elif today <= due:
        raise ValueError("the forecast date has not passed: it is still open")
    earlier = _resolutions(rows).get(forecast_id)
    if earlier:
        _clean(reason, "reason for changing the earlier resolution")
    record = {"type": "forecast_resolution", "id": _new_id("res"), "forecast": forecast_id, "mode": versions[0]["mode"],
              "outcome": outcome, "basis": basis, "coverage": seen, "evidence": refs, "as_of": today.isoformat(),
              "actor": _clean(actor, "actor"), "reason": _clean(reason, "reason", required=False),
              **({"supersedes": earlier["id"]} if earlier else {})}
    register.append([record])
    return record


def forecast_summary(stores: Stores) -> dict:
    """Counts only. A replay is never part of forecasting performance, and no calibration figure is produced."""
    records = stores.records()
    resolutions = _resolutions(records)
    counts = dict.fromkeys(("open", *OUTCOMES), 0)
    replays = 0
    for forecast_id, versions in _forecasts(records).items():
        if any(v.get("mode") != "prospective" for v in versions):
            replays += 1
            continue
        counts[resolutions[forecast_id]["outcome"] if forecast_id in resolutions else "open"] += 1
    return {"prospective": counts, "replays_not_counted": replays, "calibration": None, "calibration_note": NO_CALIBRATION}


# ── coverage changes ──────────────────────────────────────────────────────────

def coverage_changes(stores: Stores) -> list[dict]:
    """The dated changes recorded here, in the shape of the offline trend measures' own list, to be added to it when they are run."""
    recorded = [{k: r[k] for k in ("date", "end", "kind", "note", "confounds") if k in r}
                for r in stores.records("coverage_change")]
    return sorted(recorded, key=lambda c: c["date"])


def record_coverage_change(stores: Stores, on: str, kind: str, note: str, *, actor: str, end: str = "",
                           confounds: bool = True) -> dict:
    if kind not in CHANGE_KINDS:
        raise ValueError(f"kind is one of {', '.join(CHANGE_KINDS)}")
    first = date.fromisoformat(on)
    end = date.fromisoformat(end).isoformat() if end else ""
    if end and end < first.isoformat():
        raise ValueError("the end is before the start")
    note = _clean(note, "note")
    if any((c["date"], c["kind"], c["note"]) == (first.isoformat(), kind, note) for c in coverage_changes(stores)):
        raise ValueError("this coverage change is already recorded")
    record = {"type": "coverage_change", "id": _new_id("cov"), "date": first.isoformat(), "kind": kind, "note": note,
              "confounds": bool(confounds), "actor": _clean(actor, "actor"), **({"end": end} if end else {})}
    stores.cases.assessments.append([record])
    return record


# ── recurring patterns, linked to earlier judgements ──────────────────────────

def extract_patterns(products: list[dict], trend_result: dict | None = None) -> list[dict]:
    """Findings the existing products and trend measures already support; nothing new is computed. Coverage-confounded repeats are
    left out."""
    latest: dict[str, dict] = {}
    for row in sorted(products or [], key=lambda r: str(r.get("as_of"))):
        if row.get("product_key") in PATTERN_PRODUCTS:
            latest[row["product_key"]] = row
    out = []
    for key, row in sorted(latest.items()):
        sections = row.get("sections") or {}
        ids = {f"{e.get('title')} ({e.get('detail')})": e.get("evidence_ids") or [] for e in row.get("exceptions") or []}
        for finding in sections.get("brief_findings") or []:
            out.append({"product_key": key, "as_of": str(row.get("as_of") or "")[:10], "finding": " ".join(str(finding).split()),
                        "term": str(finding).split(":", 1)[0].strip(),
                        "evidence_ids": [str(i) for i in ids.get(finding, [])],
                        "coverage_note": " ".join(str(sections.get("coverage_note") or "").split())[:600]})
    for repeat in ((trend_result or {}).get("all") or {}).get("repeats") or []:
        if repeat.get("label") == "coverage-confounded":
            continue
        subject = " ".join(str(repeat.get("subject")).split())
        out.append({"product_key": "weekly_trends", "as_of": str((trend_result.get("window") or ["", ""])[-1])[:10],
                    "finding": (f"{subject}: {repeat.get('episodes')} reported disruption episodes from "
                                f"{str(repeat.get('first'))[:10]} to {str(repeat.get('last'))[:10]} ({repeat.get('label')})"),
                    "term": subject, "evidence_ids": [],
                    "coverage_note": "Counts depend on what was collected in each week."})
    return [x for x in out if not (permissions.excluded_record(x) or permissions.sourced_to_publisher(x["finding"]))]


def link_pattern(stores: Stores, pattern: dict) -> list[dict]:
    """Earlier assessments that cite the same stored report, or name the same provider or subject as a whole word."""
    term = pattern.get("term") or ""
    named = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE) if len(term) >= 3 else None
    ids, links = set(pattern.get("evidence_ids") or []), []
    for subject, versions, status in stores.subjects():
        if permissions.excluded_record(versions):
            continue
        current = versions[-1]
        cited = {str(e.get("event_id")) for e in current.get("evidence") or [] if isinstance(e, dict) and e.get("event_id")}
        text = " ".join([str(current.get("assessment") or ""), *[str(f.get("text") or "") for f in current.get("facts") or []]])
        basis = "shared evidence" if ids & cited else f"names {term}" if named and named.search(text) else ""
        if basis:
            links.append({"subject": subject, "version": len(versions), "basis": basis, "status": status})
    return links


def record_patterns(stores: Stores, patterns: list[dict], *, actor: str) -> list[dict]:
    """Append each pattern once, with its links. The same finding with the same links is not recorded again."""
    seen = {(r.get("product_key"), r.get("finding"), tuple(x["subject"] for x in r.get("links") or []))
            for r in stores.records("pattern")}
    out = []
    for pattern in patterns:
        links = link_pattern(stores, pattern)
        key = (pattern["product_key"], pattern["finding"], tuple(x["subject"] for x in links))
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": "pattern", "id": _new_id("pat"), "links": links, "actor": _clean(actor, "actor"), **pattern})
    if out:
        stores.cases.assessments.append(out)
    return out


def earlier_for(stores: Stores, subject: str) -> dict:
    """What is already held about an assessment, to read before reassessing it: results, ratings and patterns linked to it."""
    records = stores.records()
    return {"results": list(_results(records, subject).values()),
            "ratings": [r for r in records if r.get("type") == "rating" and r.get("subject") == subject],
            "patterns": [r for r in records if r.get("type") == "pattern"
                         and any(x.get("subject") == subject for x in r.get("links") or [])]}


def reuse_entries(stores: Stores, items, own_id: str) -> list[dict]:
    """The earlier assessments a new version says it builds on, stamped with the version and date actually held now."""
    out = []
    for item in items or []:
        subject = _clean(item.get("subject") if isinstance(item, dict) else None, "reused assessment")
        if subject == own_id:
            raise ValueError("a new version already follows its own earlier versions; name another assessment")
        versions = stores.subject(subject)[2]
        out.append({"subject": subject, "version": len(versions), "run_date": str(versions[-1].get("run_date") or "date not recorded"),
                    "note": _clean(item.get("note"), "what is reused")})
    return out


def readable(records: list[dict]) -> list[dict]:
    """Records as a reader may see them: none that names or links an excluded publisher."""
    return [r for r in records if not permissions.excluded_record(r)]


def latest_forecasts(stores: Stores) -> list[dict]:
    return readable([v[-1] for v in _forecasts(stores.records()).values()])


def view_lines(stores: Stores, today: date, *, limit: int = 5) -> list[str]:
    """The learning records in a few plain lines, for a pull-only reader. Nothing is written."""
    late = overdue(stores, today)
    summary = forecast_summary(stores)
    counts = ", ".join(f"{k.replace('_', ' ')} {n}" for k, n in summary["prospective"].items())
    forecasts = latest_forecasts(stores)
    changes = readable(coverage_changes(stores))
    patterns = readable(stores.records("pattern"))

    def section(title: str, rows: list[str]) -> list[str]:
        if not rows:
            return [f"{title}: none recorded."]
        return [f"{title} ({len(rows)}):", *[f"- {x}" for x in rows[:limit]], *([f"- {len(rows) - limit} more."] if len(rows) > limit else [])]

    extra = []
    if tradecraft.checks_enabled():
        extra = [*section("Forecasts past their date, to resolve",
                          [f"{f['id']}, due {f['resolve_by']}: {f['statement']}" for f in overdue_forecasts(stores, today)]),
                 *section("Earlier assessments reused",
                          [f"{r['by']} v{r['by_version']} builds on {r['subject']} v{r['used_version']}"
                           + (f" (now v{r['current_version']}, {r['status']}: reread)" if r["reread"] else "") for r in reuse_map(stores)])]

    return [*extra,
            *section("Overdue indicators", [f"{r['subject']} v{r['version']}, check by {r['check_by']}: {r['indicator']}" for r in late["due"]]),
            f"Indicators dropped by a later version or a withdrawn assessment, still unresolved: {len(late['dropped'])}.",
            *section("Forecasts", [f"{f['id']} ({f['mode']}), resolve by {f['resolve_by']}: {f['statement']}" for f in forecasts]),
            f"Prospective forecasts: {counts}. {summary['calibration_note']}",
            *section("Coverage changes", [f"{c['date']} {c['kind']}: {c['note']}" for c in reversed(changes)]),
            *section("Recurring patterns", [f"{p['as_of']}: {p['finding']}" for p in reversed(patterns)])]


# ── what is held, by kind ─────────────────────────────────────────────────────

def overdue_forecasts(stores: Stores, today: date) -> list[dict]:
    """Prospective forecasts past their date with no resolution. Nothing resolves them by itself."""
    records = stores.records()
    done = _resolutions(records)
    late = [v[-1] for key, v in _forecasts(records).items()
            if key not in done and v[-1].get("mode") == "prospective" and str(v[-1].get("resolve_by")) < today.isoformat()]
    return sorted(readable(late), key=lambda f: (f["resolve_by"], f["id"]))


def knowledge(stores: Stores) -> dict[str, list[dict]]:
    """What is held, kept apart by kind. An assessment with no passing review is not listed as a judgement, a competing explanation
    or untested case explanation is a hypothesis, and a forecast is never evidence. Every row names where it came from."""
    out: dict[str, list[dict]] = {k: [] for k in ("evidence", "judgement", "unreviewed_assessment", "hypothesis", "forecast",
                                                  "open_question")}

    def add(kind: str, subject: str, text, **more) -> None:
        row = {"subject": subject, "text": text, **more}
        if text and row not in out[kind]:
            out[kind].append(row)

    cases = ib._cases(stores.cases.records())
    judged = set()
    for subject, versions, status in stores.subjects():
        if permissions.excluded_record(versions):
            continue
        current, number = versions[-1], len(versions)
        for e in current.get("evidence") or []:
            add("evidence", subject, e.get("url") or e.get("event_id"), version=number, source=e.get("source"))
        if reviewed_version(stores, subject):
            judged.add(subject)
            add("judgement", subject, current.get("assessment"), version=number, status=status)
        else:
            add("unreviewed_assessment", subject, current.get("assessment"), version=number, status=status)
        add("hypothesis", subject, current.get("competing_explanation"), version=number, status=status)
    for case_id, case in cases.items():
        if permissions.excluded_record(case):
            continue
        for explanation in case.get("explanations") or []:
            add("hypothesis", case_id, explanation, status="untested")
        if case_id not in judged:
            add("open_question", case_id, case.get("question"), status="no reviewed assessment")
        for item in ib._note(stores.cases.records(), case_id).get("to_verify") or []:
            add("open_question", case_id, item, status="to verify")
    resolutions = _resolutions(stores.records())
    for forecast in latest_forecasts(stores):
        add("forecast", forecast.get("subject") or forecast["id"], forecast.get("statement"), forecast=forecast["id"],
            status=(resolutions.get(forecast["id"]) or {}).get("outcome", "open"))
    return out


def reuse_map(stores: Stores) -> list[dict]:
    """Which current assessments say they build on an earlier one, and whether what they used has since changed."""
    held = {subject: (versions, status) for subject, versions, status in stores.subjects()}
    out = []
    for subject, (versions, _) in held.items():
        if permissions.excluded_record(versions):
            continue
        for item in versions[-1].get("reuses") or []:
            if not isinstance(item, dict) or item.get("subject") not in held or permissions.excluded_record(item):
                continue
            used, status = held[item["subject"]]
            out.append({"by": subject, "by_version": len(versions), "subject": item["subject"], "used_version": item.get("version"),
                        "current_version": len(used), "status": status,
                        "reread": item.get("version") != len(used) or status != "standing"})
    return out


def export_check(stores: Stores, into: str | os.PathLike) -> dict:
    """Copy both registers' files into an empty directory, read the copy back with the same code and compare. Reads the live
    registers only; ``into`` must not already hold anything."""
    target = Path(into)
    if target.exists() and any(target.iterdir()):
        raise ValueError("export into an empty directory")
    parts = {"judgements": stores.judgements.dir, "investigations": stores.cases.dir}
    for name, source in parts.items():
        (target / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        # every file at the top level: the state register is unreadable without its mark. Proposals are listed separately.
        for path in sorted(p for p in source.iterdir() if p.is_file() and p.suffix != ".tmp") if source.is_dir() else []:
            shutil.copyfile(path, target / name / path.name)
            os.chmod(target / name / path.name, 0o600)
    copy = Stores(jd.Register(target / "judgements"), ib.Store(target / "investigations"))
    counts: dict[str, int] = {}
    for record in copy.records():
        counts[str(record.get("type"))] = counts.get(str(record.get("type")), 0) + 1
    same = (stores.records() == copy.records()
            and [v.id for v in stores.cases.register.versions()] == [v.id for v in copy.cases.register.versions()])
    return {"identical": same, "records_by_type": counts,
            "event_ids_needing_the_database": len({str(e["event_id"]) for r in copy.records() for e in r.get("evidence") or []
                                                   if isinstance(e, dict) and e.get("event_id")})}


# ── owner's tool ──────────────────────────────────────────────────────────────

def _read_products() -> list[dict]:
    from intelligence import brief_products_block as block  # GET only
    return block._from_table()


def main(argv=None, *, stores: Stores | None = None) -> int:
    ap = argparse.ArgumentParser(prog="intelligence.learning")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("due")
    sub.add_parser("forecasts")
    sub.add_parser("show").add_argument("subject", nargs="?")
    sub.add_parser("knowledge")
    sub.add_parser("reuse")
    sub.add_parser("export-check").add_argument("into")
    p = sub.add_parser("result")
    p.add_argument("subject")
    p.add_argument("--indicator", required=True)
    p.add_argument("--result", required=True, choices=RESULTS)
    p.add_argument("--version", type=int)
    q = sub.add_parser("resolve")
    q.add_argument("forecast")
    q.add_argument("--outcome", required=True, choices=OUTCOMES)
    for parser in (p, q):
        parser.add_argument("--coverage", required=True, choices=COVERAGE)
        parser.add_argument("--coverage-note", required=True)
        parser.add_argument("--evidence", action="append", default=[])
        parser.add_argument("--contrary", action="store_true")
        parser.add_argument("--reason", default="")
        parser.add_argument("--actor", required=True)
    p = sub.add_parser("forecast")
    p.add_argument("file")
    p.add_argument("--actor", required=True)
    sub.add_parser("prediction-optin").add_argument("state", choices=("on", "off"))
    p = sub.add_parser("predict")
    p.add_argument("forecast")
    p.add_argument("--expectation", required=True)
    p.add_argument("--probability")
    p = sub.add_parser("coverage")
    p.add_argument("--date", required=True)
    p.add_argument("--end", default="")
    p.add_argument("--kind", required=True, choices=CHANGE_KINDS)
    p.add_argument("--note", required=True)
    p.add_argument("--actor", required=True)
    p.add_argument("--not-confounding", action="store_true")
    p = sub.add_parser("patterns")
    p.add_argument("--trends")
    p.add_argument("--write", action="store_true")
    p.add_argument("--actor", default="")
    args = ap.parse_args(argv)
    writes = args.cmd in ("result", "resolve", "forecast", "prediction-optin", "predict", "coverage") or getattr(args, "write", False)
    if writes and not enabled():
        print(f"not recorded: {FLAG} is off")
        return 1
    if args.cmd in ("knowledge", "reuse", "export-check") and not tradecraft.checks_enabled():
        print(f"not available: {tradecraft.FLAG} is off")
        return 1
    stores = stores or Stores()
    today = today_local()
    try:
        if args.cmd == "due":
            out = overdue(stores, today)
            if tradecraft.checks_enabled():
                out["forecasts"] = overdue_forecasts(stores, today)
        elif args.cmd == "knowledge":
            out = knowledge(stores)
        elif args.cmd == "reuse":
            out = reuse_map(stores)
        elif args.cmd == "export-check":
            out = export_check(stores, args.into)
        elif args.cmd == "forecasts":
            out = forecast_summary(stores)
        elif args.cmd == "show":
            if args.subject and args.subject.startswith("fct-"):
                _, rows, versions = _forecast(stores, args.subject)
                resolution = _resolutions(rows).get(args.subject)
                out = {"versions": readable(versions), "predictions": readable(_predictions(rows, args.subject)),
                       "resolution": None if permissions.excluded_record(resolution) else resolution}
            elif args.subject:
                out = {k: readable(v) for k, v in earlier_for(stores, args.subject).items()}
            else:
                out = {"coverage_changes": readable(coverage_changes(stores)), "patterns": readable(stores.records("pattern")),
                       "forecasts": latest_forecasts(stores)}
        elif args.cmd == "result":
            out = record_result(stores, args.subject, args.indicator, args.result, coverage=args.coverage,
                                coverage_note=args.coverage_note, actor=args.actor, today=today, evidence=args.evidence,
                                contrary=args.contrary, reason=args.reason, version=args.version)
        elif args.cmd == "resolve":
            out = resolve_forecast(stores, args.forecast, args.outcome, coverage=args.coverage, coverage_note=args.coverage_note,
                                   actor=args.actor, today=today, evidence=args.evidence, contrary=args.contrary, reason=args.reason)
        elif args.cmd == "forecast":
            out = record_forecast(stores, json.loads(Path(args.file).read_text(encoding="utf-8")), actor=args.actor, today=today)
        elif args.cmd == "prediction-optin":
            set_prediction_optin(stores, args.state == "on")
            out = {"prediction_recording": args.state}
        elif args.cmd == "predict":
            out = record_prediction(stores, args.forecast, args.expectation, probability=args.probability, today=today)
        elif args.cmd == "coverage":
            out = record_coverage_change(stores, args.date, args.kind, args.note, actor=args.actor, end=args.end,
                                         confounds=not args.not_confounding)
        else:
            result = json.loads(Path(args.trends).read_text(encoding="utf-8")) if args.trends else None
            found = extract_patterns(_read_products(), result)
            out = (record_patterns(stores, found, actor=args.actor) if args.write
                   else [{**p, "links": link_pattern(stores, p)} for p in found])
    except ValueError as exc:
        print(f"not recorded: {exc}")
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
