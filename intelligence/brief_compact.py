"""The delivered form of the morning and end-of-day briefs (flag ``BRIEF_COMPACT_V1``, default OFF).

A pure function of the already-assembled brief: no model, no database, no new judgement. The full brief is still built, stored and
shown in the portal exactly as before, below ``MARKER``; only the part above it is sent. No sentence of an assessment, its confidence,
uncertainty or implications is ever cut: whatever is delivered is delivered with its whole qualification, and brevity comes from the
author writing concisely and from not repeating what is unchanged. If the full text is not the expected shape, ``compose`` returns it
unchanged.
"""
from __future__ import annotations

import logging
import os
import re

from intelligence import attribution
from intelligence.judgement_brief import lead_text

log = logging.getLogger("brief_compact")

FLAG = "BRIEF_COMPACT_V1"
MARKER = "<b>FULL DETAIL (retained here and in the portal; not sent to Telegram)</b>"
MAX_CHANGES = 6
MAX_WATCH = 4
MAX_WATCH_V2 = 8
MAX_STANDING = 4        # standing assessments restated in full; the rest are named
_HEADER = re.compile(r"^<b>(.*)</b>$")
_IDS = re.compile(r" ?\[inc-[^\]]*\]| \[[^\]]*#[0-9a-f]{8}[^\]]*\]")
_SECTION_REF = re.compile(r" \((?:\+\d+ more, )?section \d\)|\(section \d\)")
_JUDGEMENT = re.compile(r"^Judgement \d+ \[([^\]]*)\]")
_INVESTIGATION = re.compile(r"^INV-")


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


V2_FLAG = "BRIEF_COMPACT_V2"          # standing assessments stated, every indicator in the watch, warnings and hazards kept apart; default OFF


def v2(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(V2_FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def delivered_part(text: str) -> str:
    """What is sent, spoken and emailed. A text without the marker is returned unchanged."""
    return text.split(f"\n{MARKER}", 1)[0].rstrip() if f"\n{MARKER}" in text else text


def _clean(line: str) -> str:
    return _SECTION_REF.sub("", _IDS.sub("", line.strip().removeprefix("- "))).strip()


def _sections(text: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    preamble: list[str] = []
    out: list[tuple[str, list[str]]] = []
    for line in text.split("\n"):
        if found := _HEADER.match(line):
            out.append((found.group(1), []))
        else:
            (out[-1][1] if out else preamble).append(line)
    return preamble, out


def _find(sections, *words) -> list[str]:
    return next((body for head, body in sections if any(w.lower() in head.lower() for w in words)), [])


def _field(block: list[str], prefix: str) -> str:
    return next((x[len(prefix):].strip() for x in block if x.startswith(prefix)), "")


def _blocks(lines: list[str], start: re.Pattern) -> tuple[list[list[str]], list[str]]:
    """(blocks opened by ``start`` and closed by a blank line, every other non-blank line)."""
    blocks: list[list[str]] = []
    other: list[str] = []
    inside = False
    for line in lines:
        if start.match(line):
            blocks.append([line])
            inside = True
        elif not line.strip():
            inside = False
        elif inside:
            blocks[-1].append(line)
        else:
            other.append(line)
    return blocks, other


def _qualification(block: list[str]) -> tuple[str, str, str, str]:
    """(assessment, confidence with its basis, uncertainty, assumption), the same from the full and the short form of a judgement."""
    uncertainty = _field(block, "- Uncertainty:")
    assumption = next((x.split(" Assumes: ", 1)[1] for x in block
                       if x.startswith(("- Why (analysis):", "- Uncertainty:")) and " Assumes: " in x), "")
    return (_field(block, "- Assessment (judgement):"), _field(block, "- Confidence:"),
            uncertainty.split(" Alternative explanation: ")[0].split(" Assumes: ")[0], assumption)


def _level(confidence: str) -> str:
    return confidence.split(" (")[0].rstrip(".")


_EXECUTIVE = "- Executive (analysis):"


def _judgements(lines: list[str], previous: str) -> tuple[list[str], str, list[str], list[str]]:
    """(section lines, lead assessment, watch lines, status lines). New or changed judgements are delivered whole; unchanged ones
    are named, not restated."""
    blocks, other = _blocks(lines, _JUDGEMENT)
    written = _field(other, _EXECUTIVE)                     # the editor's synthesis, when the run wrote one, leads
    other = [x for x in other if not x.startswith(_EXECUTIVE)]
    before = {_JUDGEMENT.match(b[0]).group(1): _qualification(b) for b in _blocks(previous.split("\n"), _JUDGEMENT)[0]}
    status = [_clean(x) for x in other if x.startswith(("- ", "No current assessment run", "Assessment run"))
              and not x.startswith("- Information screening") and not x.endswith(": Assessment completed.")]
    shown: list[str] = []
    watch: list[str] = []
    unchanged: list[str] = []
    standing: list[tuple[str, str, str, str]] = []
    lead = ""
    number = 0
    for block in blocks:
        key = _JUDGEMENT.match(block[0]).group(1)
        assessment, confidence, uncertainty, assumption = qualification = _qualification(block)
        area, _, label = block[0].split("] ", 1)[-1].rpartition(" - ")
        if before.get(key) == qualification and not v2():
            review = _field(block, "- Review by ").split(".")[0]
            unchanged.append(f"{area} ({_level(confidence)} confidence" + (f", review {review})" if review else ")"))
            continue
        if before.get(key) == qualification:
            review = _field(block, "- Review by ").split(".")[0]
            since = re.search(r"since (\d{4}-\d{2}-\d{2})", label)
            standing.append((area, assessment, f"{_level(confidence)} confidence" + (f", review {review}" if review else ""), since.group(1) if since else ""))
            watch += [x for x in block if x.startswith("- Watch:")]
            continue
        number += 1
        word = ("Updated" if key in before else "Reassessed" if label.startswith("REASSESSED")
                else "Not reassessed" if label.startswith("STANDING") else "New")
        shown.append(f"{number}. <b>{word} · {area}</b>")
        if number == 1 and not written:
            lead = assessment                                     # carried once, in the executive assessment
        else:
            shown.append(assessment)
        if implications := _field(block, "- Implications (forecast, not fact):"):
            shown.append(f"So what (forecast): {implications}")
        if uncertainty:
            shown.append(f"Limit: {uncertainty}" + (f" Assumes: {assumption}" if assumption else ""))
        shown += [f"Confidence: {confidence}", ""]
        watch += [x for x in block if x.startswith("- Watch:")][: None if v2() else 1]
    if unchanged:
        shown.append(f"• Unchanged since the last brief, not restated: {'; '.join(unchanged)}. Wording and limits are in the portal.")
    # a standing assessment is stated, whole, with its confidence and review date: a name alone tells the reader nothing
    standing.sort(key=lambda x: (not x[2].startswith("high"), x[2]))
    # what the executive already states word for word is not repeated beneath it
    standing = [x for x in standing if not (written and lead_text(x[1]).split(". ")[0].rstrip(".") in written)]
    if standing:
        shown.append("<b>Standing assessments</b> (unchanged since the last brief)")
    for area, assessment, basis, _since in standing[:MAX_STANDING]:
        shown.append(f"• <b>{area}</b> ({basis}): {lead_text(assessment)}")
    if len(standing) > MAX_STANDING:
        shown.append("• Also standing, unchanged: " + "; ".join(f"{a} ({b})" for a, _, b, _s in standing[MAX_STANDING:]) + ". Wording and limits are in the portal.")
    if not (lead or written) and standing:
        lead = f"Standing assessment, {standing[0][0]}: {lead_text(standing[0][1])}"
    return shown, written or lead, watch, status


def _investigations(lines: list[str], previous: str) -> tuple[list[str], list[str]]:
    blocks, other = _blocks(lines, _INVESTIGATION)
    body = lambda b: [x for x in b[1:] if not x.startswith("- Evidence:")]
    before = {b[0].split(" (")[0]: body(b) for b in _blocks(previous.split("\n"), _INVESTIGATION)[0]}
    shown: list[str] = []
    quiet: list[str] = []
    held: list[str] = []
    watch: list[str] = []
    for block in blocks:
        key = block[0].split(" (")[0]
        name = key.removeprefix("INV-")
        assessment, confidence, uncertainty = (_field(block, p) for p in
                                               ("- Assessment (judgement):", "- Confidence:", "- Uncertainty:"))
        uncertainty = uncertainty.split(" Alternative explanation: ")[0]         # alternatives stay in the portal
        flags = [_clean(x) for x in block if x.startswith(("- Since this assessment:", "- No accepted judgement:"))
                 or "(DATE PASSED)" in x or "withheld" in x or "cannot be shown" in x]
        # any difference in the record, not only in its wording: a changed limit or confidence basis is a material change
        changed = before.get(key) != body(block)
        urgent = any(x.startswith(("Since this assessment", "No accepted")) or "DATE PASSED" in x or "withheld" in x for x in flags)
        if changed or urgent:
            shown.append(f"• <b>{name}</b>" + (f": {assessment}" if assessment else ""))
            if uncertainty:
                shown.append(f"  Limit: {uncertainty}")
            if confidence:
                shown.append(f"  Confidence: {confidence}")
            shown += [f"  {x}" for x in flags]
            watch += [x for x in block if x.startswith("- Watch:")][: None if v2() else 1]
        else:
            review = _field(block, "- Review by ").split(".")[0]
            if v2():
                watch += [x for x in block if x.startswith("- Watch:")]
            if v2() and assessment and len(held) < MAX_STANDING:
                held.append(f"• <b>{name}</b> (standing, unchanged" + (f", {_level(confidence)} confidence" if confidence else "")
                            + (f", review {review}" if review else "") + f"): {lead_text(assessment)}")
                continue
            quiet.append(f"{name}" + (f" (review {review})" if review else "")
                         + (f" [{'; '.join(f.rstrip('.') for f in flags)}]" if flags else ""))
    shown += held
    if quiet:
        shown.append(f"• No change: {', '.join(quiet)}.")
    shown += [_clean(x) for x in other if x.startswith(("- NOT AVAILABLE", "- No investigation")) or "investigation(s)" in x]
    return shown, watch


def _developments(sections) -> list[str]:
    changes: list[str] = []
    for line in _find(sections, "MATERIAL CHANGES SINCE", "MATERIAL CHANGES AND EMERGING"):
        if line.startswith(("Patterns:", "Dependencies")):
            break
        if line.startswith("- No material change identified"):
            # scoped: the monitoring rules saw no change; that says nothing about the analyst judgements above
            changes.append(f"• {_clean(line).rstrip('.')} in monitored incidents and regulator actions.")
        elif line.startswith("- "):
            changes.append(f"• {_clean(line)}")
    changes.sort(key=lambda x: x.startswith("• Continuing"))            # what changed is never hidden behind what did not
    local = [x for x in (*_find(sections, "NATIONAL AND SYSTEMIC"), *_find(sections, "PROFESSIONAL AND SECTOR"))]
    # live hazards and open disruptions are warnings: listed whether or not they changed, and never capped
    live = [f"• {_clean(x)}" for x in local if x.startswith("- ") and ("(current hazard;" in x or "(ongoing;" in x
                                                                      or "(partially restored;" in x)]
    live = [re.sub(r"; \d+ reports?; inc-[0-9a-f]{10}\)", ")", x) for x in live]
    decisions = [f"• {_clean(x)}" for x in local if x.startswith("- DECISION")]
    extra = [x for x in dict.fromkeys(live + decisions[:3]) if not any(x[2:60] in c for c in changes)]
    more = len(changes) - MAX_CHANGES
    return changes[:MAX_CHANGES] + ([f"• {more} more change(s) in the full text."] if more > 0 else []) + extra


def _watch(items: list[str], sections) -> list[str]:
    dated = []
    for line in dict.fromkeys(items):
        if found := re.match(r"- Watch: (.*?); trigger: (.*?); check by (\d{4}-\d{2}-\d{2})\.", line):
            dated.append((found.group(3), f"• {found.group(3)}: {found.group(1)} (trigger: {found.group(2)})"))
    monitored = [f"• {_clean(x)}" for x in _find(sections, "OVERNIGHT WATCH", "FORWARD WATCH") if x.startswith("- ")]
    more = len(monitored) - 3
    return ([x for _, x in sorted(dated)][:MAX_WATCH_V2 if v2() else MAX_WATCH] + monitored[:3]
            + ([f"• {more} more watchpoint(s) in the full text."] if more > 0 else []))


def _coverage(preamble_notice: str, sections) -> list[str]:
    lines: list[str] = []
    if preamble_notice:
        lines.append(re.sub(r" ?Collecting: .*?\.(?= [A-Z])", "", preamble_notice))
    bluf = _find(sections, "EXECUTIVE BOTTOM LINE")
    confidence = next((_clean(x).split(": ", 1)[1].rstrip(".") for x in bluf if "onfidence: " in x), "")
    if confidence:
        lines.append(f"Automated monitoring confidence: {confidence}. Each judgement states its own.")
    gaps = (*_find(sections, "UNCERTAINTY AND INTELLIGENCE GAPS", "INTELLIGENCE GAPS"), *_find(sections, "SUPPORTING DETAIL"))
    keep = ("rest on a single", "could not be checked", "is thin today", "Feeds failing", "may be incomplete", "Not enough collection")
    lines += list(dict.fromkeys(_clean(x) for x in gaps if x.startswith("- ") and any(k in x for k in keep)))
    if v2():
        lines.append("Judgements are model-drafted from public sources and checked by a second model pass, not human verified: for your adjudication. "
                     "Evidence, reasoning, alternatives and history: portal brief panel and /intelligence-workbench/investigations.")
        return lines
    lines.append("Judgements are model-drafted from public sources and checked by a second model pass, not human verified: for your adjudication.")
    lines.append("Evidence, reasoning, alternatives and history: portal brief panel (full detail) and /intelligence-workbench/investigations.")
    return lines


def _compose(full: str, previous: str) -> str:
    preamble, sections = _sections(full)
    bluf = _find(sections, "EXECUTIVE BOTTOM LINE")
    if not sections or not bluf:
        raise ValueError("not the expected brief")
    title = f"<b>{sections[0][0]}</b>"
    when = [x for x in sections[0][1] if x.startswith("<i>")][:1]
    # warnings written above the first section (collection notice, late or missed brief, fallback statements)
    loose = [x for x in (*preamble, *sections[0][1]) if x.strip() and not x.startswith("<i>⏱") and x not in when]
    notice = next((re.sub(r"^⚠️ <b>(.*)</b>$", r"\1", x) for x in preamble if x.startswith("⚠️ <b>")), "")
    warnings = [x for x in loose if not x.startswith("⚠️ <b>")]

    found_judgements = _find(sections, "JUDGEMENTS")
    judged, lead, watch, status = _judgements(found_judgements, previous)
    synthesised = bool(_field(found_judgements, _EXECUTIVE))
    investigations, more_watch = _investigations(_find(sections, "INVESTIGATIONS"), previous)

    executive = []
    for line in bluf:
        text = _clean(line)
        if not text or "onfidence:" in text or text.startswith("Regulatory:"):
            continue
        if v2():
            text = text.replace("current hazards:", "hazards detected in collected reporting (not official warnings):")
        text = text.replace("NO MATERIAL CHANGE since", "No material change in monitored incidents and regulator actions since")
        executive.append(f"• {text.replace('Most decision-relevant:', 'Top monitored item:')}")
    if lead:
        pointer = "Limits and confidence: key judgements below." if synthesised else "Limits and confidence: judgement 1."
        executive.insert(0, f"• <b>Analyst:</b> {lead} ({pointer})")
    # official warnings are stated whether or not any are active: "none active" next to a collection gap is not an all-clear
    official = [f"• {_clean(x)}" for _, body in sections for x in body if x.startswith("- Official warnings") and (v2() or "none active" not in x)]
    executive += list(dict.fromkeys(official))

    out = [title, *when, *(["⚠️ Collection is incomplete: a quiet section is not evidence of no change (see Coverage)."] if notice else []),
           *warnings, "", "<b>EXECUTIVE ASSESSMENT</b>", *executive]
    if judged or status:
        out += ["", "<b>KEY JUDGEMENTS</b>", *judged, *status]
    for head, body in (("DEVELOPMENTS AND CHANGES", _developments(sections)),
                       ("WATCH", _watch(watch + more_watch, sections)),
                       ("STANDING INVESTIGATIONS", investigations),
                       ("COVERAGE AND CONFIDENCE", _coverage(notice, sections))):
        if body:
            out += ["", f"<b>{head}</b>", *body]
    # the reader's own capacity and any platform-health warning, as built
    for head, body in sections:
        if "CAPACITY" in head or "PLATFORM HEALTH" in head:
            out += ["", f"<b>{head}</b>", *[x for x in body if x.strip() and not x.startswith("🤖")]]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def compose(full: str, previous: str | None = None) -> str:
    """The text to store: the delivered form, the marker, then the full brief. ``previous``: the last stored brief, used only to tell
    what the reader has already been given. Never raises: on any problem the full brief is returned and sent as before."""
    try:
        short = attribution.with_notice(_compose(full, previous or ""))          # the sent part carries its own attributions
        return f"{short}\n\n{MARKER}\n\n{full}"
    except Exception as exc:  # noqa: BLE001 - a delivery format must never stop or empty the brief
        log.warning("[brief-compact] full brief sent: %s", type(exc).__name__)
        return full
