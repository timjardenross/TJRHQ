"""Comparative and developmental intelligence from held knowledge (flag ``PDB_P3_DEVELOPMENTAL``). No model, no research.

* Structural features: a failure mechanism, dependency, control or condition that a named person records against a reviewed held
  judgement or case, citing that record's own evidence, and that someone else checks. The vocabulary is fixed.
* ``candidates``: pairs of held assessments that share a checked mechanism, dependency or control resting on different documents.
  Wording, sector and organisation are never read for this. Without such structure there are none, and the reason is given.
  A model comparison is a slot for later commissioning and is refused.
* Getting features recorded: ``features worksheet`` writes, for each held record with none, its facts and the evidence they cite beside
  a checkable question per vocabulary entry; a person answers what the evidence states, ``features import`` records the answers (all or
  nothing), ``features queue`` shows a checker each answer beside the cited fact. No wording is read by code.
* Developmental forms (flag ``PDB_P3_DEVELOPMENTAL_FORMS``, with ``PDB_P3_DEVELOPMENTAL``): a transferable lesson with its limits, a
  comparative case, a challenge to a standing assumption, a strategic question with why now and what would change one's mind. At most
  one in seven days, each only when its own bar is met; otherwise nothing.
* Evidence-first lessons, the only lessons offered: single observations are recorded, each checked against the original source text
  (a short quotation the code finds in the file); code composes similarities, differences, failures, successes, contrary and disputed
  evidence from passed observations; the author writes only the question, lesson, conditions and uncertainty; the lesson is checked
  again against the originals; follow-ons and revisions keep their history and stop being offered when what they rest on no longer
  stands. Authoring and checking are done by AI agents from files. That is not independent assurance, and every offered lesson says so.
* Retained knowledge: passed, current observations are kept and listed (``knowledge``) with contrary evidence, safeguards the source
  names, epistemic status, transfer limits and provenance. No lesson is needed, and holding observations offers nothing.
* Transferability record (the earlier format): still readable and checkable, kept as history, never offered.
* Stated interests: only what the principal typed, with source, date and expiry, visible, editable and really deletable. Kept on this
  host; nothing here sends them anywhere. Nothing is inferred.
* One optional developmental item a week. Skipping or ignoring it changes nothing: selection reads what was offered, never what was
  done with it.

    python -m intelligence.comparative candidates
    python -m intelligence.comparative model-compare A B          (refused: not commissioned)
    python -m intelligence.comparative features vocabulary|list
    python -m intelligence.comparative features add SUBJECT KIND KEY --state present|absent --result failure|success|not_shown
                                                  --ref REF [--ref REF] --statement TEXT --author NAME
    python -m intelligence.comparative features worksheet FILE.json
    python -m intelligence.comparative features import FILE.json --author NAME
    python -m intelligence.comparative features queue
    python -m intelligence.comparative observations worksheet|queue FILE.json
    python -m intelligence.comparative observations import FILE.json --author NAME
    python -m intelligence.comparative observations check FILE.json --by NAME --sources MAP.json     (MAP: {url: text file})
    python -m intelligence.comparative observations list
    python -m intelligence.comparative knowledge                  (read-only)
    python -m intelligence.comparative lessons record FILE.json --author NAME
    python -m intelligence.comparative lessons queue FILE.json
    python -m intelligence.comparative lessons check FILE.json --by NAME --sources MAP.json
    python -m intelligence.comparative lessons status
    python -m intelligence.comparative record FILE.json --author NAME
    python -m intelligence.comparative check ID pass|fail --by NAME [--note TEXT]
    python -m intelligence.comparative interests list
    python -m intelligence.comparative interests add "TEXT" --source TEXT [--exclude] [--days N]
    python -m intelligence.comparative interests edit ID [--text TEXT] [--days N]
    python -m intelligence.comparative interests remove ID
    python -m intelligence.comparative skip ITEM
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urldefrag

from core.security import public_agent_route as route
from intelligence import collection_permissions as permissions
from intelligence import investigation_brief as ib
from intelligence import judgement_brief
from intelligence import judgements as jd
from intelligence.ranking.ranker import is_research_source
from intelligence.weekly_evidence import publisher_family

log = logging.getLogger("comparative")

FLAG = "PDB_P3_DEVELOPMENTAL"
FORMS_FLAG = "PDB_P3_DEVELOPMENTAL_FORMS"
QUIET_DAYS, WHY_NOW_DAYS, QUESTION_REPEAT_DAYS, MIN_PUBLISHERS = 7, 14, 56, 2
# one question per vocabulary entry, answered from the cited facts only
CHECKS = {
    "change_introduced_fault": "Does a cited fact state that a change, update or migration introduced the fault?",
    "resource_exhaustion": "Does a cited fact state that capacity, memory, connections or another resource ran out?",
    "fallback_did_not_operate": "Does a cited fact state that a backup, failover or fallback did not operate when needed?",
    "late_detection_or_escalation": "Does a cited fact state that the problem was noticed or escalated late?",
    "known_flaw_exploited": "Does a cited fact state that an already known flaw was exploited?",
    "lessons_not_acted_on": "Does a cited fact state that an earlier finding or recommendation had not been acted on?",
    "shared_third_party_provider": "Does a cited fact name an outside provider that more than one organisation or service relied on?",
    "single_system_without_alternative": "Does a cited fact state that one system carried the function with no alternative?",
    "common_enabling_service": "Does a cited fact name a service (power, network, identity, DNS) that several things needed?",
    "tested_contingency": "Does a cited fact state whether a contingency existed and had been tested?",
    "change_control": "Does a cited fact state whether changes were assessed, staged or reversible?",
    "detection_and_notification": "Does a cited fact state whether detection and notification worked?",
    "supplier_mapping": "Does a cited fact state whether the organisation knew which suppliers it depended on?",
    "segregation_or_isolation": "Does a cited fact state whether systems were separated so that a fault could not spread?",
    "prolonged_outage": "Does a cited fact state that the disruption was prolonged?",
    "threat_faster_than_remediation": "Does a cited fact state that exploitation outpaced the fix?",
    "new_obligation_in_force": "Does a cited fact state that a new obligation had taken effect?",
    "legacy_technology": "Does a cited fact state that old or unsupported technology was involved?",
}
DIR_ENV = "PDB_P3_COMPARATIVE_DIR"
STRENGTHS = ("established", "plausible", "speculative")
TEXT_FIELDS = ("question", "purpose", "existing_knowledge", "context", "conditions", "limits", "uncertainty")
LIST_FIELDS = ("similarities", "differences", "contrary_evidence", "failures", "successes")
EXPIRY_DAYS, MAX_CANDIDATES = 90, 10
# The only structure a comparison may rest on. Fixed here so that a sector, an organisation or a topic word cannot become a feature.
FEATURES = {
    "mechanism": ("change_introduced_fault", "resource_exhaustion", "fallback_did_not_operate", "late_detection_or_escalation",
                  "known_flaw_exploited", "lessons_not_acted_on"),
    "dependency": ("shared_third_party_provider", "single_system_without_alternative", "common_enabling_service"),
    "control": ("tested_contingency", "change_control", "detection_and_notification", "supplier_mapping", "segregation_or_isolation"),
    "condition": ("prolonged_outage", "threat_faster_than_remediation", "new_obligation_in_force", "legacy_technology"),
}
QUALIFYING = ("mechanism", "dependency", "control")                      # a shared condition alone says nothing about how it failed
FEATURE_STATES = ("present", "absent")                                   # absent: the evidence says so, not "none was found"
RESULT_VALUES = ("failure", "success", "not_shown")
NOT_COMMISSIONED = "not commissioned: no model comparison is authorised; nothing was sent"
OPTIONAL = "Optional. Skip it or ignore it: nothing follows from that."
_COMMON = frozenset(["about", "after", "against", "assessment", "australia", "australian", "authority", "before", "being", "between", "could", "critical", "entities", "entity", "evidence", "from", "government", "have", "infrastructure", "into", "judgement", "more", "national", "other", "plausible", "recovery", "remains", "report", "resilience", "risk", "sector", "service", "services", "should", "system", "systems", "their", "there", "these", "this", "those", "through", "under", "whether", "which", "while", "within", "would", "operational", "organisation", "organisations", "provider", "providers", "disruption", "impact", "across", "because", "where"])


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def directory() -> Path:
    return Path(os.environ.get(DIR_ENV) or route.agent_dir() / "comparative")


def store() -> jd.Register:
    return jd.Register(directory())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in _COMMON}


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return " ".join(value.split())


# ── held knowledge, features and candidates ───────────────────────────────────

def _barred(entry: dict) -> bool:
    """Evidence from an excluded publisher, told by label, aggregator suffix or address."""
    name, url = str(entry.get("source") or ""), str(entry.get("url") or "")
    return (permissions.excluded_publisher(name, url=url)
            or permissions.excluded_publisher(publisher_family(name, str(entry.get("title") or ""))))


def _permitted(item: dict) -> bool:
    """A record resting on any excluded publisher is left out whole: its own wording may derive from it."""
    return not any(_barred(e) for e in item.get("evidence") or [] if isinstance(e, dict))


def held_knowledge(judgements: jd.Register | None = None, cases: ib.Store | None = None) -> list[dict]:
    """Reviewed judgements in force and case assessments accepted on facts and reasoning: what a comparison may start from."""
    judgements = judgements or jd.Register()
    passed = judgement_brief._failed_reviews(judgements.records())[1]
    out = [{**j, "origin": "judgement"} for k, j in judgements.state()[0].items() if k in passed]
    try:
        cases = cases or ib.Store()
        records = cases.records()
        history = cases.register.versions()
        for key in ib._cases(records):
            versions = ib._versions(records, key)
            review = ib._review(records, key) or {}
            if (versions and review.get("facts") == "pass" and review.get("reasoning") == "pass"
                    and ib._independent(review.get("by"), versions[-1]) and not ib._withdrawn(records, key)):
                linked = ib.roles([v for v in history if v.id == key])
                out.append({**versions[-1], "origin": "case", "contradicting": sum(r == "contradicts" for r in linked.values())})
    except Exception as exc:  # noqa: BLE001 - judgements alone still compare
        log.warning("cases unavailable: %s", type(exc).__name__)
    return [item for item in out if _permitted(item)]


def _support(item: dict) -> dict[str, dict]:
    """Evidence refs a feature may rest on: those a fact of the accepted version cites (for a case, an independently verified fact)."""
    cited = {r for f in item.get("facts") or [] if item.get("origin") != "case" or ib._verified(f, item) for r in f.get("refs") or []}
    out = {}
    for e in item.get("evidence") or []:
        if not isinstance(e, dict) or e.get("ref") not in cited:
            continue
        url = urldefrag(str(e.get("url") or ""))[0]
        if document := url or str(e.get("event_id") or ""):
            out[e["ref"]] = {"ref": e["ref"], "source": str(e.get("source") or ""), "document": document,
                             "publisher": publisher_family(str(e.get("source") or ""), str(e.get("title") or ""))}
    return out


def add_feature(subject: str, kind: str, key: str, *, state: str, result: str, refs: list[str], statement: str, author: str,
                held: list[dict], register: jd.Register | None = None) -> str:
    """One structural feature of one held record, in the author's words, citing that record's evidence. Unused until checked."""
    item = next((x for x in held if x.get("id") == subject), None)
    if not item:
        raise ValueError("a feature describes a reviewed judgement or case currently held")
    if key not in FEATURES.get(kind, ()):
        raise ValueError("kind and key come from the feature vocabulary")
    if state not in FEATURE_STATES or result not in RESULT_VALUES:
        raise ValueError("state is present or absent; result is failure, success or not_shown")
    support = _support(item)
    if not refs or not set(refs) <= set(support):
        raise ValueError("a feature cites evidence that a fact of this record cites")
    statement = _text(statement, "statement")
    if len(statement) > 300:
        raise ValueError("statement is longer than 300 characters")
    number = f"F-{uuid.uuid4().hex[:8]}"
    (register or store()).append([{"type": "feature", "id": number, "subject": subject, "kind": kind, "key": key, "state": state,
                                   "result": result, "refs": [{"ref": r, "document": support[r]["document"]} for r in dict.fromkeys(refs)],
                                   "statement": statement, "author": _text(author, "author")}])
    return number


# ── getting features recorded ─────────────────────────────────────────────────

def _cited(item: dict, refs: set) -> list[dict]:
    return [{"text": str(f.get("text") or ""), "refs": [r for r in f.get("refs") or [] if r in refs]}
            for f in item.get("facts") or [] if set(f.get("refs") or []) & refs]


def worksheet(held: list[dict], recorded: list[dict] | None = None) -> dict:
    """What a reader needs to record features: each held record with none yet, its facts and citable evidence, and the questions.
    ``answers`` starts empty. Held content only; keep the file on this host."""
    recorded = features() if recorded is None else recorded
    done = {f["subject"] for f in recorded if f["check"] != "fail"}
    out = []
    for item in sorted(held, key=lambda x: str(x.get("id"))):
        support = _support(item)
        if item.get("id") in done or not support:
            continue
        out.append({"subject": item["id"], "title": str(item.get("assessment") or item.get("question") or ""),
                    "facts": _cited(item, set(support)),
                    "evidence": [{"ref": r, "source": e["source"], "document": e["document"]} for r, e in support.items()],
                    "answers": []})
    return {"how_to": "For each record, add to 'answers' only what a cited fact states: {key, state: present|absent, result: "
                      "failure|success|not_shown, refs: [..], statement: one sentence in your own words}. 'absent' means the evidence "
                      "says so, not that nothing was found. Leave a question out when the facts do not answer it.",
            "questions": {f"{kind}:{key}": CHECKS[key] for kind, keys in FEATURES.items() for key in keys},
            "records": out}


class _Collected(list):
    def append(self, rows):                                       # stands in for the register until every answer is valid
        self.extend(rows)

    def __bool__(self):                                           # empty, it must still not be replaced by the real register
        return True


def import_worksheet(sheet: dict, *, author: str, held: list[dict], register: jd.Register | None = None) -> list[str]:
    """Records a filled worksheet's answers, all or nothing. Each is unused until someone else passes it."""
    kinds = {key: kind for kind, keys in FEATURES.items() for key in keys}
    collected, ids = _Collected(), []
    for record_ in sheet.get("records") or []:
        for n, answer in enumerate(record_.get("answers") or [], 1):
            key = str(answer.get("key") or "").split(":")[-1]
            try:
                ids.append(add_feature(record_.get("subject"), kinds.get(key, ""), key, state=answer.get("state"),
                                       result=answer.get("result"), refs=answer.get("refs") or [], statement=answer.get("statement"),
                                       author=author, held=held, register=collected))
            except ValueError as exc:
                raise ValueError(f"{record_.get('subject')} answer {n}: {exc}; nothing was recorded") from None
    if ids:
        (register or store()).append(list(collected))
    return ids


def check_queue(held: list[dict], recorded: list[dict] | None = None) -> list[dict]:
    """Unchecked features, each beside the question it answers and the facts it cites, so a checker can compare them."""
    recorded = features() if recorded is None else recorded
    items = {x.get("id"): x for x in held}
    return [{"id": f["id"], "subject": f["subject"], "question": CHECKS.get(f["key"], ""), "answer": f"{f['state']}; {f['result']}",
             "statement": f["statement"], "cited_facts": _cited(items.get(f["subject"], {}), {r["ref"] for r in f["refs"]}),
             "recorded_by": f["author"]} for f in recorded if not f["check"]]


def _checked(rows: list[dict], kind: str) -> list[dict]:
    checks = {r["id"]: r for r in rows if r.get("type") == "check"}
    return [{**r, "check": (checks.get(r["id"]) or {}).get("result", ""), "checked_by": (checks.get(r["id"]) or {}).get("by", "")}
            for r in rows if r.get("type") == kind]


def features(register: jd.Register | None = None) -> list[dict]:
    """Every feature with its latest check ('' until one is made)."""
    return _checked((register or store()).records(), "feature")


def _usable(held: dict[str, dict], recorded: list[dict]) -> tuple[dict[str, dict], Counter]:
    """{subject: {(kind, key): feature}} for features that passed their check and still match the current accepted evidence."""
    out: dict[str, dict] = {}
    dropped: Counter = Counter()
    latest = {(f["subject"], f["kind"], f["key"]): f for f in recorded if f["check"] != "fail"}
    for (subject, kind, key), f in latest.items():
        support = _support(held[subject]) if subject in held else {}
        if f["check"] != "pass":
            dropped["not yet checked"] += 1
        elif not all((support.get(r["ref"]) or {}).get("document") == r["document"] for r in f["refs"]):
            dropped["record no longer held, or its cited evidence has changed"] += 1
        else:
            out.setdefault(subject, {})[(kind, key)] = {**f, "support": [support[r["ref"]] for r in f["refs"]]}
    return out, dropped


def _quoted(f: dict) -> dict:
    """A feature with its evidence by reference: record, ref, source and address. No publisher text."""
    return {"subject": f["subject"], "feature": f"{f['kind']}:{f['key']}", "state": f["state"], "result": f["result"],
            "statement": f["statement"], "evidence": [f"{f['subject']}#{s['ref']} {s['source']} {s['document']}" for s in f["support"]],
            "recorded_by": f["author"], "checked_by": f["checked_by"], "record": f["id"]}


def _compare(a: dict, b: dict, left: dict, right: dict, today: date) -> tuple[dict | None, str]:
    """(candidate, "") or (None, why this pair is not one)."""
    same = [k for k in sorted(set(left) & set(right)) if left[k]["state"] == right[k]["state"]]
    if not same:
        return None, "no feature is recorded in the same state for both"
    apart = [k for k in same if not {s["document"] for s in left[k]["support"]} & {s["document"] for s in right[k]["support"]}]
    shared = [k for k in apart if k[0] in QUALIFYING]
    if not shared:
        if any(k[0] in QUALIFYING for k in same):
            return None, "the shared feature rests on the same document for both: one observation, not a comparison"
        return None, "only conditions are shared; no mechanism, dependency or control"
    both = [k for k in apart if k in shared or k[0] == "condition"]
    publishers = {s["publisher"] for k in shared for f in (left[k], right[k]) for s in f["support"]}
    differences = []
    for k in sorted((set(left) | set(right)) - set(both)):
        if k in left and k in right:
            note = ("evidenced difference: stated present in one and absent in the other" if left[k]["state"] != right[k]["state"]
                    else "both cite the same document, so it is not counted as shared")
            differences.append({"note": note, "sides": [_quoted(left[k]), _quoted(right[k])]})
        else:
            found, other = (left[k], b) if k in left else (right[k], a)
            differences.append({"note": f"not recorded for {other['id']}; that is not evidence of absence", "sides": [_quoted(found)]})
    every = [_quoted(f) for side in (left, right) for _, f in sorted(side.items())]
    contrary = [d for d in differences if d["note"].startswith("evidenced difference")]
    limits = ["Features are a reader's classification of recorded evidence; code checks the references, not the meaning.",
              "Only these held records were compared; no search for other cases, failures or successes was made."]
    uncertainty = ["Whether anything transfers between the two is not established."]
    for item in (a, b):
        key = item["id"]
        if item.get("uncertainty"):
            uncertainty.append(f"{key} states: {item['uncertainty']}")
        if item.get("competing_explanation"):
            uncertainty.append(f"{key} competing explanation (untested, not evidence): {item['competing_explanation']}")
        if item.get("confidence"):
            limits.append(f"{key} confidence: {item['confidence']}.")
        if str(item.get("review_by") or "9999") < today.isoformat():
            limits.append(f"{key} is past its review date.")
        if item.get("contradicting"):
            contrary.append({"note": f"{key}: {item['contradicting']} linked report(s) are marked contradicting; not read here"})
    if not any(k[0] == "condition" for k in both):
        limits.append("No shared enabling condition is recorded.")
    outcome = any(side[k]["result"] != "not_shown" for k in shared for side in (left, right))
    if not outcome:
        limits.append("Neither side records a failure or success for what is shared: a common concern, not experience to learn from.")
    if len(publishers) < 2:
        limits.append("One publisher: different addresses may restate a single finding about the same matter.")
    plausible = len(publishers) >= 2 and outcome
    return {"pair": [a["id"], b["id"]], "strength": "plausible" if plausible else "speculative",
            "strength_basis": ("shared structure and an outcome, from different documents and publishers; never established by comparison alone"
                               if plausible else "one publisher only, or no outcome recorded for what is shared"),
            "shared": [{"feature": f"{k[0]}:{k[1]}", "state": left[k]["state"], "sides": [_quoted(left[k]), _quoted(right[k])]} for k in both],
            "differences": differences,
            "successes": [f for f in every if f["result"] == "success"] or "none recorded among these features; not searched beyond them",
            "failures": [f for f in every if f["result"] == "failure"] or "none recorded among these features; not searched beyond them",
            "contrary_evidence": contrary or "none recorded in these records; not searched beyond them",
            "limits": limits, "uncertainty": uncertainty, "lessons": "none drawn: a lesson is written and checked in a "
            "transferability record", "model_comparison": NOT_COMMISSIONED}, ""


def candidates(held: list[dict], recorded: list[dict] | None = None, *, today: date | None = None) -> dict:
    """Pairs of held records sharing checked, evidenced structure, with what was refused and, when there is none, why. Unscored."""
    today = today or datetime.now(jd.TZ).date()
    recorded = features() if recorded is None else recorded
    items = {str(x["id"]): x for x in sorted((h for h in held if _permitted(h)), key=lambda x: str(x.get("id")))}
    usable, dropped = _usable(items, recorded)
    described = [k for k in items if k in usable]
    found, refused = [], []
    seen: dict[tuple, list] = {}
    for n, a in enumerate(described):
        for b in described[n + 1:]:
            candidate, why = _compare(items[a], items[b], usable[a], usable[b], today)
            if candidate:
                # the same documents under another record's name are not a further comparison
                basis = tuple(sorted((x["feature"], *sorted(" ".join(sorted(e.split(" ")[-1] for e in side["evidence"]))
                                                            for side in x["sides"])) for x in candidate["shared"]))
                if first := seen.get(basis):
                    refused.append({"pair": [a, b], "why": f"repeats {first[0]} and {first[1]}: the same shared features on the same documents"})
                    continue
                seen[basis] = candidate["pair"]
                found.append(candidate)
            else:
                refused.append({"pair": [a, b], "why": why})
    why_none = ""
    if not found:
        if len(items) < 2:
            why_none = "fewer than two reviewed records are held"
        elif len(described) < 2:
            why_none = (f"{len(described)} of {len(items)} held records have a checked structural feature; two are needed. "
                        "Wording, sector and organisation are not grounds for comparison")
        else:
            why_none = "no pair shares a mechanism, dependency or control resting on different documents"
    return {"candidates": found[:MAX_CANDIDATES], "why_none": why_none, "refused": refused,
            "counts": {"held": len(items), "held_with_features": len(described), "features_recorded": len(recorded),
                       "features_unusable": dict(dropped), "pairs_held": len(items) * (len(items) - 1) // 2,
                       "candidates": len(found), "not_shown": max(0, len(found) - MAX_CANDIDATES)}}


class NotCommissioned(RuntimeError):
    pass


def model_comparison(candidate: dict) -> dict:
    """The slot for a later commissioned model comparison of one candidate. Refused: nothing calls a model."""
    raise NotCommissioned(NOT_COMMISSIONED)


# ── the transferability record ────────────────────────────────────────────────

def validate(draft: dict) -> dict:
    """The record, complete, or ValueError saying what is missing. A field with nothing to report says so and where it was looked for."""
    out = {key: _text(draft.get(key), key) for key in TEXT_FIELDS}
    for key in LIST_FIELDS:
        value = draft.get(key)
        if not isinstance(value, list) or not value:
            raise ValueError(f"{key} is required (if nothing was found, say so and where you looked)")
        out[key] = [_text(x, key) for x in value]
    evidence = draft.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("evidence is required")
    out["evidence"] = []
    for item in evidence:
        entry = {k: _text(item.get(k), f"evidence {k}") for k in ("ref", "source")}
        where = {k: str(item[k]) for k in ("url", "event_id", "record_id") if item.get(k)}
        if not where:
            raise ValueError("evidence needs a url, a stored report or a held record")
        if _barred({**entry, **where}):
            raise ValueError("evidence is from an excluded publisher")
        out["evidence"].append({**entry, **where})
    sources = {e["ref"]: publisher_family(e["source"]) for e in out["evidence"]}
    documents = {e["ref"]: urldefrag(e["url"])[0] if e.get("url") else e.get("event_id") or e.get("record_id") for e in out["evidence"]}
    lessons = draft.get("lessons")
    if not isinstance(lessons, list) or not lessons:
        raise ValueError("at least one lesson is required")
    out["lessons"] = []
    for lesson in lessons:
        text, strength, refs = _text(lesson.get("text"), "lesson"), lesson.get("strength"), lesson.get("refs") or []
        if strength not in STRENGTHS:
            raise ValueError("each lesson is established, plausible or speculative")
        if not set(refs) <= set(sources):
            raise ValueError("a lesson cites this record's evidence")
        if strength == "established" and min(len({sources[r] for r in refs}), len({documents[r] for r in refs})) < 2:
            raise ValueError("an established lesson cites at least two different sources and documents")
        if strength == "plausible" and not refs:
            raise ValueError("a plausible lesson cites evidence; without any it is speculative")
        out["lessons"].append({"text": text, "strength": strength, "refs": list(refs)})
    return out


def record(draft: dict, *, author: str, today: date, register: jd.Register | None = None) -> str:
    fields = validate(draft)
    key = f"T-{today:%Y%m%d}-{uuid.uuid4().hex[:6]}"
    (register or store()).append([{**fields, "type": "transferability", "id": key, "author": _text(author, "author"),
                                   "run_date": today.isoformat()}])
    return key


def records(register: jd.Register | None = None) -> list[dict]:
    """Every transferability record with its latest check ('' until one is made)."""
    return _checked((register or store()).records(), "transferability")


def check(key: str, result: str, *, by: str, note: str = "", register: jd.Register | None = None) -> None:
    """Pass or fail a transferability record or a feature. Not by its author."""
    register = register or store()
    item = next((r for r in [*records(register), *features(register)] if r["id"] == key), None)
    if not item or result not in ("pass", "fail"):
        raise ValueError("check an existing record: pass or fail")
    if _text(by, "checker").casefold() == item["author"].casefold():
        raise ValueError("a record is not checked by its author")
    register.append([{"type": "check", "id": key, "result": result, "by": by.strip(), "note": note[:300]}])


# ── evidence-first lessons ────────────────────────────────────────────────────

LABEL = "AI-authored and AI-checked; not independently or human verified"
FACT_KINDS = ("observed_event", "audit_finding")
KINDS = {"observed_event": "observed event", "audit_finding": "audit finding",
         "stated_obligation": "stated obligation, not an event", "stated_capability": "stated or intended capability, not observed use",
         "opinion": "opinion", "disputed": "disputed"}
STANCES = ("supports", "limits", "contrary")
OUTCOMES = ("failure", "success", "none")
ASPECTS = {key: CHECKS[key] for keys in FEATURES.values() for key in keys}
OBSERVATION_FIELDS = ("subject", "aspect", "claim", "kind", "stance", "outcome", "dispute", "safeguard", "transferability", "source",
                      "url", "locator", "revises")
LESSON_FIELDS = ("question", "lesson", "conditions", "uncertainty", "observations", "parent", "revises")
OBSERVATION_QUESTIONS = {
    "stated": "The source states this claim; no part of it goes beyond what the source says.",
    "single": "It is one claim about one product, system or organisation; nothing is merged.",
    "kind": "The kind is right: intended capability is not given as observed use; an obligation, opinion or proposal is not given as an event.",
    "dispute": "If the text or its footnotes dispute it or give another figure, the kind is 'disputed' and the dispute is stated.",
    "qualified": "No nearby qualification or partial capability that changes it is dropped.",
    "labels": "Subject, aspect, stance, outcome, source name, address and locator are right.",
    "safeguard": ("A recorded safeguard is one the source itself names for this matter, with nothing added; if none is recorded, the "
                  "source names none for it."),
    "transferability": "The transferability limitation claims no more than the source supports; where it cannot be said, 'not established'.",
}
LESSON_QUESTIONS = {
    "within": "The question, lesson, conditions and uncertainty say nothing the listed observations do not support.",
    "sides": "The lesson follows from more than one side, and the differences do not defeat it.",
    "certainty": "Nothing disputed, intended or obligatory is treated as settled or as having happened.",
    "contrary": ("Judged as one whole (lesson, conditions and uncertainty with the attached contrary, limiting and disputed evidence, "
                 "safeguards and transfer limits), the contrary evidence is fairly reflected and no sentence is contradicted by what is "
                 "attached."),
    "omissions": "I read the original sources around each point and found no material contrary or partial evidence left unrecorded.",
    "parent": "If it builds on an earlier lesson, it adds only what its new observations support (true if it builds on none).",
}
NOTHING = "none recorded in the checked observations; that is not evidence there is none"
NOT_RECORDED = "not recorded: made before this was asked"


def _same(subject: str) -> str:
    return " ".join(str(subject).split()).casefold()


def _document(url: str) -> str:
    return urldefrag(str(url))[0]


def _state(register: jd.Register) -> tuple[dict[str, dict], dict[str, dict]]:
    """(observations, lessons) by id, each with its latest check and what has revised it. A failed revision of an observation leaves
    the original standing, so it cannot be used to make contrary evidence disappear; any revision of a lesson withdraws the earlier."""
    rows = register.records()
    checks = {r["id"]: r for r in rows if r.get("type") == "evidence_check"}
    found = []
    for kind in ("observation", "lesson"):
        items = {r["id"]: {**r, "check": (checks.get(r["id"]) or {}).get("result", ""), "checked": checks.get(r["id"]) or {},
                           "revised_by": ""} for r in rows if r.get("type") == kind}
        for r in list(items.values()):
            if r.get("revises") in items and (kind == "lesson" or r["check"] != "fail"):
                items[r["revises"]]["revised_by"] = r["id"]
        found.append(items)
    return found[0], found[1]


def observations(register: jd.Register | None = None) -> list[dict]:
    return list(_state(register or store())[0].values())


def lessons(register: jd.Register | None = None) -> list[dict]:
    return list(_state(register or store())[1].values())


def _optional_id(draft: dict, key: str) -> str:
    return _text(draft[key], key) if draft.get(key) else ""


def _short_text(draft: dict, key: str, limit: int) -> str:
    value = _text(draft.get(key), key)
    if len(value) > limit:
        raise ValueError(f"{key} is longer than {limit} characters")
    return value


def _observation(draft: dict, held: dict[str, dict]) -> dict:
    if unknown := sorted(set(draft) - set(OBSERVATION_FIELDS)):
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    out = {"subject": _short_text(draft, "subject", 120), "claim": _short_text(draft, "claim", 300),
           "source": _short_text(draft, "source", 120), "url": _text(draft.get("url"), "url"),
           "locator": _short_text(draft, "locator", 120)}
    out.update({k: draft.get(k) for k in ("aspect", "kind", "stance")}, outcome=draft.get("outcome") or "none")
    for key, allowed in (("aspect", ASPECTS), ("kind", KINDS), ("stance", STANCES), ("outcome", OUTCOMES)):
        if not isinstance(out[key], str) or out[key] not in allowed:
            raise ValueError(f"{key} is one of: {', '.join(allowed)}")
    if out["outcome"] != "none" and out["kind"] not in FACT_KINDS:
        raise ValueError("only an observed event or an audit finding carries a failure or success")
    dispute = str(draft.get("dispute") or "").strip()
    if (out["kind"] == "disputed") != bool(dispute):
        raise ValueError("a disputed observation states the dispute, and only a disputed one does")
    if dispute:
        out["dispute"] = _short_text(draft, "dispute", 300)
    if str(draft.get("safeguard") or "").strip():
        out["safeguard"] = _short_text(draft, "safeguard", 300)
    out["transferability"] = _short_text(draft, "transferability", 300)             # "not established" is an answer; blank is not
    if _barred({"source": out["source"], "url": out["url"]}):
        raise ValueError("evidence is from an excluded publisher")
    if revises := _optional_id(draft, "revises"):
        old = held.get(revises)
        if not old or old["revised_by"] or _same(old["subject"]) != _same(out["subject"]):
            raise ValueError("a revision names a recorded, unrevised observation about the same subject")
        out["revises"] = revises
    return out


def import_observations(sheet: dict, *, author: str, register: jd.Register | None = None) -> list[str]:
    """Records the authored observations, all or nothing. Each is unused until someone else passes it against the source."""
    register = register or store()
    held = _state(register)[0]
    author, rows = _text(author, "author"), []
    drafts = sheet.get("observations")
    if not isinstance(drafts, list) or not drafts:
        raise ValueError("observations is a non-empty list")
    for n, draft in enumerate(drafts, 1):
        try:
            row = _observation(draft, held)
            if row.get("revises") and any(r.get("revises") == row["revises"] for r in rows):
                raise ValueError("one observation is revised once")
        except ValueError as exc:
            raise ValueError(f"observation {n}: {exc}; nothing was recorded") from None
        rows.append({**row, "type": "observation", "id": f"O-{uuid.uuid4().hex[:8]}", "author": author})
    register.append(rows)
    return [r["id"] for r in rows]


def _source(sources: dict, url: str) -> tuple[str, str]:
    """(whitespace-normalised text, digest of the file) of the original text the checker supplies for this address."""
    path = {_document(k): v for k, v in sources.items()}.get(_document(url))
    if not path:
        raise ValueError(f"no source text file supplied for {_document(url)}")
    data = Path(path).read_bytes()
    return " ".join(data.decode("utf-8", errors="replace").split()), hashlib.sha256(data).hexdigest()


def _verdicts(sheet: dict, items: dict[str, dict], by: str, questions: dict) -> list[tuple[dict, dict, dict]]:
    """(entry, item, check row) for each answered entry. An entry with no result is left unchecked."""
    by = _text(by, "checker")
    out = []
    for entry in sheet.get("checks") or []:
        if not entry.get("result"):
            continue
        item = items.get(entry.get("id"))
        if not item or entry["result"] not in ("pass", "fail"):
            raise ValueError(f"{entry.get('id')}: check an existing record: pass or fail")
        if by.casefold() == item["author"].casefold():
            raise ValueError(f"{item['id']}: a record is not checked by its author")
        note = " ".join(str(entry.get("note") or "").split())[:500]
        if entry["result"] == "pass" and not all((entry.get("answers") or {}).get(k) is True for k in questions):
            raise ValueError(f"{item['id']}: a pass answers every question true: {', '.join(questions)}")
        if entry["result"] == "fail" and not note:
            raise ValueError(f"{item['id']}: a fail says why in note")
        out.append((entry, item, {"type": "evidence_check", "id": item["id"], "result": entry["result"], "by": by, "note": note}))
    if not out:
        raise ValueError("no entry has a result")
    return out


def check_observations(sheet: dict, *, by: str, sources: dict, register: jd.Register | None = None) -> list[str]:
    """Pass or fail observations, all or nothing. A pass needs a quotation that occurs in the supplied original text, and a second
    one for a recorded safeguard. Quotations and the file's digest are kept in this host's register; none is ever part of an offer."""
    register = register or store()
    rows = []
    for entry, item, row in _verdicts(sheet, _state(register)[0], by, OBSERVATION_QUESTIONS):
        if row["result"] == "pass":
            text, digest = _source(sources, item["url"])
            for key in ("anchor", *(["safeguard_anchor"] if item.get("safeguard") else [])):
                quoted = " ".join(str(entry.get(key) or "").split())
                if not 25 <= len(quoted) <= 300 or len(quoted.split()) < 5:
                    raise ValueError(f"{item['id']}: {key} is a quotation of 25 to 300 characters and at least five words")
                if quoted not in text:
                    raise ValueError(f"{item['id']}: the {key} does not occur in the supplied source text")
                row[key] = quoted
            row["source_sha256"] = digest
        rows.append(row)
    register.append(rows)
    return [f"{r['id']} {r['result']}" for r in rows]


def _line(o: dict) -> str:
    kind = KINDS[o["kind"]] + (f": {o['dispute']}" if o.get("dispute") else "")
    return f"{o['subject']}: {o['claim']} [{kind}; {o['source']}, {o['locator']}]"


def _safeguard_line(o: dict) -> str:
    kind = KINDS[o["kind"]] + (f": {o['dispute']}" if o.get("dispute") else "")
    return f"{o['subject']}: {o['safeguard']} [safeguard named by {o['source']}, {o['locator']}; recorded with: {kind}]"


def compose(cited: list[str], held: dict[str, dict]) -> dict:
    """What a lesson rests on, made by code from passed observations. Every passed contrary, limiting or disputed observation about a
    cited subject, and every safeguard recorded for one, is attached whether the author named it or not. ValueError says why the
    observations cannot carry a lesson."""
    if not cited:
        raise ValueError("a lesson names its observations")
    for key in cited:
        o = held.get(key)
        if not o or o["check"] != "pass" or o["revised_by"]:
            raise ValueError(f"{key} is not a passed, current observation")
    subjects = {_same(held[k]["subject"]): held[k]["subject"] for k in cited}
    about = [o for o in held.values() if _same(o["subject"]) in subjects and not o["revised_by"]]
    against = [o for o in about if o["stance"] != "supports" or o["kind"] == "disputed"]
    # an unchecked revision counts too: relabelling contrary evidence as support must not drop it before anyone has looked
    if pending := [o["id"] for o in about if not o["check"] and (o in against or o.get("revises") or o.get("safeguard"))]:
        raise ValueError(f"contrary, limiting, disputed, revised or safeguard observations await a check: {', '.join(pending)}")
    included = [held[k] for k in sorted(set(cited) | {o["id"] for o in against if o["check"] == "pass"})]
    # a safeguard travels with its subject; its observation is evidence of the lesson but adds nothing to the comparison itself
    guarded = [o for o in about if o.get("safeguard") and o["check"] == "pass"]
    attached = [held[k] for k in sorted({o["id"] for o in [*included, *guarded]})]
    facts = [o for o in included if o["kind"] in FACT_KINDS and o["stance"] == "supports"]
    sides = {key: [o for o in facts if _same(o["subject"]) == key] for key in sorted(subjects)}
    if len(sides) < 2:
        raise ValueError("a lesson compares at least two subjects")
    if without := [subjects[key] for key, found in sides.items() if not found]:
        raise ValueError(f"no supporting observed event or audit finding for: {', '.join(without)}")
    aspects = {a: sorted({_same(o["subject"]) for o in facts if o["aspect"] == a}) for a in sorted({o["aspect"] for o in facts})}
    shared = [a for a, who in aspects.items() if len(who) > 1]
    if not shared:
        raise ValueError("no aspect has a supporting event or finding for two subjects")
    similarities = [f"{a.replace('_', ' ')}: " + " / ".join(_line(o) for o in facts if o["aspect"] == a) for a in shared]
    differences = []
    for a, who in aspects.items():
        if a not in shared:
            differences.append(f"{a.replace('_', ' ')} is recorded only for {subjects[who[0]]} (not evidence it is absent elsewhere): "
                               + " / ".join(_line(o) for o in facts if o["aspect"] == a))
        elif len({o["kind"] for o in facts if o["aspect"] == a}) > 1:
            differences.append(f"{a.replace('_', ' ')} rests on different kinds of evidence: " + "; ".join(
                f"{o['subject']}: {KINDS[o['kind']]}" for o in facts if o["aspect"] == a))
    settled = [o for o in included if o["kind"] != "disputed"]
    publishers = {publisher_family(o["source"]) for o in facts}
    plausible = len(publishers) > 1 and len({_document(o["url"]) for o in facts}) > 1
    limits = [f"Only {len(included)} recorded observations were compared; no search for other cases was made.",
              "A quotation found in a source does not show the claim follows from it; that rests on an AI checker."]
    if not plausible:
        limits.append("The supporting events and findings rest on one publisher or one document.")
    return {"observations": [o["id"] for o in attached], "sides": [subjects[k] for k in sides],
            "strength": "plausible" if plausible else "speculative",
            "similarities": similarities, "differences": differences or [NOTHING],
            "failures": [_line(o) for o in settled if o["outcome"] == "failure"] or [NOTHING],
            "successes": [_line(o) for o in settled if o["outcome"] == "success"] or [NOTHING],
            "contrary_evidence": [f"{'Contrary' if o['stance'] == 'contrary' else 'Limits it'}: {_line(o)}"
                                  for o in settled if o["stance"] != "supports"] or [NOTHING],
            "disputed": [f"{_line(o)} ({o['stance']})" for o in included if o["kind"] == "disputed"] or [NOTHING],
            "statements": [_line(o) for o in settled if o["stance"] == "supports" and o["kind"] not in FACT_KINDS],
            "safeguards": [_safeguard_line(o) for o in guarded] or [NOTHING],
            "transferability": list(dict.fromkeys(f"{o['subject']}: {o.get('transferability') or NOT_RECORDED}" for o in attached)),
            "limits": limits,
            "evidence": [{"ref": o["id"], "source": o["source"], "url": o["url"], "locator": o["locator"]} for o in attached]}


def _stands(lesson: dict, held: dict[str, dict], all_lessons: dict[str, dict]) -> str:
    """'' when what the lesson rests on is still as it was written, otherwise why not. Its own check is judged separately."""
    if lesson["revised_by"]:
        return f"revised by {lesson['revised_by']}"
    try:
        now = compose(lesson["cited"], held)
    except ValueError as exc:
        return str(exc)
    if now["observations"] != lesson["observations"]:
        return "the observations about its subjects have changed since it was written: revise it"
    if not _permitted(lesson):
        return "evidence is from an excluded publisher"
    if parent := lesson.get("parent"):
        above = all_lessons.get(parent)
        if not above or above["check"] != "pass":
            return f"builds on {parent}, which is not passed"
        if why := _stands(above, held, all_lessons):
            return f"builds on {parent}, which no longer stands ({why})"
    return ""


def record_lesson(draft: dict, *, author: str, today: date, register: jd.Register | None = None) -> str:
    """The author writes the question, lesson, conditions, uncertainty and names observations; code composes the rest."""
    register = register or store()
    held, all_lessons = _state(register)
    if unknown := sorted(set(draft) - set(LESSON_FIELDS)):
        raise ValueError(f"unknown field(s): {', '.join(unknown)}; everything else is composed from the observations")
    text = {k: _short_text(draft, k, 400) for k in ("question", "lesson", "conditions", "uncertainty")}
    cited = draft.get("observations")
    if not isinstance(cited, list) or not all(isinstance(x, str) for x in cited):
        raise ValueError("observations is a list of observation ids")
    cited = sorted(set(cited))
    made = compose(cited, held)
    parent, revises = _optional_id(draft, "parent"), _optional_id(draft, "revises")
    if revises and (revises not in all_lessons or all_lessons[revises]["revised_by"]):
        raise ValueError("a revision names a recorded, unrevised lesson")
    if parent:
        above = all_lessons.get(parent)
        if parent == revises or not above or above["check"] != "pass" or _stands(above, held, all_lessons):
            raise ValueError("a follow-on builds on a lesson that is currently passed")
        if set(cited) <= set(above["observations"]):
            raise ValueError("a follow-on adds at least one observation its parent does not have")
    key = f"L-{today:%Y%m%d}-{uuid.uuid4().hex[:6]}"
    register.append([{**text, **made, "type": "lesson", "id": key, "cited": cited, "parent": parent, "revises": revises,
                      "author": _text(author, "author"), "run_date": today.isoformat()}])
    return key


def check_lessons(sheet: dict, *, by: str, sources: dict, register: jd.Register | None = None) -> list[str]:
    """Pass or fail lessons, all or nothing. A pass needs every observation's quotation found again in the same original text."""
    register = register or store()
    held, all_lessons = _state(register)
    rows = []
    for _, lesson, row in _verdicts(sheet, all_lessons, by, LESSON_QUESTIONS):
        if row["result"] == "pass":
            if any(held.get(k, {}).get("author", "").casefold() == row["by"].casefold() for k in lesson["observations"]):
                raise ValueError(f"{lesson['id']}: a lesson is not checked by an author of its observations")
            if why := _stands(lesson, held, all_lessons):
                raise ValueError(f"{lesson['id']} cannot pass: {why}")
            for key in lesson["observations"]:
                text, digest = _source(sources, held[key]["url"])
                if digest != held[key]["checked"].get("source_sha256") or held[key]["checked"].get("anchor", "\0") not in text:
                    raise ValueError(f"{lesson['id']}: the source text for {key} is not the one it was checked against: check it again")
            row["sources_sha256"] = sorted({held[k]["checked"]["source_sha256"] for k in lesson["observations"]})
        lesson["check"] = row["result"]                 # a follow-on later in the same sheet sees its parent's verdict
        rows.append(row)
    register.append(rows)
    return [f"{r['id']} {r['result']}" for r in rows]


def lesson_status(register: jd.Register | None = None) -> list[dict]:
    """Every lesson with its history and whether it is offered, and if not why."""
    held, all_lessons = _state(register or store())
    out = []
    for lesson in all_lessons.values():
        if lesson["check"] != "pass":
            why = "failed its check" if lesson["check"] else "not yet checked"
            why += f"; revised by {lesson['revised_by']}" if lesson["revised_by"] else ""
        else:
            why = _stands(lesson, held, all_lessons)
        if not why and lesson["strength"] != "plausible":
            why = "speculative: one publisher or document"
        out.append({"id": lesson["id"], "question": lesson["question"], "check": lesson["check"], "note": lesson["checked"].get("note", ""),
                    "checked_by": lesson["checked"].get("by", ""), "strength": lesson["strength"], "parent": lesson["parent"],
                    "revises": lesson["revises"], "revised_by": lesson["revised_by"], "offerable": not why, "why_not": why})
    return out


def observation_worksheet(register: jd.Register | None = None) -> dict:
    """What an author needs: the rules, the shapes, and what is already recorded with any check notes."""
    register = register or store()
    return {
        "how_to": [
            "Record one claim per observation, about one product, system or organisation, only as the source states it.",
            "Put them under 'observations', then: observations import FILE --author NAME. Someone else checks them.",
            ("Add 'safeguard' only where the source itself names what would have prevented or limited the matter. Always give "
             "'transferability': what limits carrying the point elsewhere, or 'not established'."),
            ("Passed observations are retained knowledge as they stand (see: knowledge). A lesson is optional; do not write one "
             "unless the observations carry it."),
            ("Only observed_event and audit_finding may carry outcome failure or success. A disputed claim or figure is kind disputed "
             "with the dispute stated. Record what limits or counts against a point, and partial capability, as well."),
            "To correct one, add a new observation with 'revises': its id.",
            ("For a lesson, write a lesson file (lesson_shape): lessons record FILE --author NAME. Name observation ids only: code composes "
             "similarities, differences, failures, successes, contrary and disputed evidence and safeguards. Each subject needs a supporting "
             "observed_event or audit_finding, and one aspect must have such support for two subjects."),
            ("A follow-on names 'parent' (a currently passed lesson) and cites at least one observation the parent lacks. A "
             "correction names 'revises'. Leave unused optional fields out."),
        ],
        "observation_shape": {"subject": "short name, spelled identically each time", "aspect": "a key of aspects", "claim": "<=300",
                              "kind": list(KINDS), "stance": list(STANCES), "outcome": list(OUTCOMES), "dispute": "disputed only",
                              "safeguard": "optional, <=300, only as the source names it",
                              "transferability": "required, <=300; 'not established' allowed",
                              "source": "publisher name", "url": "address of the document", "locator": "page or paragraph",
                              "revises": "optional observation id"},
        "lesson_shape": {"question": "", "lesson": "", "conditions": "", "uncertainty": "", "observations": ["O-..."],
                         "parent": "optional L-...", "revises": "optional L-..."},
        "aspects": ASPECTS,
        "recorded": [{k: o.get(k, "") for k in ("id", *OBSERVATION_FIELDS, "check", "revised_by")} | {"note": o["checked"].get("note", "")}
                     for o in observations(register)],
        "lessons": lesson_status(register),
        "observations": [],
    }


def observation_queue(register: jd.Register | None = None) -> dict:
    """Unchecked observations as a form for the checker."""
    return {"how_to": "Open the original source. For each entry set result pass or fail. A pass: copy into 'anchor' a quotation (25-300 "
                      "characters, 5+ words) exactly from the source text file, the same into 'safeguard_anchor' for a recorded safeguard, "
                      "and set every answer true. A fail: say why in note. "
                      "Then: observations check FILE --by NAME --sources MAP.json, MAP being {url: path of the source's text file}.",
            "questions": OBSERVATION_QUESTIONS, "aspects": ASPECTS,
            "checks": [{"id": o["id"], "observation": {k: o.get(k, "") for k in OBSERVATION_FIELDS}, "recorded_by": o["author"],
                        "result": "", "anchor": "", **({"safeguard_anchor": ""} if o.get("safeguard") else {}), "note": "",
                        "answers": dict.fromkeys(OBSERVATION_QUESTIONS)}
                       for o in observations(register) if not o["check"]]}


def lesson_queue(register: jd.Register | None = None) -> dict:
    """Unchecked lessons as a form, with the observations, their anchors and everything else recorded about the same subjects."""
    held, all_lessons = _state(register or store())
    checks = []
    for lesson in all_lessons.values():
        if lesson["check"] or lesson["revised_by"]:
            continue
        subjects = {_same(x) for x in lesson["sides"]}
        shown = {k: lesson[k] for k in ("question", "lesson", "conditions", "uncertainty", "strength", "similarities", "differences",
                                        "failures", "successes", "contrary_evidence", "disputed", "statements", "safeguards",
                                        "transferability", "limits", "parent", "revises") if k in lesson}      # older rows lack some
        checks.append({
            "id": lesson["id"], "lesson_as_composed": shown, "recorded_by": lesson["author"],
            "cannot_pass_because": _stands(lesson, held, all_lessons),
            "parent_lesson": (all_lessons.get(lesson["parent"]) or {}).get("lesson", ""),
            "observations": [{"id": k, "line": _line(held[k]), "url": held[k]["url"], "anchor": held[k]["checked"].get("anchor", ""),
                              "safeguard": held[k].get("safeguard", ""),
                              "safeguard_anchor": held[k]["checked"].get("safeguard_anchor", ""),
                              "transferability": held[k].get("transferability") or NOT_RECORDED}
                             for k in lesson["observations"] if k in held],
            "not_used": [{"id": o["id"], "line": _line(o), "check": o["check"] or "unchecked", "note": o["checked"].get("note", "")}
                         for o in held.values() if _same(o["subject"]) in subjects and o["id"] not in lesson["observations"]],
            "result": "", "note": "", "answers": dict.fromkeys(LESSON_QUESTIONS)})
    return {"how_to": "Read the original sources, not only the anchors. Judge the lesson together with everything attached to it, as a "
                      "reader would receive it. For each entry set result pass (every answer true) or fail (say why in note). Then: lessons check FILE --by NAME --sources MAP.json, with the same source text files.",
            "questions": LESSON_QUESTIONS, "checks": checks}


# ── retained knowledge ────────────────────────────────────────────────────────

def knowledge(register: jd.Register | None = None) -> dict:
    """Passed, current observations by subject and aspect, as held. Reads only: no lesson is needed and nothing is offered. Failed
    and superseded observations are left out; unchecked ones are only named, so that a pending correction is not silent."""
    held = _state(register or store())[0]
    subjects: dict[str, dict] = {}
    for o in sorted(held.values(), key=lambda o: (_same(o["subject"]), o["aspect"], o["id"])):
        if o["check"] != "pass" or o["revised_by"] or _barred(o):
            continue
        group = subjects.setdefault(_same(o["subject"]), {"subject": o["subject"], "aspects": {}})["aspects"].setdefault(
            o["aspect"], {"supporting": [], "contrary_or_limiting": [], "disputed": [], "safeguards": []})
        provenance = {"source": o["source"], "url": o["url"], "locator": o["locator"], "recorded_by": o["author"],
                      "checked_by": o["checked"].get("by", ""), "source_sha256": o["checked"].get("source_sha256", "")}
        side = "disputed" if o["kind"] == "disputed" else "supporting" if o["stance"] == "supports" else "contrary_or_limiting"
        group[side].append({"id": o["id"], "claim": o["claim"], "status": KINDS[o["kind"]], "stance": o["stance"],
                            "outcome": o["outcome"], **({"dispute": o["dispute"]} if o.get("dispute") else {}),
                            "transferability": o.get("transferability") or NOT_RECORDED, "provenance": provenance})
        if o.get("safeguard"):
            group["safeguards"].append({"observation": o["id"], "safeguard": o["safeguard"], "status": KINDS[o["kind"]],
                                        "provenance": provenance})
    return {"label": LABEL,
            "limits": ["Only recorded observations are shown; an empty list is not evidence there is none.",
                       "A quotation found in a source does not show the claim follows from it; that rests on an AI checker."],
            "subjects": list(subjects.values()),
            "awaiting_check": [{"id": o["id"], "subject": o["subject"], "revises": o.get("revises", "")}
                               for o in held.values() if not o["check"] and not o["revised_by"]]}


# ── stated interests ──────────────────────────────────────────────────────────

def _interests_path() -> Path:
    return directory() / "interests.json"


def _load() -> list[dict]:
    try:
        return json.loads(_interests_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []                      # an unreadable or damaged file raises: it is never silently replaced by an empty list


def _save(items: list[dict]) -> None:
    path = _interests_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(items, handle, ensure_ascii=False, indent=1)
    os.replace(temporary, path)


def interests(today: date) -> list[dict]:
    return [{**i, "expired": i["expires"] < today.isoformat()} for i in _load()]


def add_interest(text: str, *, source: str, today: date, exclude: bool = False, days: int = EXPIRY_DAYS) -> str:
    if days < 1:
        raise ValueError("expiry is at least one day ahead")
    key = f"N-{uuid.uuid4().hex[:6]}"
    _save([*_load(), {"id": key, "text": _text(text, "text"), "kind": "exclusion" if exclude else "interest",
                      "source": _text(source, "source"), "added": today.isoformat(),
                      "expires": (today + timedelta(days=days)).isoformat()}])
    return key


def edit_interest(key: str, *, today: date, text: str | None = None, days: int | None = None) -> None:
    items = _load()
    item = next((i for i in items if i["id"] == key), None)
    if not item or (days is not None and days < 1):
        raise ValueError("edit an existing entry; expiry is at least one day ahead")
    if text is not None:
        item["text"] = _text(text, "text")
    if days is not None:
        item["expires"] = (today + timedelta(days=days)).isoformat()
    item["edited"] = today.isoformat()
    _save(items)


def remove_interest(key: str) -> None:
    items = _load()
    if not any(i["id"] == key for i in items):
        raise ValueError("no such entry")
    _save([i for i in items if i["id"] != key])


# ── one optional developmental item a week ────────────────────────────────────

def _week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def forms_enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FORMS_FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def _short(text: object, limit: int = 320) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _why_now(judgement: dict, today: date) -> str:
    """Why this assumption is worth testing now: the judgement was just revised, or one of its indicators falls due. '' otherwise."""
    ran = str(judgement.get("run_date") or "")
    if judgement.get("change_reason") and (today - timedelta(days=WHY_NOW_DAYS)).isoformat() <= ran <= today.isoformat():
        return f"the judgement was revised on {ran}: {judgement['change_reason']}"
    soon = (today + timedelta(days=QUIET_DAYS)).isoformat()
    due = [i for i in judgement.get("indicators") or []
           if isinstance(i, dict) and today.isoformat() <= str(i.get("check_by") or "") <= soon]
    return f"an indicator falls due on {due[0]['check_by']}: {due[0].get('indicator')}" if due else ""


def _lessons(register: jd.Register) -> list[dict]:
    """Evidence-first lessons that passed and still stand. Earlier-format transferability records are never offered."""
    all_lessons = _state(register)[1]
    out = []
    for status in lesson_status(register):
        if not status["offerable"]:
            continue
        r = all_lessons[status["id"]]
        lines = [f"A lesson to consider ({LABEL}): {r['question']}", f"Plausible, not established: {r['lesson']}",
                 f"It may not apply unless: {r['conditions']}", f"Similar: {'; '.join(r['similarities'])}",
                 f"Different: {'; '.join(r['differences'])}", f"Failures: {'; '.join(r['failures'])}",
                 f"Successes: {'; '.join(r['successes'])}", f"Contrary or limiting evidence: {'; '.join(r['contrary_evidence'])}",
                 f"Disputed: {'; '.join(r['disputed'])}",
                 *([f"Stated, not observed: {'; '.join(r['statements'])}"] if r["statements"] else []),
                 *([f"Safeguards the sources name: {'; '.join(r['safeguards'])}"] if r.get("safeguards") else []),
                 *([f"Transfer limits: {'; '.join(r['transferability'])}"] if r.get("transferability") else []),
                 f"Uncertainty: {r['uncertainty']} Limits: {' '.join(r['limits'])}",
                 *([f"Builds on {r['parent']}: {all_lessons[r['parent']]['lesson']}"] if r["parent"] else []),
                 f"Record {r['id']}{', revising ' + r['revises'] if r['revises'] else ''}; checked by {r['checked']['by']}. {LABEL}."]
        out.append({"item": r["id"], "kind": "lesson", "lines": lines, "text": " ".join(lines)})
    return out


def _cases_compared(held: list[dict], register: jd.Register, today: date) -> list[dict]:
    """Only a "plausible" candidate: two publishers and a recorded outcome. A speculative one is not worth an offer."""
    out = []
    for c in candidates(held, features(register), today=today)["candidates"]:
        if c["strength"] != "plausible":
            continue
        shared = c["shared"][0]
        opening = (f"Comparative case: {' and '.join(c['pair'])} share {shared['feature'].split(':')[1].replace('_', ' ')} "
                   f"({shared['state']}), on different documents.")
        lines = [opening,
                 *(f"{side['subject']}: {side['statement']}" for side in shared["sides"]),
                 *(f"Difference: {d['note']} ({d['sides'][0]['feature'].split(':')[1].replace('_', ' ')})" for d in c["differences"][:2]),
                 f"Limits: {' '.join(c['limits'][:2])}", "No lesson is drawn. What would have to be true for one to carry over?"]
        out.append({"item": f"P-{'-'.join(c['pair'])}-{shared['feature']}", "kind": "comparative_case", "lines": lines,
                    "text": " ".join(lines)})
    return out


def _challenges(held: list[dict], today: date) -> list[dict]:
    """A standing assumption with a competing explanation, something that would settle it and a reason to look now."""
    out = []
    for j in held:
        indicators = [i for i in j.get("indicators") or [] if isinstance(i, dict) and i.get("indicator")]
        if not (j.get("assessment") and j.get("key_assumption") and j.get("competing_explanation") and indicators
                and (now := _why_now(j, today))):
            continue
        lines = [f"A standing assumption to challenge: {j['key_assumption']}", f"The view resting on it: {_short(j['assessment'])}",
                 f"The competing explanation: {_short(j['competing_explanation'])}", f"Why now: {_short(now)}",
                 "What would change it: " + "; ".join(f"{i['indicator']} ({i.get('threshold') or 'no threshold stated'})"
                                                      for i in indicators[:3]),
                 f"From {j['id']} (AI assessment)."]
        out.append({"item": f"C-{j['id']}", "kind": "challenge", "lines": lines, "text": " ".join(lines)})
    return out


def _strategic(rows: list[dict], offers: list[dict], today: date) -> list[dict]:
    """A strategic question only when at least two publishers' held items bear on it directly; declined or recently offered ones not."""
    from intelligence import agenda
    from intelligence import discovery_selection as discovery
    from intelligence import requirements as pir

    cfg, decided = discovery.discovery_config(), agenda.question_decisions()
    recent = {r["item"] for r in offers if r["run_date"] > (today - timedelta(days=QUESTION_REPEAT_DAYS)).isoformat()}
    items = discovery.held_items(rows)
    out = []
    for q in cfg["strategic_questions"]:
        if decided.get(q["id"]) in ("declined", "closed") or any(r.startswith(f"{q['id']}@") for r in recent):
            continue
        matcher = [{"id": q["id"], "priority": "X", "terms": q.get("terms", []), "context": q.get("context", [])}]
        bearing, publishers = [], set()
        for item in items:
            if not item["suppressed"] and pir.tag_item({"title": item["title"], "summary": item["summary"]}, matcher).matches:
                # every preprint category is the one server
                family = "arXiv" if item["source"].startswith("arXiv") else publisher_family(item["source"], item["title"])
                if family not in publishers:
                    publishers.add(family)
                    bearing.append(item)
        # two publishers, and not preprints alone
        if len(publishers) < MIN_PUBLISHERS or all(is_research_source(i["source"], i["url"]) for i in bearing):
            continue
        bearing.sort(key=lambda i: is_research_source(i["source"], i["url"]))
        status = "approved by you" if decided.get(q["id"]) == "approved" else "proposed by the AI, not approved"
        lines = [f"A strategic question ({status}): {q['question']}", f"Why it matters: {q['why']}",
                 "Why now: headlines from these publishers touch it (matched by wording, not read or verified): "
                 + "; ".join(f"{i['title']} ({i['source']})" for i in bearing[:3]),
                 "What would change your mind: " + "; ".join(q["would_change_mind"])]
        out.append({"item": f"{q['id']}@{_week(today)}", "kind": "question", "lines": lines, "text": " ".join(lines)})
    return out


def _form_pool(judgements, cases, register: jd.Register, today: date, events, offers: list[dict], taken) -> list[dict]:
    """The strongest form that has something not yet offered and not excluded; held events are read only if nothing else has."""
    held = held_knowledge(judgements, cases)

    def questions() -> list[dict]:
        rows = events() if callable(events) else events
        return _strategic(rows, offers, today) if rows else []

    for build in (lambda: _lessons(register), lambda: _cases_compared(held, register, today), lambda: _challenges(held, today), questions):
        try:
            if found := [p for p in build() if taken(p)]:
                return found
        except Exception as exc:  # noqa: BLE001 - one form failing leaves the others
            log.warning("developmental form unavailable: %s", type(exc).__name__)
    return []


def _pool(judgements: jd.Register | None, cases: ib.Store | None, register: jd.Register) -> list[dict]:
    """Checked evidence-first lessons first, then a competing explanation of a reviewed judgement. Nothing is invented to fill a week."""
    pool = _lessons(register)
    for j in held_knowledge(judgements, cases):
        if j.get("competing_explanation") and j.get("assessment"):
            lines = [f"A view to test: {j['assessment']}", f"The competing explanation: {j['competing_explanation']}"]
            if j.get("key_assumption"):
                lines.append(f"It rests on: {j['key_assumption']}")
            lines.append(f"From {j['id']} (AI assessment).")
            pool.append({"item": f"C-{j['id']}", "kind": "challenge", "lines": lines, "text": " ".join(lines)})
    return pool


def weekly_item(today: date, *, judgements: jd.Register | None = None, cases: ib.Store | None = None,
                register: jd.Register | None = None, events=None) -> dict | None:
    """This week's offer, made once and then fixed. None when there is nothing warranted or it was skipped."""
    register = register or store()
    rows = register.records()
    offers = [r for r in rows if r.get("type") == "offer"]
    this = next((r for r in offers if r["week"] == _week(today)), None)
    if this:
        if any(r.get("type") == "skip" and r.get("item") == this["item"] for r in rows):
            return None
        # a lesson that no longer stands (or an earlier-format one) is not shown again, even on the day it was offered
        if this["kind"] in ("lesson", "comparison") and this["item"] not in {p["item"] for p in _lessons(register)}:
            return None
        return this
    live = [i for i in interests(today) if not i["expired"]]
    excluded = [w for i in live if i["kind"] == "exclusion" if (w := _words(i["text"]))]
    offered = {r["item"] for r in offers}
    def taken(p: dict) -> bool:
        return p["item"] not in offered and not any(w <= _words(p["text"]) for w in excluded)

    if not forms_enabled():
        pool = [p for p in _pool(judgements, cases, register) if taken(p)]
    elif any(r["run_date"] > (today - timedelta(days=QUIET_DAYS)).isoformat() for r in offers):
        return None                                    # a new calendar week alone is not seven days
    else:
        pool = _form_pool(judgements, cases, register, today, events, offers, taken)
    if not pool:
        return None

    def matching(item: dict) -> str:
        return next((i["text"] for i in live if i["kind"] == "interest" and _words(i["text"]) & _words(item["text"])), "")
    # lessons before challenges; within a kind, one that touches a stated interest first. Nothing about past behaviour is read.
    chosen = min(pool, key=lambda p: (p["kind"] != "lesson", not matching(p), p["item"]))
    interest = matching(chosen)
    why = (f"Why this: it touches your stated interest '{interest}'." if interest
           else "Why this: from held assessments; not linked to any stated interest.")
    offer = {"type": "offer", "week": _week(today), "item": chosen["item"], "kind": chosen["kind"], "run_date": today.isoformat(),
             "lines": [*chosen["lines"], why]}
    register.append([offer])
    return offer


def weekly_lines(today: date, **where) -> list[str] | None:
    """Delivery section for the integrator (morning brief only): the week's item on the day it is offered, otherwise None. Off: None."""
    if not enabled():
        return None
    try:
        offer = weekly_item(today, **where)
    except Exception as exc:  # noqa: BLE001 - an optional section never stops a brief
        log.warning("developmental item unavailable: %s", type(exc).__name__)
        return None
    if not offer or offer["run_date"] != today.isoformat():
        return None
    return [f"- {x}" for x in [*offer["lines"], f"{OPTIONAL} To dismiss: skip {offer['item']}"]]


def skip(item: str, register: jd.Register | None = None) -> None:
    (register or store()).append([{"type": "skip", "item": _text(item, "item")}])


def _read(path: str) -> dict:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} holds a JSON object")  # noqa: TRY004 - the command line reports ValueError
    return value


def _evidence_command(args: argparse.Namespace, today: date) -> None:
    observing = args.cmd == "observations"
    if args.action in ("list", "status"):
        print(json.dumps(observations() if observing else lesson_status(), indent=1))
    elif args.action in ("worksheet", "queue"):
        build = observation_worksheet if args.action == "worksheet" else observation_queue if observing else lesson_queue
        sheet = build()
        with open(args.file, "x", encoding="utf-8") as handle:                      # a filled sheet is never overwritten
            json.dump(sheet, handle, ensure_ascii=False, indent=1)
        print(f"written to {args.file}")
    elif args.action == "import":
        print(f"recorded, unchecked: {' '.join(import_observations(_read(args.file), author=args.author))}")
    elif args.action == "record":
        print(record_lesson(_read(args.file), author=args.author, today=today))
    else:
        do = check_observations if observing else check_lessons
        print("\n".join(do(_read(args.file), by=args.by, sources=_read(args.sources))))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="intelligence.comparative")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates")
    sub.add_parser("knowledge")
    p = sub.add_parser("model-compare")
    p.add_argument("a")
    p.add_argument("b")
    p = sub.add_parser("features").add_subparsers(dest="action", required=True)
    p.add_parser("vocabulary")
    p.add_parser("list")
    p.add_parser("queue")
    p.add_parser("worksheet").add_argument("file")
    a = p.add_parser("import")
    a.add_argument("file")
    a.add_argument("--author", required=True)
    a = p.add_parser("add")
    a.add_argument("subject")
    a.add_argument("kind")
    a.add_argument("key")
    a.add_argument("--state", required=True, choices=FEATURE_STATES)
    a.add_argument("--result", required=True, choices=RESULT_VALUES)
    a.add_argument("--ref", action="append", required=True)
    a.add_argument("--statement", required=True)
    a.add_argument("--author", required=True)
    for group, actions in (("observations", ("worksheet", "import", "queue", "check", "list")),
                           ("lessons", ("record", "queue", "check", "status"))):
        g = sub.add_parser(group).add_subparsers(dest="action", required=True)
        for action in actions:
            a = g.add_parser(action)
            if action not in ("list", "status"):
                a.add_argument("file")
            if action in ("import", "record"):
                a.add_argument("--author", required=True)
            if action == "check":
                a.add_argument("--by", required=True)
                a.add_argument("--sources", required=True)
    p = sub.add_parser("record")
    p.add_argument("file")
    p.add_argument("--author", required=True)
    p = sub.add_parser("check")
    p.add_argument("id")
    p.add_argument("result", choices=["pass", "fail"])
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    sub.add_parser("skip").add_argument("item")
    p = sub.add_parser("interests").add_subparsers(dest="action", required=True)
    p.add_parser("list")
    a = p.add_parser("add")
    a.add_argument("text")
    a.add_argument("--source", required=True)
    a.add_argument("--exclude", action="store_true")
    a.add_argument("--days", type=int, default=EXPIRY_DAYS)
    a = p.add_parser("edit")
    a.add_argument("id")
    a.add_argument("--text")
    a.add_argument("--days", type=int)
    p.add_parser("remove").add_argument("id")
    args = ap.parse_args(argv)
    os.umask(0o077)
    today = datetime.now(jd.TZ).date()
    try:
        if args.cmd == "candidates":
            print(json.dumps(candidates(held_knowledge()), indent=1))
        elif args.cmd == "knowledge":
            print(json.dumps(knowledge(), indent=1))
        elif args.cmd == "model-compare":
            model_comparison({"pair": [args.a, args.b]})
        elif args.cmd == "features":
            if args.action == "vocabulary":
                print(json.dumps(FEATURES, indent=1))
            elif args.action == "list":
                print(json.dumps(features(), indent=1))
            elif args.action == "queue":
                print(json.dumps(check_queue(held_knowledge()), indent=1))
            elif args.action == "worksheet":
                sheet = worksheet(held_knowledge())
                with open(args.file, "x", encoding="utf-8") as handle:       # a filled sheet is never overwritten
                    json.dump(sheet, handle, ensure_ascii=False, indent=1)
                print(f"{len(sheet['records'])} records without features written to {args.file}")
            elif args.action == "import":
                ids = import_worksheet(json.loads(Path(args.file).read_text(encoding="utf-8")), author=args.author, held=held_knowledge())
                print(f"{len(ids)} features recorded, unchecked: {' '.join(ids)}")
            else:
                print(add_feature(args.subject, args.kind, args.key, state=args.state, result=args.result, refs=args.ref,
                                  statement=args.statement, author=args.author, held=held_knowledge()))
        elif args.cmd in ("observations", "lessons"):
            _evidence_command(args, today)
        elif args.cmd == "record":
            print(record(json.loads(Path(args.file).read_text(encoding="utf-8")), author=args.author, today=today))
        elif args.cmd == "check":
            check(args.id, args.result, by=args.by, note=args.note)
        elif args.cmd == "skip":
            skip(args.item)
        elif args.action == "add":
            print(add_interest(args.text, source=args.source, today=today, exclude=args.exclude, days=args.days))
        elif args.action == "edit":
            edit_interest(args.id, today=today, text=args.text, days=args.days)
        elif args.action == "remove":
            remove_interest(args.id)
        else:
            for i in interests(today):
                print(f"{i['id']} {i['kind']}{' (expired)' if i['expired'] else ''}: {i['text']} "
                      f"[source: {i['source']}; added {i['added']}; expires {i['expires']}]")
    except (ValueError, OSError, NotCommissioned) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
