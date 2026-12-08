"""Section 2 of the morning brief: current judgements from the existing register (flag ``BRIEF_JUDGEMENTS_V1``, default OFF).

Read only. No model call, no register write, no principal input shown. A judgement appears only if its current version PASSED
evidence review, it is open (not retired or rejected) and it is not past its review date. It stays until that date: one assessed in a
recent run is marked with that date and shown in full; any other is marked STANDING, not reassessed, and shown short. Anything else is
stated as an abstention or as not available; neither is a finding of low risk.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta
from urllib.parse import urldefrag

from intelligence import indicator_ledger as il
from intelligence import judgements as jd

log = logging.getLogger("judgement_brief")

FLAG = "BRIEF_JUDGEMENTS_V1"
MAX_SHOWN = jd.MAX_DAILY
FRESH_DAYS = 1                       # a run from today or yesterday (Melbourne); older is stale
_NOT_AVAILABLE = "- NOT AVAILABLE. {why} This is not an abstention or a finding of low risk."


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def _failed_reviews(records: list[dict]) -> tuple[set[str], set[str]]:
    """(ids whose latest version failed evidence review, ids whose latest version passed). A new version resets the review."""
    failed: set[str] = set()
    passed: set[str] = set()
    for r in records:
        if r.get("type") == "judgement":
            failed.discard(r["id"])
            passed.discard(r["id"])
        elif r.get("type") == "review":
            ok = r.get("facts") == "pass" and r.get("reasoning") == "pass"
            (passed if ok else failed).add(r.get("id"))
            (failed if ok else passed).discard(r.get("id"))
    return failed, passed


def _evidence_links(j: dict) -> list[str]:
    sources = {s["ref"]: s for s in j.get("evidence", [])}
    cited = list(dict.fromkeys([r for f in j["facts"] for r in f["refs"]] + list((j.get("connection") or {}).get("refs", []))))
    return [f"- Evidence: {sources[r]['source']}: {urldefrag(sources[r]['url'])[0]}"
            + (f" (dated {sources[r]['publication_date']})" if sources[r].get("publication_date") else "") for r in cited if r in sources]


def _short(n: int, j: dict, *, label: str) -> list[str]:
    return [f"Judgement {n} [{j['id']}] {jd.AREAS[j['area']]} - {label}",
            f"- Assessment (judgement): {j['assessment']}",
            f"- Confidence: {j['confidence']} ({j['confidence_basis']}).",
            f"- Uncertainty: {j['uncertainty']} Assumes: {j['key_assumption']}",
            *[f"- Watch: {i['indicator']}; trigger: {i['threshold']}; check by {i['check_by']}." for i in j.get("indicators", [])],
            f"- Review by {j['review_by']}. First issued {j['first_issued']}. Evidence review: passed.",
            *_evidence_links(j)]


def _entry(n: int, j: dict, *, label: str) -> list[str]:
    sources = {s["ref"]: s for s in j.get("evidence", [])}
    why = str(j.get("change_reason") or "")
    shown_why = why and jd._gate(jd._unscoped(why), j.get("evidence", []), "so_what")       # the producer does not check this text
    change = f"{j['change']}" + (f": {why}" if shown_why else "")
    lines = [f"Judgement {n} [{j['id']}] {jd.AREAS[j['area']]} - {label}",
             f"- Assessment (judgement): {j['assessment']}",
             *[f"- Reported: {f['text']} [{'; '.join(dict.fromkeys(sources[r]['source'] for r in f['refs'] if r in sources))}]"
               for f in j["facts"]],
             f"- Why (analysis): {j['reasoning']} Assumes: {j['key_assumption']}",
             f"- Confidence: {j['confidence']} ({j['confidence_basis']}).",
             f"- Uncertainty: {j['uncertainty']} Alternative explanation: {j['competing_explanation']}"]
    if j.get("connection"):
        lines.append(f"- Reported connection: {j['connection']['statement']}")
    if j.get("australian_relevance"):
        lines.append(f"- Australian relevance: {j['australian_relevance']}")
    lines += [f"- Implications (forecast, not fact): {j['implications']}",
              f"- Change: {change}.",
              *[f"- Watch: {i['indicator']}; trigger: {i['threshold']}; check by {i['check_by']}." for i in j.get("indicators", [])],
              f"- Review by {j['review_by']}. First issued {j['first_issued']}. Evidence review: passed."]
    return lines + _evidence_links(j)


_QUALIFIER = re.compile(r"\b(?:however|but|although|though|unless|despite|except|yet|while|whereas|only|not|no|never|may|might|unclear|"
                        r"uncertain|limited|unlikely|cannot|without|depends?|rather)\b|n't", re.IGNORECASE)


def lead_text(text: object, most: int = 2) -> str:
    """The sentence an assessment opens with, and the next one when it qualifies or contradicts it (a limit, a contrast, a negation):
    a first sentence alone can say more than the assessment does. Word for word, never reworded."""
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())) if x]
    if not sentences:
        return ""
    kept = [sentences[0]]
    for nxt in sentences[1:most]:
        if _QUALIFIER.search(nxt):
            kept.append(nxt)
    return " ".join(kept)


def _standing_executive(usable: list[dict], issued: set[str], today: date, limit: int = 1000, most: int = 3) -> str:
    """The executive when no synthesis was carried (nothing new passed, or the synthesis was withheld): the first sentence of the
    assessment of up to ``most`` reviewed judgements, word for word, each with its id and how current it is. No model writes it, so
    nothing is added to what the reviewed judgements already say."""
    parts, used = [], 0
    for j in usable:
        sentence = lead_text(j.get("assessment"))
        fresh = j["id"] in issued and j.get("run_date") == today.isoformat()
        part = f"{sentence} [{j['id']}, {'assessed today' if fresh else 'standing since ' + str(j.get('run_date'))}]"
        if sentence and used + len(part) <= limit and len(parts) < most:
            parts.append(part)
            used += len(part) + 1
    if not parts:
        return "- Executive (analysis): none; the reviewed judgements below stand."
    none_new = "" if any(j["id"] in issued and j.get("run_date") == today.isoformat() for j in usable) else "No new judgement passed the checks in this run. "
    return f"- Executive (analysis): {none_new}The position rests on the reviewed assessments below. " + " ".join(parts)


def section_lines(today: date, register: jd.Register, standing_executive: bool = False) -> list[str]:
    records = register.records()
    runs = [r for r in records if r.get("type") == "run"]
    oldest = (today - timedelta(days=FRESH_DAYS)).isoformat()
    recent = [r for r in runs if str(r.get("run_date") or "") >= oldest]
    last = f"The last run was {runs[-1]['run_date']}." if runs else "No run is recorded."
    open_, _rejected = register.state()
    failed, passed = _failed_reviews(records)
    current = [j for j in open_.values() if str(j.get("review_by") or "") >= today.isoformat()]
    usable = [j for j in current if j["id"] in passed]
    drafts = {j["id"] for j in current if j["id"] not in passed and j["id"] not in failed} if jd.dev_drafts_allowed() else set()
    usable += [j for j in current if j["id"] in drafts]
    if not recent and not usable:
        return [_NOT_AVAILABLE.format(why=f"No current assessment run. {last}")]
    run = recent[-1] if recent else {}
    pending = sum(1 for j in current if j["id"] not in passed and j["id"] not in failed and j["id"] not in drafts)
    issued = {i for r in recent for i in r.get("issued") or []}
    usable.sort(key=lambda j: (j["id"] not in issued, {"high": 0, "moderate": 1}.get(j.get("confidence"), 2), j["id"]))
    if recent:
        status = jd.OUTCOMES.get(run.get("outcome"), f"Run status: {run.get('status')}.")
        if run.get("status") == "drafting_unavailable":
            status += " This is not an abstention or a finding of low risk."
        lines = [f"Assessment run {run['run_date']}: {status}"]
    else:
        lines = [f"No current assessment run. {last} The judgements below stand until their review date and have not been reassessed."]
    if os.environ.get("PDB_AGENT_V1", "").strip().lower() in ("1", "true", "yes", "on") and not any(
            r.get("detail") == "autonomous agent" and r.get("run_date") == today.isoformat() for r in runs):
        lines.append("The autonomous agent did not complete a run today. The assessments below are the standing ones.")
    lines.append("Drafted by an AI analyst from public sources and checked by a second AI pass; not human verified, for your adjudication.")
    if drafts:
        lines.append(f"{len(drafts)} judgement(s) marked {jd.DEV_DRAFT_LABEL} passed the automatic claim checks only (development replay).")
    if recent and usable and run.get("executive"):
        lines.append(f"- Executive (analysis): {run['executive']}")
    elif recent and usable and standing_executive:                # the agent's own product only: the morning brief's section is unchanged
        lines.append(_standing_executive(usable, issued, today))
    hypothesis = next((r["hypothesis"] for r in reversed(records) if r.get("type") == "hypothesis" and r.get("run_date") == today.isoformat()), None)
    if standing_executive and recent and hypothesis:
        extra = [*(f"strengthen: {x}" for x in hypothesis.get("strengthen") or []), *(f"weaken: {x}" for x in hypothesis.get("weaken") or [])] or hypothesis.get("indicators") or []
        lines.append(f"- Strategic hypothesis (analytical, to be tested): {hypothesis['statement']} Alternative explanation: {hypothesis['alternative']}"
                     + (f" Would strengthen or weaken it: {'; '.join(extra)}." if extra else ""))
    if recent and run.get("gaps"):
        lines.append("- Requirements today's evidence could not serve: " + "; ".join(str(g) for g in run["gaps"]) + ".")
    if not usable:
        if pending:
            lines.append("- NOT AVAILABLE. No judgement has passed evidence review yet. This is not an abstention or a finding of "
                         "low risk.")
        elif run.get("status") == "drafting_unavailable":
            lines.append("- NOT AVAILABLE. No judgement is open.")
        else:
            lines.append("- ABSTAINED. No judgement is offered: the evidence did not support one that passed the checks. "
                         "This is not a finding of low risk.")
    # the full-detail places go to what was assessed today first, not to whichever judgement was registered earliest
    fresh = [j["id"] for j in usable if j["id"] in issued and j.get("run_date") == today.isoformat()]
    rest = [j["id"] for j in usable if j["id"] in issued and j["id"] not in fresh]
    full_ids = set([*fresh, *rest][:MAX_SHOWN])
    full = 0
    for n, j in enumerate(usable, 1):
        # the autonomous agent runs and reports the same day: what it issued before today is standing, not new
        assessed = j["id"] in issued and (j.get("author") != "pdb-agent" or j.get("run_date") == today.isoformat())
        label = (f"{'NEW' if j.get('change') == 'new' else 'REASSESSED'} {j['run_date']}" if assessed
                 else f"STANDING, not reassessed since {j['run_date']}")
        if j["id"] in drafts:
            label += f", {jd.DEV_DRAFT_LABEL}"
        if assessed and j["id"] in full_ids:
            full += 1
            lines += ["", *_entry(n, j, label=label)]
        else:
            lines += ["", *_short(n, j, label=label)]
    notes = []
    if pending:
        notes.append(f"- {pending} judgement(s) awaiting evidence review are not shown.")
    if held := sum(1 for j in current if j["id"] in failed):
        notes.append(f"- {held} judgement(s) withheld after failing evidence review.")
    # Only reviewed text is printed: a retirement is shown when it is the code's own expiry of a reviewed judgement. The
    # drafter's retirements are unreviewed, and rejected drafts and abstention notes are never quoted: all are only counted.
    since = {r.get("run_date") for r in recent}
    issued_text = {r["id"]: r["assessment"] for r in records if r.get("type") == "judgement"}
    waiting: set[str] = set()
    for r in records:
        if r.get("type") == "retire_proposal":
            waiting.add(r["id"])
        elif r.get("type") in ("judgement", "retire"):
            waiting.discard(r.get("id"))
    retired = [r for r in records if r.get("type") == "retire" and r.get("run_date") in since and r.get("id") in passed]
    notes += [f"- No longer carried, review date passed: {issued_text[r['id']]}" for r in retired
              if r.get("by") == "code" and r.get("id") in issued_text]
    notes += [f"- No longer carried, retirement confirmed by review: {issued_text[r['id']]}" for r in retired
              if r.get("by") == "reviewer" and r.get("id") in issued_text]
    notes += [f"- No longer carried, retired by the agent: {issued_text[r['id']]}" for r in retired
              if r.get("by") == "agent" and r.get("id") in issued_text]
    if shown_waiting := [j["id"] for j in usable if j["id"] in waiting]:
        notes.append(f"- Retirement proposed and awaiting review for: {', '.join(shown_waiting)}.")
    if declined := len(run.get("abstentions") or []):
        notes.append(f"- {declined} further topic(s) not offered as judgements; reasons are in the evaluation record.")
    if ledger_on := il.enabled():
        tracked = il.reader_lines(il.ledger(records, today), passed | drafts, today=today)
    return [*lines, *([""] if notes else []), *notes, *(["", *tracked] if ledger_on and tracked else []),
            "", f"- {jd.SCREENING_LIMITATION}"]


def morning_section(today: date, register: jd.Register | None = None) -> list[str] | None:
    """None when the flag is off (the brief is then unchanged). Never raises: a failure is stated in the section."""
    if not enabled():
        return None
    try:
        return section_lines(today, register or jd.Register())
    except Exception as exc:  # noqa: BLE001 - the brief must still be produced, and must say what is missing
        log.warning("[judgement-brief] unavailable: %s", type(exc).__name__)
        return [_NOT_AVAILABLE.format(why="The judgement register could not be read.")]
