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
* Transferability record: what must be written down before a lesson is treated as transferable, each lesson marked established,
  plausible or speculative; append-only, with a check by someone other than its author.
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
    out = []
    for r in records(register):
        if r["check"] == "pass" and _permitted(r):
            lines = [f"A transferable lesson, with its limits: {r['question']}",
                     *(f"{x['strength'].capitalize()} lesson: {x['text']}" for x in r["lessons"]),
                     f"It may not transfer where: {r['conditions']}", f"Important differences: {'; '.join(r['differences'])}",
                     f"Contrary evidence: {'; '.join(r['contrary_evidence'])}", f"Limits: {r['limits']} Uncertainty: {r['uncertainty']}",
                     f"Record {r['id']}, checked by {r['checked_by']}."]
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
    """Independently checked comparisons first, then a competing explanation of a reviewed judgement. Nothing is invented to fill a week."""
    pool = []
    for r in records(register):
        if r["check"] == "pass" and _permitted(r):
            lines = [f"Comparison to consider: {r['question']}",
                     *(f"{x['strength'].capitalize()} lesson: {x['text']}" for x in r["lessons"]),
                     f"Important differences: {'; '.join(r['differences'])}", f"Contrary evidence: {'; '.join(r['contrary_evidence'])}",
                     f"Limits: {r['limits']} Uncertainty: {r['uncertainty']}",
                     f"Record {r['id']}, checked by {r['checked_by']}."]
            pool.append({"item": r["id"], "kind": "comparison", "lines": lines, "text": " ".join(lines)})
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
        return None if any(r.get("type") == "skip" and r.get("item") == this["item"] for r in rows) else this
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
    # comparisons before challenges; within a kind, one that touches a stated interest first. Nothing about past behaviour is read.
    chosen = min(pool, key=lambda p: (p["kind"] != "comparison", not matching(p), p["item"]))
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="intelligence.comparative")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates")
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
