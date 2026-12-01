"""The delivered form of the morning and end-of-day briefs (flag ``BRIEF_COMPACT_V1``, default OFF).

A pure function of the already-assembled brief: no model, no database, no new judgement. The full brief is still built, stored and
shown in the portal exactly as before, below ``MARKER``; only the part above it is sent. Every line sent is taken from the full text:
whole lines or whole sentences, never a cut sentence. If the full text is not the expected shape, ``compose`` returns it unchanged.
"""
from __future__ import annotations

import logging
import os
import re

from intelligence import attribution

log = logging.getLogger("brief_compact")

FLAG = "BRIEF_COMPACT_V1"
MARKER = "<b>FULL DETAIL (retained here and in the portal; not sent to Telegram)</b>"
MAX_FULL_JUDGEMENTS = 3
MAX_CHANGES = 6
MAX_WATCH = 4
_HEADER = re.compile(r"^<b>(.*)</b>$")
_IDS = re.compile(r" ?\[inc-[^\]]*\]| \[[^\]]*#[0-9a-f]{8}[^\]]*\]")
_SECTION_REF = re.compile(r" \((?:\+\d+ more, )?section \d\)|\(section \d\)")


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def delivered_part(text: str) -> str:
    """What is sent, spoken and emailed. A text without the marker is returned unchanged."""
    return text.split(f"\n{MARKER}", 1)[0].rstrip() if f"\n{MARKER}" in text else text


def _sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", text.strip(), maxsplit=1)[0]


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


def _confidence(block: list[str]) -> str:
    return _field(block, "- Confidence:").split(" (")[0].rstrip(".")


def _judgements(lines: list[str], previous: str) -> tuple[list[str], str, list[str], list[str]]:
    """(section lines, lead sentence, watch lines, status lines)."""
    blocks, other = _blocks(lines, re.compile(r"^Judgement \d+ \["))
    status = [_clean(x) for x in other if x.startswith(("- ", "No current assessment run", "Assessment run"))
              and not x.startswith("- Information screening") and not x.endswith(": Assessment completed.")]
    shown: list[str] = []
    brief: list[str] = []
    watch: list[str] = []
    lead, full = "", 0
    for block in blocks:
        assessment = _field(block, "- Assessment (judgement):")
        head = block[0].split("] ", 1)[-1]
        area, _, label = head.rpartition(" - ")
        seen = f"- Assessment (judgement): {assessment}" in previous
        if not seen and full < MAX_FULL_JUDGEMENTS:
            full += 1
            lead = lead or _sentence(assessment)
            word = "Reassessed" if label.startswith("REASSESSED") else "Not reassessed" if label.startswith("STANDING") else "New"
            shown += [f"{full}. <b>{word} · {area}</b> ({_confidence(block)} confidence)", assessment]
            if implications := _field(block, "- Implications (forecast, not fact):"):
                shown.append(f"So what (forecast): {_sentence(implications)}")
            if limit := _field(block, "- Uncertainty:"):
                shown.append(f"Limit: {_sentence(limit)}")
            shown.append("")
            watch += [x for x in block if x.startswith("- Watch:")][:1]
        else:
            state = "unchanged since last brief" if seen else "also current"
            brief.append(f"• {_sentence(assessment)} ({_confidence(block)}; {state})")
    return shown + brief, lead, watch, status


def _investigations(lines: list[str], previous: str) -> tuple[list[str], list[str]]:
    blocks, other = _blocks(lines, re.compile(r"^INV-"))
    shown: list[str] = []
    quiet: list[str] = []
    watch: list[str] = []
    for block in blocks:
        name = block[0].split(" (")[0].removeprefix("INV-")
        assessment = _field(block, "- Assessment (judgement):")
        flags = [_clean(x) for x in block if x.startswith(("- Since this assessment:", "- No accepted judgement:"))
                 or "(DATE PASSED)" in x or "withheld" in x or "cannot be shown" in x]
        changed = bool(assessment) and f"- Assessment (judgement): {assessment}" not in previous
        urgent = any(x.startswith(("Since this assessment", "No accepted")) or "DATE PASSED" in x or "withheld" in x for x in flags)
        if changed or urgent:
            shown.append(f"• <b>{name}</b>" + (f" ({_confidence(block)} confidence): {assessment}" if assessment else ""))
            if changed and (limit := _field(block, "- Uncertainty:")):
                shown.append(f"  Limit: {_sentence(limit)}")
            shown += [f"  {x}" for x in flags]
            watch += [x for x in block if x.startswith("- Watch:")][:1]
        else:
            review = _field(block, "- Review by ").split(".")[0]
            quiet.append(f"{name}" + (f" (review {review})" if review else "") + (f" [{'; '.join(f.rstrip(".") for f in flags)}]" if flags else ""))
    if quiet:
        shown.append(f"• No change: {', '.join(quiet)}.")
    shown += [_clean(x) for x in other if x.startswith(("- NOT AVAILABLE", "- No investigation")) or "investigation(s)" in x]
    return shown, watch


def _developments(sections) -> list[str]:
    changes: list[str] = []
    for line in _find(sections, "MATERIAL CHANGES SINCE", "MATERIAL CHANGES AND EMERGING"):
        if line.startswith(("Patterns:", "Dependencies")):
            break
        if line.startswith("- "):
            changes.append(f"• {_clean(line)}")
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
    return ([x for _, x in sorted(dated)][:MAX_WATCH] + monitored[:3]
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
    lines.append("Judgements are model-drafted from public sources, reviewed by a second AI, not human verified: for your adjudication.")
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

    judged, lead, watch, status = _judgements(_find(sections, "JUDGEMENTS"), previous)
    investigations, more_watch = _investigations(_find(sections, "INVESTIGATIONS"), previous)

    executive = []
    for line in bluf:
        text = _clean(line)
        if not text or "onfidence:" in text or text.startswith("Regulatory:"):
            continue
        text = text.replace("NO MATERIAL CHANGE since", "No material change in monitored incidents and regulator actions since")
        executive.append(f"• {text.replace('Most decision-relevant:', 'Top monitored item:')}")
    if lead:
        executive.insert(0, f"• <b>Analyst:</b> {lead}")
    official = [f"• {_clean(x)}" for _, body in sections for x in body if x.startswith("- Official warnings") and "none active" not in x]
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
