"""Content-level classification of investigation and judgement register records (Captain decision 3, 8 Dec 2026).

Each field (and each evidence or document entry) of a record gets ONE class:

* ``independent_reasoning``  - the record's own analysis (assessment, explanations, implications, indicators, questions);
* ``eligible_public``        - evidence from a source on the public allowlist with a public url (``judgements.public_source``);
* ``restricted_publisher``   - evidence from a source the source register marks restricted or for escalation, and anything drawn from it;
* ``protected_private``      - the Principal's own reading, actors, requirements and internal register references;
* ``uncertain``              - provenance not positively established. Fails closed: treated as restricted for any disclosure.
* ``metadata``               - ids, dates, versions, statuses (no content).

Classification describes provenance only. It does NOT authorise external disclosure: every existing withholding control stays in force
until eligibility is separately established (``disclosable`` is True only for metadata, eligible public evidence and reasoning that
shares no 4-word run with non-eligible material in the same record).
"""
from __future__ import annotations

import csv
import os
import re
from collections import Counter

INDEPENDENT = "independent_reasoning"
ELIGIBLE = "eligible_public"
RESTRICTED = "restricted_publisher"
PRIVATE = "protected_private"
UNCERTAIN = "uncertain"
METADATA = "metadata"
CLASSES = (INDEPENDENT, ELIGIBLE, RESTRICTED, PRIVATE, UNCERTAIN, METADATA)

SOURCE_REGISTER = "/var/lib/tjrhq-coordination/shared/source-access-2026-11-29/source-register.csv"
_RESTRICTED_GROUPS = {"restricted", "escalate"}

_METADATA = {"id", "type", "at", "version", "run_date", "review_by", "first_issued", "register_length", "status", "confidence",
             "origin_basis", "availability_checked", "check_by"}
_PRIVATE = {"principal_reading", "actor", "by", "requirements", "accepted_cards", "accepted_revision", "register_records",
            "evidence_gaps_closed"}
_REASONING = {"assessment", "reasoning", "competing_explanation", "implications", "key_assumption", "uncertainty", "change",
              "change_reason", "question", "hypotheses", "explanations", "to_verify", "indicators", "unverified", "confidence_basis",
              "confidence_limit", "confidence_limit_reason", "australian_relevance", "area", "explanation_bearing", "note",
              "evidence_wanted", "reason"}
_SOURCED = {"evidence", "publications", "collected_by_platform", "acquired_documents", "verified_metadata", "forthcoming_versions"}
_WORD = re.compile(r"[a-z0-9]+")


def restricted_sources(path: str = SOURCE_REGISTER) -> set[str]:
    try:
        with open(path, newline="") as fh:
            return {r["source_name"] for r in csv.DictReader(fh) if (r.get("pp_group") or "").strip() in _RESTRICTED_GROUPS}
    except OSError:
        return set()


def source_class(entry: dict, restricted: set[str]) -> str:
    from intelligence import judgements
    name = str(entry.get("source_name") or entry.get("source") or "").strip()
    if name in restricted:
        return RESTRICTED
    eligible, _ = judgements.public_source({"source": name, "url": entry.get("url") or ""})
    return ELIGIBLE if eligible else UNCERTAIN


def _text(value) -> str:
    if isinstance(value, dict):
        return " ".join(_text(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_text(v) for v in value)
    return str(value) if isinstance(value, str) else ""


def _runs(text: str, n: int = 4) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _worst(classes) -> str:
    for c in (PRIVATE, RESTRICTED, UNCERTAIN, ELIGIBLE, INDEPENDENT, METADATA):
        if c in classes:
            return c
    return METADATA


def classify(record: dict, restricted: set[str] | None = None) -> dict:
    """{field: class} plus ``__entries__`` {field: [class per entry]} and ``__disclosable__`` {field: bool}."""
    restricted = restricted_sources() if restricted is None else restricted
    fields: dict[str, str] = {}
    entries: dict[str, list[str]] = {}
    ref_class: dict[str, str] = {}
    for key in _SOURCED & set(record):
        items = record[key] if isinstance(record[key], list) else []
        entries[key] = [source_class(e, restricted) if isinstance(e, dict) else UNCERTAIN for e in items]
        for e, c in zip(items, entries[key]):
            if isinstance(e, dict) and e.get("ref"):
                ref_class[str(e["ref"])] = c
        fields[key] = _worst(entries[key]) if entries[key] else METADATA
    if isinstance(record.get("facts"), list):
        per = []
        for f in record["facts"]:
            refs = f.get("refs") if isinstance(f, dict) else None
            per.append(_worst({ref_class.get(str(r), UNCERTAIN) for r in refs}) if refs else UNCERTAIN)
        entries["facts"] = per
        fields["facts"] = _worst(per) if per else METADATA
    if isinstance(record.get("research_findings"), list):
        entries["research_findings"] = [UNCERTAIN] * len(record["research_findings"])     # no source attribution
        fields["research_findings"] = UNCERTAIN if record["research_findings"] else METADATA
    for key in set(record) - set(fields):
        fields[key] = (METADATA if key in _METADATA else PRIVATE if key in _PRIVATE else INDEPENDENT if key in _REASONING
                       else UNCERTAIN)
    # reasoning that repeats wording from non-eligible material in the same record is not established as independent
    tainted = set()
    for key, cls in fields.items():
        if cls in (RESTRICTED, UNCERTAIN, PRIVATE) and key not in _METADATA:
            tainted |= _runs(_text(record.get(key)))
    for key, cls in list(fields.items()):
        if cls == INDEPENDENT and _runs(_text(record.get(key))) & tainted:
            fields[key] = UNCERTAIN
    disclosable = {k: c in (METADATA, ELIGIBLE, INDEPENDENT) for k, c in fields.items()}
    return {**fields, "__entries__": entries, "__disclosable__": disclosable}


def summary(records: list[dict], restricted: set[str] | None = None) -> dict:
    """Counts only (no text): fields per class, per record type, and records with any non-disclosable content."""
    restricted = restricted_sources() if restricted is None else restricted
    per_class: Counter = Counter()
    per_type: dict[str, Counter] = {}
    withheld = 0
    for r in records:
        c = classify(r, restricted)
        flat = [v for k, v in c.items() if not k.startswith("__")]
        per_class.update(flat)
        per_type.setdefault(str(r.get("type")), Counter()).update(flat)
        withheld += not all(c["__disclosable__"].values())
    return {"records": len(records), "fields": dict(per_class), "by_type": {t: dict(v) for t, v in per_type.items()},
            "records_with_withheld_content": withheld}


if __name__ == "__main__":
    import json
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ.get("INTEL_INVESTIGATIONS_DIR", "/var/lib/tjrhq/investigations"),
                                                                "register.jsonl")
    with open(path) as fh:
        print(json.dumps(summary([json.loads(line) for line in fh if line.strip()]), indent=1))
