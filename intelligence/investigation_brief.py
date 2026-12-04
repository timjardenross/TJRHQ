"""Contextual section of the daily brief: standing investigations (flag ``BRIEF_INVESTIGATIONS_V1``, default OFF).

State and linked reports come from the investigation register; assessments are append-only versions in the existing judgement
register format, kept beside it, and are printed in the existing judgement layout. Confidence is set by code from the cited
evidence, never by the author. No model is called.

An assessment is shown only when its current version passed evidence review by a named person other than its named author, has not
been retired or rejected, is not past its review date, cites no stored report that is unavailable or not permitted, and at least
one fact was verified by a named reader other than the author. Only such facts are printed as reported. Names are as recorded: this
module cannot establish who a person is, or who or what drafted a record. Any other investigation still appears, with the reason, its question, untested explanations and what is
wanted; none of that is a finding of low risk. The brief carries a short form; the full section is written beside the records for the portal. Reading changes no record.

CLI (the investigation owner's tool; ``--dir`` or ``INTEL_INVESTIGATIONS_DIR``):
  open ID --horizon immediate|emerging|long-term --question TEXT --actor NAME --reason TEXT
  evidence ID --role supports|contradicts|context --actor NAME --reason TEXT EVENT_ID...
  state ID watching|dormant|closed|reopened --actor NAME --reason TEXT
  assess FILE.json --actor NAME      ("reuses": [{"subject", "note"}] names earlier assessments built on; PDB_P3_LEARNING_V1)
  review ID --version N --facts pass|fail --reasoning pass|fail --by NAME
  show
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import uuid
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urldefrag

from intelligence import collection_permissions as permissions
from intelligence import judgement_brief
from intelligence import judgements as jd
from intelligence.investigation_register import (
    HORIZONS,
    ROLES,
    STATES,
    InvestigationRegister,
)

log = logging.getLogger("investigation_brief")

FLAG = "BRIEF_INVESTIGATIONS_V1"
DIR_ENV = "INTEL_INVESTIGATIONS_DIR"
DEFAULT_DIR = "/var/lib/tjrhq/investigations"
MAX_SHOWN, MAX_HISTORY, MAX_VERSIONS = 5, 5, 4
_ORDER = {"immediate": 0, "emerging": 1, "long-term": 2}
MAX_METADATA = 6
_TITLE_ID = re.compile(r"[CF]\d{4}[A-Z]\d{5}")
_REGISTER = "https://www.legislation.gov.au/"
_STATUSES = ("InForce", "Repealed", "Ceased", "NeverEffective")      # the register's own status values; anything else is withheld
METADATA_HEADING = ("- Verified register metadata (identifiers and dates only; content not read; comparison recorded with the case, "
                    "not re-run here; never support for a judgement):")
_REQUIRED = ("assessment", "reasoning", "key_assumption", "uncertainty", "competing_explanation")
_NOT_AVAILABLE = "- NOT AVAILABLE. {why} This is not a finding of low risk."
HEADING = "Investigations"
PREAMBLE = ("Standing questions about public reports. Who or what drafted a record is not established here. Reported facts, judgements, "
            "hypotheses, forecasts and uncertainty are labelled. No linked history or no assessment is not a finding of low risk.")


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def directory() -> Path:
    return Path(os.environ.get(DIR_ENV) or DEFAULT_DIR)


class Store:
    def __init__(self, path: Path | None = None):
        self.dir = Path(path or directory())
        self.register = InvestigationRegister(self.dir)
        self.assessments = jd.Register(self.dir)

    def records(self) -> list[dict]:
        """Every record, or an error: a line that cannot be read must not let an earlier version pass for the current one."""
        records = self.assessments.records()
        if self.assessments.path.exists():
            lines = [x for x in self.assessments.path.read_text(encoding="utf-8").splitlines() if x.strip()]
            if len(lines) != len(records):
                raise ValueError("an assessment record is unreadable")
        return records


def _cases(records: list[dict]) -> dict[str, dict]:
    """Latest case record per investigation: question, untested explanations, evidence wanted, review date."""
    return {r["id"]: r for r in records if r.get("type") == "case"}


def _versions(records: list[dict], investigation_id: str) -> list[dict]:
    return [r for r in records if r.get("type") == "judgement" and r.get("id") == investigation_id]


def _review(records: list[dict], investigation_id: str) -> dict | None:
    """The latest review recorded after the current version: the existing rule that a new version resets the review. A review that
    names a version counts only for that version."""
    found, count = None, 0
    for r in records:
        if r.get("id") != investigation_id:
            continue
        if r.get("type") == "judgement":
            count, found = count + 1, None
        elif r.get("type") == "review" and r.get("version", count) == count:
            found = r
    return found


def _withdrawn(records: list[dict], investigation_id: str) -> str:
    """"retired" or "rejected" when that was recorded after the current version, as the judgement register treats it."""
    out = ""
    for r in records:
        if r.get("id") != investigation_id:
            continue
        if r.get("type") == "judgement":
            out = ""
        elif r.get("type") == "retire":
            out = "retired"
        elif r.get("type") == "adjudication" and r.get("rejected"):
            out = "rejected"
    return out


def _note(records: list[dict], investigation_id: str) -> dict:
    """Publications and verification requirements: the case record, overlaid by the latest case note. A field the latest note states
    replaces the earlier one even when empty."""
    out: dict = {}
    for kind in ("case", "case_note"):
        found = [r for r in records if r.get("type") == kind and r.get("id") == investigation_id]
        if found:
            out.update({k: found[-1][k] or [] for k in ("publications", "to_verify") if k in found[-1]})
    return out


def _independent(name, record: dict) -> bool:
    """A named person who is not the record's named author. With either name missing, independence cannot be established."""
    reader, author = (str(x or "").strip().casefold() for x in (name, record.get("actor")))
    return bool(reader) and bool(author) and reader != author


def _unavailable(record: dict, events: dict[str, dict]) -> bool:
    """A stored report the version cites cannot be read or may not be used. It is never replaced by the author's own description."""
    return any(item.get("event_id") and str(item["event_id"]) not in events
               for item in record.get("evidence") or [] if isinstance(item, dict))


def _verified(fact: dict, record: dict) -> bool:
    """A fact only when a named reader, other than the author, is recorded as having verified it."""
    return _independent(fact.get("verified_by"), record)


def _metadata_row(item) -> tuple[str, str] | None:
    """(start date, line) for a register row that is complete and consistent; None otherwise. Every printed value has a fixed form:
    a title is free text that could carry any claim, so it is never printed."""
    try:
        ref, start = str(item["ref"]), date.fromisoformat(str(item["start"])).isoformat()
        compared = datetime.fromisoformat(str(item["compared_at"])).date().isoformat()
        status, affected = str(item["status"]), item["affected_by"]
        if not (_TITLE_ID.fullmatch(ref) and item["url"] == _REGISTER + ref and status in _STATUSES
                and isinstance(affected, list) and all(_TITLE_ID.fullmatch(str(x)) for x in affected)
                and str(item["method"]).startswith("exact comparison")):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    by = f"; affected by {', '.join(affected)}" if affected else ""
    return start, f"  - {ref}: from {start}; status {status}{by} (compared {compared}) {_REGISTER}{ref}"


def _metadata_lines(records: list[dict], investigation_id: str) -> list[str]:
    """The register rows of the latest case note that states the field, newest start first: an empty or unusable value withdraws the
    earlier rows, which stay on file. Shown whether or not a judgement is accepted."""
    notes = [r for r in records if r.get("type") == "case_note" and r.get("id") == investigation_id and "verified_metadata" in r]
    if not notes:
        return []
    stored = notes[-1]["verified_metadata"]
    if stored and not isinstance(stored, list):
        return ["- Register metadata withheld: the latest record of it is unusable."]
    rows = [_metadata_row(item) for item in stored or []]
    good = sorted((r for r in rows if r), reverse=True)
    withheld = len(rows) - len(good)
    if not good:
        return [f"- Register metadata withheld: {withheld} incomplete or inconsistent row(s)."] if withheld else []
    lines = [METADATA_HEADING, *[line for _, line in good[:MAX_METADATA]]]
    if len(good) > MAX_METADATA:
        lines.append(f"  - {len(good) - MAX_METADATA} earlier register row(s) not shown.")
    if withheld:
        lines.append(f"  - {withheld} row(s) withheld: incomplete or inconsistent.")
    return lines


def roles(history: list) -> dict[str, str]:
    """Event id -> its latest role. Evidence given at opening has no role until someone states one."""
    out = {event: "unclassified" for event in (history[-1].event_ids if history else ())}
    out.update({event: role for version in history for event, role in version.added})
    return out


def load_events(sb_request, event_ids) -> dict[str, dict]:
    """Stored reports by id, as a product may see them. A failed read raises: it is not the same as no record."""
    ids = []
    for value in event_ids:
        try:
            ids.append(str(uuid.UUID(str(value))))
        except ValueError:
            continue                                          # not a platform record: stays unresolved
    if not ids:
        return {}
    rows = sb_request("intelligence_events", f"event_id=in.({','.join(sorted(set(ids)))})&select=event_id,source_id,raw_title,"
                      "raw_summary,canonical_url,published_at,collected_at,intelligence_source_registry(source_name)")
    return {str(r["event_id"]): r for r in permissions.mask_rows(rows)}


def _source(event_id: str, row: dict) -> dict:
    name = (row.get("intelligence_source_registry") or {}).get("source_name") or row.get("source_name") or ""
    return jd._source_record("", {"event_id": event_id, "source_name": name, "title": row.get("raw_title"),
                                  "summary": row.get("raw_summary"), "url": row.get("canonical_url"),
                                  "published_at": row.get("published_at")})


def _dated(row: dict) -> tuple[str, str]:
    """(sort key, label). A collection date is never passed off as publication."""
    if published := str(row.get("published_at") or "")[:10]:
        return published, published
    collected = str(row.get("collected_at") or "")[:10]
    return collected, f"publication date not stated, collected {collected or 'date unknown'}"


def _history_lines(linked: dict[str, str], events: dict[str, dict], counted: bool = True) -> list[str]:
    if not linked:
        return ["- History: none held. No platform report is linked to this investigation."]
    held = sorted((e for e in linked if e in events), key=lambda e: _dated(events[e])[0], reverse=True)
    supporting = [_source(e, events[e]) for e in held if linked[e] == "supports"]
    origins = jd.checks.independent_origins(supporting)[0] if supporting else 0
    said = f"; {origins} independent origin(s) among those marked supporting" if counted else ""
    lines = [f"- History: {len(held)} linked report(s) held{said}."]
    for event in held[:MAX_HISTORY]:
        row, src = events[event], _source(event, events[event])
        url = urldefrag(str(row.get("canonical_url") or ""))[0]
        lines.append(f"  - {_dated(row)[1]} ({linked[event]}) {src['title']} [{src['source']}]{f' {url}' if url else ''}")
    if len(held) > MAX_HISTORY:
        lines.append(f"  - {len(held) - MAX_HISTORY} older linked report(s) not shown.")
    if missing := len(linked) - len(held):
        lines.append(f"  - {missing} linked report(s) cannot be shown (not found or not permitted).")
    return lines


def _evidence(record: dict, events: dict[str, dict]) -> dict[str, dict]:
    """The record's evidence by ref, completed from the stored report where there is one. An entry that names no source, or neither an
    address nor a stored report, supports nothing."""
    out = {}
    for item in record.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        event = str(item.get("event_id") or "")
        row = events.get(event)
        if event and not row:
            continue
        # the platform's own name for a stored report wins over the author's, so confidence cannot be raised by relabelling it
        source = (_source(event, row)["source"] if row else "") or str(item.get("source") or "")
        url = str(item.get("url") or "") or str((row or {}).get("canonical_url") or "")
        if item.get("ref") and source and (url or row):
            out[item["ref"]] = {"ref": item["ref"], "source": source, "url": url, "held": bool(row), "event_id": event,
                                "title": str((row or {}).get("raw_title") or ""), "summary": str((row or {}).get("raw_summary") or "")}
    return out


def _limited(level: str | None, basis: str, record: dict) -> tuple[str | None, str]:
    """An accepted analytical limit on confidence. It can only lower what source independence computes, never raise it, and the
    origin count stays as computed. A limit this code does not understand fails closed: no confidence is shown."""
    limit = record.get("confidence_limit")
    if limit is None or not level:
        return level, basis
    if limit not in ("moderate", "high"):
        return None, f"{basis}; analytical limit not recognised"
    reason = " ".join(str(record.get("confidence_limit_reason") or "").split()) or "reason not recorded"
    return ("moderate" if limit == "moderate" else level), f"{basis}; analytical limit: {reason}"


def _supported(level: str | None, basis: str, record: dict) -> tuple[str | None, str]:
    """Where the accepted record states its own basis of support (origin_basis), no count of independent origins is claimed: the code
    counts source labels, which cannot tell a coordinated or relayed body of evidence from separate ones. This only lowers: never above
    moderate, nothing without an official source, nothing from insufficient evidence, and an unreadable value shows insufficient."""
    if "origin_basis" not in record:
        return level, basis
    stated = record["origin_basis"]
    if not isinstance(stated, str) or not stated.strip():
        return None, "recorded basis of support not readable"
    official = basis.endswith(", official source present")
    shown = (f"no count of independent origins claimed; recorded basis: {' '.join(stated.split())}; "
             f"{'official source present' if official else 'no official source'}")
    return ("moderate" if level and official else None), shown


def _judgement(today: date, record: dict, evidence: dict[str, dict]) -> list[str] | None:
    """The existing judgement layout, for an accepted version. None when no verified fact traces to recorded evidence."""
    facts = []
    for fact in record.get("facts") or []:
        refs = [r for r in (fact.get("refs") or []) if r in evidence]
        if refs and fact.get("text") and _verified(fact, record):
            check = f" (verified by {fact['verified_by']}{'; ' + fact['check'] if fact.get('check') else ''})"
            facts.append({"text": f"{fact['text']}{check}", "refs": refs})
    if not facts:
        return None
    cited = dict.fromkeys(r for f in facts for r in f["refs"])
    sources = [jd._source_record("", {"event_id": r, "source_name": evidence[r]["source"], "title": evidence[r]["title"],
                                      "summary": evidence[r]["summary"], "url": evidence[r]["url"]}) for r in cited]
    level, basis = _limited(*_supported(*jd.confidence_for(sources), record), record)   # set by code; a record can only lower it
    indicators = [{**i, "check_by": f"{i['check_by']} (DATE PASSED)" if str(i["check_by"]) < today.isoformat() else i["check_by"]}
                  for i in record.get("indicators") or []]
    shown = {"area": record.get("area") if record.get("area") in jd.AREAS else "sector", "implications": "none recorded",
             "australian_relevance": "", "first_issued": record.get("run_date"), "change": "unchanged", **record,
             "facts": facts, "evidence": list(evidence.values()), "indicators": indicators, "confidence": level or "insufficient",
             "confidence_basis": basis, "change_reason": "", "connection": None}
    lines = judgement_brief._entry(1, shown, label="")[1:]           # no number or area heading: the investigation heads it
    reason = f": {record['change_reason']}" if record.get("change_reason") else ""
    lines = [f"- Change at this version: {record.get('change', 'not stated')}{reason}." if x.startswith("- Change:") else x
             for x in lines]
    if not level:
        lines[0] = f"- Working hypothesis, not a judgement (evidence insufficient): {record['assessment']}"
    lines = [f"{x} (not held on the platform)" if x.startswith("- Evidence:") and not any(
        e["held"] for e in evidence.values() if x.startswith(f"- Evidence: {e['source']}:") and x.endswith(urldefrag(e["url"])[0]))
        else x for x in lines]
    unread = [f for f in record.get("facts") or [] if f.get("text") and not _verified(f, record)]
    lines += [f"- Needs verification, not relied on: {f['text']}{' (check: ' + f['check'] + ')' if f.get('check') else ''}" for f in unread]
    if withheld := len(record.get("facts") or []) - len(facts) - len(unread):
        lines.append(f"- {withheld} stated fact(s) withheld: no recorded evidence.")
    if record.get("unverified"):
        lines += [f"- Unverified, not relied on: {claim}" for claim in record["unverified"]]
    return lines + _reuse_lines(record)


def _learning():
    """The learning module when ``PDB_P3_LEARNING_V1`` is on, else None: with the flag off it is not even loaded."""
    if os.environ.get("PDB_P3_LEARNING_V1", "").strip().lower() not in ("1", "true", "yes", "on"):
        return None
    # imported here: learning reads this module's registers
    from intelligence import learning

    return learning


def _reuse_lines(record: dict) -> list[str]:
    """The earlier assessments an accepted version says it builds on; [] with the flag off."""
    if not _learning():
        return []
    from intelligence.collection_permissions import excluded_record

    return [f"- Builds on: {x['subject']} version {x['version']} of {x['run_date']}: {x['note']}"
            for x in record.get("reuses") or [] if isinstance(x, dict) and {"subject", "version", "run_date", "note"} <= x.keys() and not excluded_record(x)]


def _assessment_lines(today: date, records: list[dict], history: list, events: dict[str, dict]) -> list[str]:
    investigation_id = history[-1].id
    versions = _versions(records, investigation_id)
    case = _cases(records).get(investigation_id, {})
    why, accepted = "", None
    if not versions:
        why = "no assessment recorded" + ("" if roles(history) else "; no evidence linked")
    else:
        current, number = versions[-1], len(versions)
        review = _review(records, investigation_id)
        if withdrawn := _withdrawn(records, investigation_id):
            why = f"version {number} of {current.get('run_date')} was {withdrawn}"
        elif not review:
            why = f"version {number} of {current.get('run_date')} awaits evidence review"
        elif not (review.get("facts") == "pass" and review.get("reasoning") == "pass"):
            why = f"version {number} of {current.get('run_date')} failed evidence review"
        elif not _independent(review.get("by"), current):
            why = f"version {number} has no review by a named person other than its named author"
        elif _unavailable(current, events):
            why = f"a stored report version {number} cites is unavailable or not permitted"
        elif str(current.get("review_by") or "") < today.isoformat():
            why = f"review date {current.get('review_by')} has passed"
        elif (accepted := _judgement(today, current, _evidence(current, events))) is None:
            why = f"version {number} has no fact verified by a named reader that traces to recorded evidence"
    if accepted:
        lines = [f"- Last assessed {current.get('run_date')}.", *accepted]
        if "register_length" in current:
            later = {e: r for v in history[current["register_length"]:] for e, r in v.added}
        else:
            later = {e: r for v in history if v.at[:19] > str(current.get("at") or "")[:19] for e, r in v.added}
        if later:
            against = sum(1 for r in later.values() if r == "contradicts")
            lines.append(f"- Since this assessment: {len(later)} report(s) added or reclassified ({against} contradicting), not yet "
                         "assessed.")
    else:
        lines = [f"- No accepted judgement: {why}."]
        lines += [f"- Untested explanation (hypothesis): {x}" for x in case.get("explanations") or []]
        note = _note(records, investigation_id)
        named = note.get("publications") or [x for x in (versions[-1].get("evidence") or [] if versions else [])
                                             if isinstance(x, dict) and (not x.get("event_id") or str(x["event_id"]) in events)]
        lines += [f"- Publication, not verified: {x.get('source', 'source not named')}: {x['url']}"
                  for x in named if isinstance(x, dict) and x.get("url")]
        lines += [f"- To verify: {x}" for x in note.get("to_verify") or []]
        if case.get("evidence_wanted"):
            lines.append(f"- Evidence wanted: {case['evidence_wanted']}")
        if review_by := (versions[-1].get("review_by") if versions else case.get("review_by")):
            lines.append(f"- Review by {review_by}.")
    if len(versions) > 1:                                      # how an unaccepted judgement "changed" is itself an assessment
        lines.append("- Version history: " + "; ".join(f"{n}: {v.get('run_date')}{' ' + str(v.get('change', '')) if accepted else ''}"
                                                        for n, v in list(enumerate(versions, 1))[-MAX_VERSIONS:]) + ".")
    return lines


# what the short form keeps from a case: identity, judgement or why there is none, its uncertainty and dates. Nothing is reworded.
_SHORT_KEEPS = ("- Question:", "- Dormant:", "- No accepted judgement:", "- Assessment (judgement):", "- Working hypothesis,",
                "- Confidence:", "- Uncertainty:", "- Change at this version:", "- Since this assessment:", "- Review by ", "- Builds on:")
# counted, never dropped: anything not kept and not named here is counted as a further line
_SHORT_COUNTS = (("- Untested explanation", "untested explanation(s)"), ("- Reported:", "reported fact(s)"),
                 ("- Needs verification", "claim(s) needing verification"), ("- Unverified, not relied on:", "unverified claim(s), not relied on"),
                 ("- Publication, not verified:", "publication(s) not verified"), ("- To verify:", "item(s) to verify"),
                 ("- Evidence wanted:", "note(s) of evidence wanted"), ("- Watch:", "further indicator(s) not yet due"),
                 ("- Evidence:", "evidence link(s)"))
DETAIL_FILE = "detail.txt"
SHORT_NOTE = "Short form. Facts, publications, register rows and history are in the portal at /intelligence-workbench/investigations."


def short_form(lines: list[str]) -> list[str]:
    """The full section cut down by selecting whole lines and counting the rest."""
    out, counts, rows, linked = [PREAMBLE, SHORT_NOTE], {}, 0, ""

    def count(what, number=1):
        counts[what] = counts.get(what, 0) + number

    def close():
        nonlocal rows, linked
        extra = [f"{n} {what}" for what, n in counts.items()]
        if rows:
            extra.append(f"{rows} verified register row(s), identifiers and dates only")
        if linked:
            extra.append(linked)
        if extra:
            out.append(f"- In the portal: {'; '.join(extra)}.")
        counts.clear()
        rows, linked = 0, ""

    for line in lines[1:]:
        if line == f"- {jd.SCREENING_LIMITATION}":
            close()
            out.append(line)
        elif not line:
            close()
            out.append("")
        elif (not line.startswith(("- ", "  ")) or line.startswith(_SHORT_KEEPS) or "(DATE PASSED)" in line
              or "withheld" in line or "cannot be shown" in line
              or line.startswith(("- No investigation", "- NOT AVAILABLE")) or "investigation(s)" in line):
            out.append(line.strip() if line.startswith("  ") else line)
        elif line.startswith("  - "):                                      # register rows and history entries
            if re.match(r"  - [CF]\d{4}[A-Z]\d{5}: ", line):
                rows += 1
            elif more := re.match(r"  - (\d+) earlier register row", line):
                rows += int(more.group(1))
        elif line.startswith("- History:"):
            held = line.removeprefix("- History: ")
            linked = "no linked platform report" if held.startswith(("none held", "0 ")) else held.split(";")[0]
        elif line != METADATA_HEADING:
            count(next((what for prefix, what in _SHORT_COUNTS if line.startswith(prefix)), "further line(s) of analysis or history"))
    close()
    return [x for n, x in enumerate(out) if x or (n and out[n - 1])]


def _write_detail(store: Store, today: date, lines: list[str]) -> bool:
    """The full section for the portal, replaced whole. False when it could not be written."""
    try:
        temporary = store.dir / (DETAIL_FILE + ".tmp")
        fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"date": today.isoformat(), "lines": lines}))
        os.replace(temporary, store.dir / DETAIL_FILE)
        return True
    except OSError as exc:
        log.warning("[investigation-brief] detail not written: %s", type(exc).__name__)
        return False


def section_lines(today: date, sb_request, store: Store | None = None) -> list[str]:
    store = store or Store()
    records = store.records()
    cases = _cases(records)
    histories: dict[str, list] = {}
    for version in store.register.versions():
        histories.setdefault(version.id, []).append(version)
    if cases.keys() - histories.keys():
        raise ValueError("a recorded investigation is not in the register")
    if not histories:
        return [PREAMBLE, "- No investigation is recorded."]
    current = sorted((h for h in histories.values() if h[-1].state != "closed"),
                     key=lambda h: (h[-1].state == "dormant", _ORDER.get(h[-1].horizon, 9), h[-1].id))
    shown = current[:MAX_SHOWN]
    wanted = [e for h in shown for e in roles(h)]
    wanted += [str(item.get("event_id")) for h in shown for v in _versions(records, h[-1].id)[-1:]
               for item in v.get("evidence") or [] if isinstance(item, dict) and item.get("event_id")]
    events = load_events(sb_request, wanted)
    lines = [PREAMBLE]
    for history in shown:
        latest = history[-1]
        question = cases.get(latest.id, {}).get("question") or "not recorded"
        lines += ["", f"{latest.id} ({latest.horizon}; {latest.state})", f"- Question: {question}"]
        if latest.state == "dormant":
            lines.append(f"- Dormant: {latest.reason}")
            continue
        lines += _assessment_lines(today, records, history, events)
        lines += _metadata_lines(records, latest.id)
        versions = _versions(records, latest.id)
        lines += _history_lines(roles(history), events, counted=not (versions and "origin_basis" in versions[-1]))
    if len(current) > len(shown):
        lines += ["", f"- {len(current) - len(shown)} further investigation(s) not shown."]
    if closed := len(histories) - len(current):
        lines += ["", f"- {closed} closed investigation(s)."]
    return [*lines, "", f"- {jd.SCREENING_LIMITATION}"]


def morning_section(today: date, sb_request, store: Store | None = None) -> list[str] | None:
    """The short form for the brief, with the full section written for the portal. None when the flag is off (the brief is then
    unchanged). Never raises: a failure is stated in the section."""
    if not enabled():
        return None
    try:
        store = store or Store()
        lines = section_lines(today, sb_request, store)
        short = short_form(lines)
        if not _write_detail(store, today, lines):
            short[1] = "Short form. The full detail could NOT be written for the portal today."
        return short
    except Exception as exc:  # noqa: BLE001 - the brief must still be produced, and must say what is missing
        log.warning("[investigation-brief] unavailable: %s", type(exc).__name__)
        _write_detail(store or Store(), today, [_NOT_AVAILABLE.format(why="Investigation records or their evidence could not be read.")])
        return [_NOT_AVAILABLE.format(why="Investigation records or their evidence could not be read.")]


# ── owner's tool ──────────────────────────────────────────────────────────────

def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return re.sub(r"\s+", " ", value).strip()


def open_case(store: Store, investigation_id: str, horizon: str, question: str, *, actor: str, reason: str,
              explanations: list[str] | None = None, evidence_wanted: str = "", review_by: str = "") -> None:
    """Open the investigation if the register does not have it, and record (or restate) its case text."""
    record = {"type": "case", "id": investigation_id, "question": _text(question, "question"), "actor": _text(actor, "actor")}
    if explanations:
        record["explanations"] = [_text(x, "explanation") for x in explanations]
    if evidence_wanted:
        record["evidence_wanted"] = _text(evidence_wanted, "evidence wanted")
    if review_by:
        record["review_by"] = date.fromisoformat(review_by).isoformat()
    store.records()
    if not store.register.history(investigation_id):
        store.register.open(investigation_id, horizon, [], actor=actor, reason=reason)
    store.assessments.append([record])


def assess(store: Store, draft: dict, *, actor: str, today: date) -> int:
    """Append a new version in the judgement-record fields; earlier versions are never altered. Returns its number."""
    records = store.records()
    investigation_id = _text(draft.get("id"), "id")
    history = store.register.history(investigation_id)
    if not history or history[-1].state == "closed":
        raise ValueError("assessments are recorded for an investigation that exists and is not closed")
    for key in _REQUIRED:
        _text(draft.get(key), key)
    linked = roles(history)
    evidence = draft.get("evidence") or []
    for item in evidence:
        _text(item.get("ref"), "evidence ref")
        _text(item.get("source"), "evidence source")
        if item.get("event_id") and item["event_id"] not in linked:
            raise ValueError("a stored report cited as evidence is linked to the investigation first")
        if not item.get("event_id"):
            _text(item.get("url"), "evidence address")
    refs = {item["ref"] for item in evidence}
    facts = draft.get("facts") or []
    if not facts or any(not f.get("refs") or not set(f["refs"]) <= refs for f in facts):
        raise ValueError("every fact cites the version's evidence")
    for fact in facts:
        _text(fact.get("text"), "fact text")
    for item in draft.get("indicators") or []:
        _text(item.get("indicator"), "indicator")
        _text(item.get("threshold"), "threshold")
        date.fromisoformat(str(item.get("check_by")))
    if date.fromisoformat(str(draft.get("review_by"))) < today:
        raise ValueError("review_by is in the past")
    earlier = _versions(records, investigation_id)
    change = draft.get("change")
    if change not in jd.CHANGES or (change == "new") != (not earlier):
        raise ValueError("change is 'new' for the first version only; later ones are unchanged, strengthened or weakened")
    if earlier:
        _text(draft.get("change_reason"), "change reason")
    kept = {k: v for k, v in draft.items() if k not in ("type", "at", "version", "actor", "run_date", "confidence", "confidence_basis")}
    if "reuses" in kept and (learning := _learning()):
        kept["reuses"] = learning.reuse_entries(learning.Stores(cases=store), kept["reuses"], investigation_id)
    store.assessments.append([{**kept, "type": "judgement", "version": len(earlier) + 1, "run_date": today.isoformat(), "actor": actor,
                               "register_length": len(history)}])
    return len(earlier) + 1


def review(store: Store, investigation_id: str, version: int, *, facts: str, reasoning: str, by: str) -> None:
    versions = _versions(store.records(), investigation_id)
    if not versions or version != len(versions):
        raise ValueError("only the latest version can be reviewed")
    if _text(by, "reviewer").casefold() == str(versions[-1].get("actor", "")).strip().casefold():
        raise ValueError("an assessment is not reviewed by its author")
    if facts not in ("pass", "fail") or reasoning not in ("pass", "fail"):
        raise ValueError("facts and reasoning are pass or fail")
    store.assessments.append([{"type": "review", "id": investigation_id, "version": version, "facts": facts,
                               "reasoning": reasoning, "by": by}])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="investigation_brief")
    ap.add_argument("--dir")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("open")
    p.add_argument("id")
    p.add_argument("--horizon", required=True, choices=sorted(HORIZONS))
    p.add_argument("--question", required=True)
    p.add_argument("--explanation", action="append")
    p.add_argument("--evidence-wanted", default="")
    p.add_argument("--review-by", default="")
    p = sub.add_parser("evidence")
    p.add_argument("id")
    p.add_argument("--role", required=True, choices=sorted(ROLES))
    p.add_argument("events", nargs="+")
    p = sub.add_parser("state")
    p.add_argument("id")
    p.add_argument("state", choices=sorted(STATES - {"open"}))
    for name in ("open", "evidence", "state"):
        sub.choices[name].add_argument("--actor", required=True)
        sub.choices[name].add_argument("--reason", required=True)
    p = sub.add_parser("assess")
    p.add_argument("file")
    p.add_argument("--actor", required=True)
    p = sub.add_parser("review")
    p.add_argument("id")
    p.add_argument("--version", type=int, required=True)
    p.add_argument("--facts", required=True)
    p.add_argument("--reasoning", required=True)
    p.add_argument("--by", required=True)
    sub.add_parser("show")
    args = ap.parse_args(argv)
    store = Store(args.dir)
    today = datetime.now(jd.TZ).date()
    if args.cmd == "open":
        open_case(store, args.id, args.horizon, args.question, actor=args.actor, reason=args.reason, explanations=args.explanation,
                  evidence_wanted=args.evidence_wanted, review_by=args.review_by)
    elif args.cmd == "evidence":
        events = [str(uuid.UUID(e)) for e in args.events]       # platform record ids only
        store.register.add_evidence(args.id, events, args.role, actor=args.actor, reason=args.reason)
    elif args.cmd == "state":
        store.register.transition(args.id, args.state, actor=args.actor, reason=args.reason)
    elif args.cmd == "assess":
        print(f"version {assess(store, json.loads(Path(args.file).read_text(encoding='utf-8')), actor=args.actor, today=today)}")
    elif args.cmd == "review":
        review(store, args.id, args.version, facts=args.facts, reasoning=args.reasoning, by=args.by)
    else:
        from intelligence import captains_brief as cb
        print("\n".join(section_lines(today, cb._sb_request, store)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
