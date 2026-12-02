"""The delivered form of the morning and evening briefs when ``BRIEF_COMPACT_V2`` is on: two products with different jobs, one record.

Morning: prepare the reader for the day. Evening: close the day out against the morning. Both are a pure function of the already-assembled
full brief and the last stored one (no model, no database, no new judgement): they choose, order and label what the record already says.
Internal identifiers, validation wording and the complete indicator and evidence lists stay in the full text retained below the marker."""
from __future__ import annotations

import re

from intelligence import brief_compact as bc
from intelligence.judgement_brief import lead_text

_PLACEHOLDER = re.compile(r"\b(?:thing|foo|bar|baz|todo|tbd|lorem|ipsum|xxx|placeholder|dummy|sample|n/?a)\b", re.IGNORECASE)
_DATE_TEXT = re.compile(r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*(?:\s+\d{4})?\b|\b\d{4}-\d{2}-\d{2}\b")
_COUNTS = re.compile(r"service disruptions open: (\d+).*?hazards[^:]*: (\d+)")
_TITLE_DATE = re.compile(r"(\d{1,2} [A-Z][a-z]+ \d{4})")
_RESTORE = re.compile(r"^Restoration:\s*(.*?)(?:\.\s*Next check:|$)")
_WATCH = re.compile(r"- Watch: (.*?); trigger: (.*?); check by (\d{4}-\d{2}-\d{2})\.")
_AREA_ORDER = {"Australian national and systemic resilience": 0, "Professional and sector resilience": 1}
MAX_NEW = 5
MAX_STANDING_MORNING = 3
MAX_TRIGGERS = 5


def _first(text: str) -> str:
    return next((x for x in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())) if x), "")


def usable_record(text: str) -> bool:
    """False for a malformed or placeholder operational record, e.g. 'Restoration: Thing': a record needs a named subject of some substance."""
    body = bc._clean(text).removeprefix("•").strip()
    found = _RESTORE.match(body)
    subject = found.group(1) if found else body
    words = re.findall(r"[A-Za-z]{2,}", re.sub(r"\([^)]*\)", "", subject))
    if found and len(words) < 2:
        return False
    return bool(words) and not (len(words) <= 2 and _PLACEHOLDER.search(subject))


def _level(confidence: str) -> str:
    return bc._level(confidence) or "unstated"


def _items(lines: list[str], previous: str) -> list[dict]:
    blocks, _ = bc._blocks(lines, bc._JUDGEMENT)
    before = {bc._JUDGEMENT.match(b[0]).group(1): bc._qualification(b) for b in bc._blocks(previous.split("\n"), bc._JUDGEMENT)[0]}
    out = []
    for block in blocks:
        key = bc._JUDGEMENT.match(block[0]).group(1)
        assessment, confidence, uncertainty, _assumption = quality = bc._qualification(block)
        area, _, label = block[0].split("] ", 1)[-1].rpartition(" - ")
        if key in before:
            status = "standing" if before[key] == quality else "changed"
        else:
            status = "standing" if label.startswith("STANDING") else "changed" if label.startswith("REASSESSED") else "new"
        since = re.search(r"(\d{4}-\d{2}-\d{2})", label)
        watch = [m.groups() for x in block if (m := _WATCH.match(x))]
        out.append({"area": area, "status": status, "assessment": assessment, "confidence": _level(confidence), "limit": uncertainty,
                    "implication": bc._field(block, "- Implications (forecast, not fact):"), "relevance": bc._field(block, "- Australian relevance:"),
                    "since": since.group(1) if since else "", "watch": watch})
    out.sort(key=lambda j: ({"new": 0, "changed": 1, "standing": 2}[j["status"]], {"high": 0, "moderate": 1}.get(j["confidence"], 2),
                            _AREA_ORDER.get(j["area"], 2)))
    return out


def _statement(j: dict, full: bool) -> list[str]:
    tag = {"new": "New", "changed": "Changed", "standing": "Standing"}[j["status"]]
    if j["status"] == "standing":
        fresh = f"since {j['since']}; " if j["since"] else ""
        return [f"• <b>{tag} · {j['area']}</b> ({fresh}{j['confidence']} confidence): {lead_text(j['assessment'])}"]
    lines = [f"• <b>{tag} · {j['area']}</b> ({j['confidence']} confidence): {lead_text(j['assessment'])}"]
    if full and j["implication"]:
        lines.append(f"  Implication: {_first(j['implication'])}")
    if full and j["relevance"]:
        lines.append(f"  For Australia: {_first(j['relevance'])}")
    if full and j["limit"]:
        lines.append(f"  Main uncertainty: {_first(j['limit'])}")
    return lines


def _warnings(sections) -> list[str]:
    found = [bc._clean(x) for _, body in sections for x in body if x.startswith(("- Official warnings", "- Warning:"))]
    if not found:
        return ["Official warnings: this brief's alert sources did not report a warning status, so none is confirmed or ruled out."]
    return list(dict.fromkeys(found))


def _hazards(sections, bluf: list[str]) -> list[str]:
    local = [*bc._find(sections, "NATIONAL AND SYSTEMIC"), *bc._find(sections, "PROFESSIONAL AND SECTOR")]
    live = [re.sub(r"; \d+ reports?; inc-[0-9a-f]{10}\)", ")", f"• {bc._clean(x)}") for x in local
            if x.startswith("- ") and ("(current hazard;" in x or "(ongoing;" in x or "(partially restored;" in x)]
    count = _COUNTS.search(" ".join(bluf))
    head = (f"• Hazards detected in collected reporting (not official warnings): {count.group(2)}; "
            f"Australian service disruptions open: {count.group(1)}.") if count else ""
    return [x for x in (head, *live) if x]


def _counts(text: str) -> tuple[int, int] | None:
    found = _COUNTS.search(text)
    return (int(found.group(1)), int(found.group(2))) if found else None


def _verdict(full: str, previous: str) -> str:
    now, then = _counts(full), _counts(previous)
    if not now or not then:
        return "No basis to compare the operating environment with this morning's picture."
    delta = sum(now) - sum(then)
    return ("The operating environment has improved since the morning brief." if delta < 0 else
            "The operating environment has deteriorated since the morning brief." if delta > 0 else
            "The operating environment is broadly unchanged since the morning brief.")


def _developments(sections) -> tuple[list[str], list[str], list[str]]:
    """(new, diminishing, unresolved) from the brief's own change lines, malformed records removed."""
    lines = [re.sub(r"; \d+ reports?; inc-[0-9a-f]{10}\)", ")", x) for x in bc._developments(sections) if usable_record(x) and "(current hazard" not in x]
    new = [x for x in lines if x.startswith("• NEW")]
    easing = [x for x in lines if "estor" in x]
    stuck = [x for x in lines if x not in new and x not in easing and not x.startswith("• No material change")]
    return new, easing, stuck


def _theme_watch(items: list[dict], investigations: list[tuple[str, str]], sections) -> list[str]:
    dated, triggers, checks = [], [], []
    for j in items:
        for indicator, trigger, check in j["watch"]:
            found = _DATE_TEXT.search(f"{indicator} {trigger}")
            (dated.append((found.group(0), indicator, j["area"])) if found else triggers.append((j["area"], indicator, trigger)))
            checks.append(check)
    for name, line in investigations:
        if m := _WATCH.match(line):
            found = _DATE_TEXT.search(f"{m.group(1)} {m.group(2)}")
            (dated.append((found.group(0), m.group(1), name)) if found else triggers.append((name, m.group(1), m.group(2))))
            checks.append(m.group(3))
    expected = [bc._clean(x) for x in bc._find(sections, "OVERNIGHT WATCH", "FORWARD WATCH") if x.startswith("- ") and usable_record(x)]
    out = []
    if dated:
        out += ["<b>Dated external events</b>", *[f"• {when}: {what} ({theme})" for when, what, theme in sorted(set(dated))[:4]]]
    if expected:
        out += ["<b>Expected developments</b>", *[f"• {x}" for x in expected[:3]]]
    if triggers:
        out.append("<b>What would change the assessment</b>")
        seen = set()
        for theme, what, trigger in sorted(triggers, key=lambda t: _AREA_ORDER.get(t[0], 2)):
            if (theme, what) not in seen and len(seen) < MAX_TRIGGERS:
                seen.add((theme, what))
                out.append(f"• {theme}: {what} (trigger: {trigger})")
        if len(triggers) > len(seen):
            out.append(f"• {len(triggers) - len(seen)} further trigger(s) in the full text.")
    if checks:
        out.append(f"Assessment review dates are our own schedule, not external events: next {min(set(checks))}; the full list is in the full text.")
    return out


def _coverage(notice: str, run_gaps: list[str], sections) -> list[str]:
    plain = re.sub(r" ?Collecting: .*?\.(?= [A-Z])", "", notice or "")
    missing = plain.split("Not collected:")[-1].strip().rstrip(".") if "Not collected:" in plain else ""
    gaps = (*bc._find(sections, "UNCERTAINTY AND INTELLIGENCE GAPS", "INTELLIGENCE GAPS"), *bc._find(sections, "SUPPORTING DETAIL"))
    degraded = [bc._clean(x) for x in gaps if x.startswith("- ") and any(k in x for k in ("Feeds failing", "may be incomplete", "is thin today"))]
    out = [f"Missing collection: {missing}."] if missing else []
    if run_gaps:
        out.append("Collecting but not producing enough relevant evidence: " + "; ".join(run_gaps[:4]) + ".")
    out += [f"Degraded: {x}" for x in degraded[:2]]
    out.append("No sector is reported here as fully adequate, and no detected incident is not the same as no incident.")
    return out


def _plain_gaps(lines: list[str]) -> list[str]:
    for line in lines:
        if line.startswith("- Requirements today's evidence could not serve:"):
            return [g.strip() for g in line.split(":", 1)[1].rstrip(".").split(";") if g.strip()]
    return []


def _investigations(lines: list[str], previous: str) -> tuple[list[tuple[str, str, bool]], list[tuple[str, str]]]:
    blocks, _ = bc._blocks(lines, bc._INVESTIGATION)
    before = {b[0].split(" (")[0]: [x for x in b[1:] if not x.startswith("- Evidence:")] for b in bc._blocks(previous.split("\n"), bc._INVESTIGATION)[0]}
    shown, watch = [], []
    for block in blocks:
        key = block[0].split(" (")[0]
        name = " ".join(w if len(w) <= 3 else w.capitalize() for w in key.removeprefix("INV-").split("-"))
        changed = before.get(key) != [x for x in block[1:] if not x.startswith("- Evidence:")]
        shown.append((name, bc._field(block, "- Assessment (judgement):"), changed))
        watch += [(name, x) for x in block if x.startswith("- Watch:")]
    return shown, watch


def compose(full: str, previous: str) -> str:
    preamble, sections = bc._sections(full)
    bluf = bc._find(sections, "EXECUTIVE BOTTOM LINE")
    if not sections or not bluf:
        raise ValueError("not the expected brief")
    heading = sections[0][0]
    evening = "END-OF-DAY" in heading.upper()
    when = [x for x in sections[0][1] if x.startswith("<i>")][:1]
    notice = next((re.sub(r"^⚠️ <b>(.*)</b>$", r"\1", x) for x in preamble if x.startswith("⚠️ <b>")), "")
    judgement_lines = bc._find(sections, "JUDGEMENTS")
    items = _items(judgement_lines, previous)
    investigations, inv_watch = _investigations(bc._find(sections, "INVESTIGATIONS"), previous)
    new, easing, stuck = _developments(sections)
    warnings, hazards = _warnings(sections), _hazards(sections, bluf)
    changed_items = [j for j in items if j["status"] != "standing"]
    standing = [j for j in items if j["status"] == "standing"]
    watch = _theme_watch(items, inv_watch, sections)
    gaps = _plain_gaps(judgement_lines)

    out = [f"<b>{heading}</b>", *when]
    live_warning = any(("active" in w and "none active" not in w) for w in warnings)
    if live_warning:
        out += ["", "<b>⚠️ OFFICIAL WARNINGS</b>", *[f"• {w}" for w in warnings]]
    out += ["", "<b>BOTTOM LINE</b>"]
    if evening:
        out.append(f"• {_verdict(full, previous)}")
    lead_items = changed_items[:2] or ([] if evening else standing[:1])
    out += [_statement(j, full=False)[0] for j in lead_items]
    if not changed_items:
        out.append("• No assessment changed" + (" since the morning brief." if evening else " overnight; the standing assessments below are the position."))
    changes = (new[:bc.MAX_CHANGES] + easing + stuck[:3])
    if evening:
        out += ["", "<b>SINCE THE MORNING BRIEF</b>", *(changes or ["• No material change since the morning brief."])]
        if len(new) > bc.MAX_CHANGES:
            out.append(f"• {len(new) - bc.MAX_CHANGES} more in the full text.")
        risks = ([f"Escalating or new: {len(new)}."] if new else []) + ([f"Diminishing: {len(easing)} restored."] if easing else []) + (
            [f"Unresolved and continuing: {len(stuck)}."] if stuck else [])
        out += ["", "<b>RISK PICTURE</b>", *[f"• {r}" for r in risks or ["No escalating, diminishing or unresolved items were identified."]]]
    else:
        out += ["", "<b>OVERNIGHT DEVELOPMENTS</b>", *(changes or ["• No material overnight development in monitored incidents and regulator actions."])]
    out += ["", "<b>OPERATING ENVIRONMENT</b>", *[f"• {w}" for w in warnings if not live_warning], *hazards]
    out += ["", "<b>CHANGES TO ASSESSMENTS</b>" if evening else "<b>ASSESSMENTS</b>"]
    for j in changed_items[:MAX_NEW]:
        detail = _statement(j, full=True)
        out += detail[1:] and [f"• <b>{j['area']}</b> (continued):"] + detail[1:] if j in lead_items else detail      # the lead was stated above; not repeated
    if not changed_items:
        out.append("• No assessment changed." if evening else "• No new assessment today.")
    if evening:
        if standing:
            out.append(f"• {len(standing)} standing assessment(s) are unchanged since the morning brief and remain in force.")
    else:
        for j in standing[:MAX_STANDING_MORNING]:
            out += _statement(j, full=False)
        if len(standing) > MAX_STANDING_MORNING:
            out.append(f"• {len(standing) - MAX_STANDING_MORNING} further standing assessment(s) unchanged; see the portal.")
    named = [f"• <b>{n}</b>: {lead_text(a)}" for n, a, c in investigations if a and (c or not evening)][:2 if evening else 3]
    if named:
        out += ["", "<b>STANDING INVESTIGATIONS" + (" (CHANGED)" if evening else "") + "</b>", *named]
    if watch:
        out += ["", "<b>OVERNIGHT AND NEXT DAY</b>" if evening else "<b>TODAY AND THE WEEK AHEAD</b>", *watch]
    out += ["", "<b>COVERAGE</b>", *_coverage(notice, gaps, sections)]
    out += ["", "Model-drafted from public sources and checked by a second model pass, not human verified. Evidence, history and the full indicator list: portal."]
    for head, body in sections:
        if "CAPACITY" in head or "PLATFORM HEALTH" in head:
            out += ["", f"<b>{head}</b>", *[x for x in body if x.strip() and not x.startswith("🤖")]]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
