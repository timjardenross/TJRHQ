"""Purposes, epistemic labels and the rules a finding must meet before it is written to memory."""
from __future__ import annotations

import os
import re
import uuid
from datetime import date
from urllib.parse import urlsplit

from intelligence import claim_gate as cg
from intelligence import collection_permissions as permissions
from intelligence import judgement_checks as checks
from intelligence.commissioning.config import Refused
from intelligence.weekly_evidence import PRIMARY, source_kind

PURPOSES = {
    "verification": "Establish whether the claim is supported; seek the primary record and any contradiction.",
    "explanatory": "Explain why it happened; test at least one alternative explanation.",
    "exploratory": "Map the unfamiliar question; say what is not known and where evidence would be.",
    "connective": "Test relationships across subjects and systems; a link is a hypothesis until shown.",
    "anticipatory": "Examine possible developments; give indicators, and no number without a stated basis.",
    "adversarial": "Try to disprove the standing judgement or assumption; do not be contrary for effect.",
    "developmental": "Widen understanding; mark what is transferable and what is speculative.",
}
# doctrine class -> the existing wording it is shown with
LABELS = {
    "established_fact": "Verified fact",
    "reported_claim": "Reported",
    "analytical_judgement": "Assessment (judgement)",
    "hypothesis": "Untested explanation (hypothesis)",
    "forecast": "Implications (forecast, not fact)",
    "open_question": "To verify",
}
# the reasons for which a first argument may change once the stated position has been seen
CHANGE_REASONS = ("new_evidence", "corrected_reasoning", "factual_correction", "failed_assumption")
_MAX = 600


def text(value, what: str, limit: int = _MAX) -> str:
    """Bounded, single-spaced text that is safe to keep. Personal health content, or a failed screen, is refused."""
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"{what} is required")
    out = re.sub(r"\s+", " ", value).strip()
    if len(out) > limit:
        raise Refused(f"{what} is longer than {limit} characters")
    try:
        from core.security import personal_data_policy
        personal = personal_data_policy.contains_personal_health(out)
    except Exception:  # noqa: BLE001 - fail closed: unscreened text is not written
        raise Refused("the personal-content screen is unavailable: nothing is written") from None
    if personal:
        raise Refused(f"{what} carries personal content and is not written")
    return out


def evidence(items, what: str) -> list[dict]:
    """Traceable evidence only: a stored report id or a public address. A register id or a model's own conclusion is not evidence."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or len(item) != 1:
            raise Refused(f"{what}: each evidence entry is one event_id or one url")
        key, value = next(iter(item.items()))
        value = str(value)
        if key == "event_id":
            try:
                out.append({"event_id": str(uuid.UUID(value))})
                continue
            except ValueError:
                pass
        elif key == "url" and re.fullmatch(r"https?://[^\s@]{4,500}", value):
            if permissions.excluded_publisher(url=value):
                raise Refused(f"{what}: evidence is from an excluded publisher")
            out.append({"url": value})
            continue
        raise Refused(f"{what}: evidence is not traceable")
    if not out:
        raise Refused(f"{what}: no traceable evidence")
    return out


def findings(items) -> list[dict]:
    out = []
    for n, item in enumerate(items if isinstance(items, list) else [], 1):
        what = f"finding {n}"
        if not isinstance(item, dict) or item.get("label") not in LABELS:
            raise Refused(f"{what}: needs one of the labels {', '.join(LABELS)}")
        kept = {"label": item["label"], "text": text(item.get("text"), f"{what} text"),
                "evidence": evidence(item.get("evidence"), what)}
        if kept["label"] == "established_fact":
            kept["verified_by"] = text(item.get("verified_by"), f"{what} verified_by", 80)
        if kept["label"] == "forecast":
            kept["resolution_criteria"] = text(item.get("resolution_criteria"), f"{what} resolution criteria")
        out.append(kept)
    return out


# ── tradecraft checks (report only; flag PDB_P3_TRADECRAFT_CHECKS) ────────────
# Each result is {"check", "status": pass|weak|fail|not_applicable, "basis": content|format, "detail"}. "content" means the words
# or the evidence were compared; "format" means only that something is there. Both are lexical: none shows that reasoning is sound.
# Nothing here refuses, rewrites or promotes a record.

FLAG = "PDB_P3_TRADECRAFT_CHECKS"
_FALSIFIES = re.compile(r"\b(?:unless|if|wrong|false|fails? to|would not hold|ceases?|disprov\w+|contradict\w+)\b", re.IGNORECASE)
_OBSERVABLE = re.compile(r"\d|\b(?:publish\w*|releas\w+|stat(?:es|ed|ement)|report\w*|announc\w+|fil(?:es|ed|ing)|order\w*|restor\w+|"
                         r"outage|commence\w*|final\w*|issu\w+|confirm\w+|decision|judgment|enforce\w+|notice|consultation|table[ds]?)\b",
                         re.IGNORECASE)
_STOCK_UNCERTAINTY = re.compile(r"^(?:(?:some|significant|considerable)\s+)?uncertaint\w+(?:\s+(?:remains?|exists?|applies))?\.?$|"
                                r"^(?:unknown|unclear|none)\.?$", re.IGNORECASE)
_NOTHING = re.compile(r"^(?:ok(?:ay)?|pass(?:ed)?|none|n/?a|agreed|no (?:issues?|change)|done|checked|looks? (?:good|fine))\W*$", re.IGNORECASE)
_RANK = {"low": 1, "limited": 1, "moderate": 2, "high": 3}


def checks_enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def _result(check: str, status: str, detail: str, basis: str = "content") -> dict:
    return {"check": check, "status": status, "basis": basis, "detail": detail}


def _stems(value) -> set:
    return set(cg._content_stems(str(value or "")))


def _evidence_check(record: dict) -> dict:
    held = [e for e in record.get("evidence") or [] if isinstance(e, dict)]
    if not held:
        return _result("evidence_assessment", "fail", "no evidence is recorded")
    # without a publisher family the source name (or host) stands for it, so unnamed items are not merged into one
    items = [{**e, "publisher": e.get("publisher") or e.get("source") or urlsplit(str(e.get("url") or "")).netloc} for e in held]
    for e in items:                   # a stored register entry keeps the source name only: classify it as the judgement builder does
        e.setdefault("official", source_kind(str(e.get("source") or ""), str(e.get("url") or "")) == PRIMARY)
    origins, official = checks.independent_origins(items)
    with_text = all(e.get("title") or e.get("summary") for e in items)
    said = f"{len(held)} item(s), {origins} independent origin(s), {'official' if official else 'no official'} source"
    if not with_text:
        said += "; item text not held, so syndication and shared wire copy cannot be seen"
    allowed = 3 if official and origins >= 2 else 2 if official or origins >= 2 else 1
    stated = _RANK.get(str(record.get("confidence") or "").lower(), 0)
    if stated > allowed:
        return _result("evidence_assessment", "fail", f"stated confidence {record['confidence']} exceeds the evidence: {said}")
    if origins < 2:
        return _result("evidence_assessment", "weak", f"single origin: {said}")
    return _result("evidence_assessment", "pass" if with_text else "weak", said)


def _alternative_check(record: dict) -> dict:
    alt, main = _stems(record.get("competing_explanation")), _stems(record.get("assessment"))
    if not alt:
        return _result("alternative_explanation", "fail", "none recorded", "format")
    if len(alt - main) < 2 or len(alt & main) / len(alt | main) >= 0.5:
        return _result("alternative_explanation", "fail", "restates the assessment in largely the same words")
    return _result("alternative_explanation", "pass", "worded differently from the assessment; whether it is plausible is not tested")


def _assumption_check(record: dict) -> dict:
    assumption = str(record.get("key_assumption") or "").strip()
    if not assumption:
        return _result("assumption", "fail", "none recorded", "format")
    if str(record.get("assumption_falsifier") or "").strip() or _FALSIFIES.search(assumption):
        return _result("assumption", "pass", "states what would show it wrong", "format")
    stems = _stems(assumption) - checks._GENERIC
    if any(len(stems & _stems(f"{i.get('indicator')} {i.get('threshold')}")) >= 2 for i in record.get("indicators") or []):
        return _result("assumption", "pass", "an indicator is about the same matter")
    return _result("assumption", "weak", "nothing recorded says what would falsify it")


def _challenge_check(record: dict) -> dict:
    challenge = record.get("challenge") if isinstance(record.get("challenge"), dict) else {}
    by, outcome = (str(challenge.get(k) or "").strip() for k in ("by", "result"))
    if not by or not outcome:
        return _result("challenge", "fail", "no challenge step with its outcome is recorded", "format")
    if by.casefold() == str(record.get("actor") or "").strip().casefold():
        return _result("challenge", "weak", "the challenger is the author")
    if _NOTHING.match(outcome) or len(outcome.split()) < 5:
        return _result("challenge", "weak", "the outcome does not say what was tried or what changed")
    return _result("challenge", "pass", "outcome recorded; not evidence of independent assurance", "format")


def _connection_check(record: dict) -> dict:
    link = record.get("connection") if isinstance(record.get("connection"), dict) else {}
    statement = str(link.get("statement") or "").strip()
    claimed = checks.claims_exposure(" ".join(str(record.get(k) or "") for k in ("assessment", "implications")))
    if not statement:
        if claimed:
            return _result("systemic_connection", "fail", "a systemic or dependency claim with no connection recorded")
        return _result("systemic_connection", "not_applicable", "none claimed")
    if not checks._LINKING.search(statement):
        return _result("systemic_connection", "fail", "no mechanism is named")
    if link.get("refs"):
        return _result("systemic_connection", "pass", "mechanism named and cited as reported")
    if checks._FRAME.search(statement):
        return _result("systemic_connection", "pass", "mechanism named and worded as inference")
    return _result("systemic_connection", "fail", "uncited and not worded as inference")


def _indicator_check(record: dict) -> dict:
    items = [i for i in record.get("indicators") or [] if isinstance(i, dict)]
    if not items:
        return _result("indicators", "fail", "none recorded", "format")
    run, bad = str(record.get("run_date") or "")[:10], []
    for n, item in enumerate(items, 1):
        try:
            due = date.fromisoformat(str(item.get("check_by"))[:10]).isoformat()
        except ValueError:
            bad.append(f"{n}: no check date")
            continue
        if run and due < run:
            bad.append(f"{n}: dated before the assessment")
        elif not _OBSERVABLE.search(f"{item.get('indicator')} {item.get('threshold')}"):
            bad.append(f"{n}: names no event, publication or figure that could be seen")
    if bad:
        return _result("indicators", "weak", "; ".join(bad))
    return _result("indicators", "pass", f"{len(items)} dated, each naming something that could be seen (word test)")


def _uncertainty_check(record: dict) -> dict:
    said = str(record.get("uncertainty") or "").strip()
    if not said:
        return _result("uncertainty", "fail", "none recorded", "format")
    if _STOCK_UNCERTAINTY.match(said) or len(_stems(said)) < 2:
        return _result("uncertainty", "weak", "does not say what is unknown")
    return _result("uncertainty", "pass", "says something specific is unknown or limited", "format")


CHECKS = (_evidence_check, _alternative_check, _assumption_check, _challenge_check, _connection_check, _indicator_check,
          _uncertainty_check)


def assess(record: dict) -> list[dict]:
    """The checks for one assessment version (either register's fields)."""
    return [check(record) for check in CHECKS]


def assess_forecast(forecast: dict) -> list[dict]:
    """The checks for one forecast version, as ``learning.record_forecast`` writes it."""
    statement, criteria = _stems(forecast.get("statement")), str(forecast.get("resolution_criteria") or "")
    if not criteria or not forecast.get("resolve_by"):
        resolution = _result("forecast_resolution", "fail", "no resolution criteria or date", "format")
    elif not _stems(criteria) - statement or not _OBSERVABLE.search(f"{criteria} {forecast.get('resolution_source')}"):
        resolution = _result("forecast_resolution", "weak", "criteria restate the forecast or name nothing observable")
    else:
        resolution = _result("forecast_resolution", "pass", "criteria add something observable and carry a date")
    base = str(forecast.get("base_rate") or "").strip()
    if not base:
        rate = _result("base_rate", "fail", "neither a base rate nor 'not available'", "format")
    elif base.casefold() == "not available":
        rate = _result("base_rate", "pass", "stated as not available", "format")
    elif not re.search(r"\d", base) or not forecast.get("base_rate_source"):
        rate = _result("base_rate", "weak", "no figure or no source")
    else:
        rate = _result("base_rate", "pass", "figure and source recorded; not verified", "format")
    return [resolution, rate]


def assess_outcome(outcome: dict) -> list[dict]:
    """The checks on a commissioned run's findings that ``findings()`` does not make: origins behind each established fact, a
    challenge that says something, and whether anything is left uncertain."""
    out = []
    for n, item in enumerate(outcome.get("findings") or [], 1):
        origins = {urlsplit(e["url"]).netloc.removeprefix("www.") if e.get("url") else e.get("event_id") for e in item.get("evidence") or []}
        if item.get("label") == "established_fact" and len(origins) < 2:
            out.append(_result("evidence_assessment", "weak", f"finding {n}: established fact on a single origin"))
    if outcome.get("findings"):
        out.append(_challenge_check(outcome))
        if not outcome.get("open_questions") and not str(outcome.get("limitations") or "").strip():
            out.append(_result("uncertainty", "fail", "no open question or limitation", "format"))
    return out
