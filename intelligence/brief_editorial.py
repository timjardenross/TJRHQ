"""The delivered form of the morning and evening briefs when ``BRIEF_COMPACT_V2`` is on: two products with different jobs, one record.

Morning: prepare the reader for the day. Evening: close the day out against the morning. Both are a pure function of the already-assembled
full brief and the last stored one (no model, no database, no new judgement): they choose, order and label what the record already says.
Intelligence is ordered by consequence for Australia, not by whether it is new. Internal identifiers, validation wording, review schedules and
the complete indicator and evidence lists stay in the full text retained below the marker."""
from __future__ import annotations

import re
import time
from datetime import date, timedelta

from intelligence import brief_compact as bc
from intelligence.judgement_brief import lead_text

_PLACEHOLDER = re.compile(r"\b(?:thing|foo|bar|baz|todo|tbd|lorem|ipsum|xxx|placeholder|dummy|sample|n/?a)\b", re.IGNORECASE)
_DATE_TEXT = re.compile(r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*(?:\s+\d{4})?\b|\b\d{4}-\d{2}-\d{2}\b")
_COUNTS = re.compile(r"service disruptions open: (\d+).*?hazards[^:]*: (\d+)")
_TITLE_DATE = re.compile(r"(\d{1,2} [A-Z][a-z]+ \d{4})")
_CLOCK = re.compile(r"(\d{1,2}:\d{2})")
_RESTORE = re.compile(r"^Restoration:\s*(.*?)(?:\.\s*Next check:|$)")
_WATCH = re.compile(r"- Watch: (.*?); trigger: (.*?); check by (\d{4}-\d{2}-\d{2})\.")
_EVIDENCE_DATE = re.compile(r"^- Evidence:.*\(dated (\d{4}-\d{2}-\d{2})\)")
_TECHNICAL = re.compile(r"\bCVE-\d{4}-\d+|\bvulnerabilit|\bzero-day|\bpatch(?:ing|es)?\b|\bremote code execution\b", re.IGNORECASE)
_DIRECT = re.compile(r"\b(?:direct\b|observed in australia|reported in australia|confirmed in australia|australian (?:victims|banks|operators|organisations) "
                     r"(?:were|have been|reported))", re.IGNORECASE)
_APPLICABILITY = re.compile(r"^(?:australian (?:regulated )?entities|regulated entities|entities|australian organisations)\b", re.IGNORECASE)
_AREA_WORD = (("national", "National resilience", 4), ("sector", "Sector resilience", 3), ("emerging", "Emerging risk", 2))
_MONTHS = {m: n for n, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_SECTORS = (("energy", ("energy", "electric", "grid", "fuel", "generation")), ("water", ("water",)),
            ("transport", ("transport", "freight", "rail", "port", "aviation", "maritime")),
            ("telecommunications", ("telecom", "triple zero", "carrier", "mobile network")), ("cloud", ("cloud", "aws", "azure")),
            ("physical hazards", ("physical", "hazard", "bushfire", "flood", "emergency warning", "official warning")))
MAX_LEAD = 2
MAX_ASSESSMENTS = 4
MAX_THEMES = 4
MORNING_HORIZON_DAYS = 14
EVENING_HORIZON_DAYS = 3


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


def area_name(area: str) -> tuple[str, int]:
    low = area.lower()
    return next(((label, weight) for word, label, weight in _AREA_WORD if word in low), (area or "Assessment", 1))


def relevance_kind(text: str) -> str:
    """'exposure' when the text states observed or direct Australian exposure; 'applicability' when it only says that regulated entities are
    covered or would face a risk; '' when there is no text. Regulatory applicability is not demonstrated operational exposure."""
    if not text.strip():
        return ""
    return "exposure" if _DIRECT.search(text) else "applicability" if _APPLICABILITY.match(text.strip()) else "exposure"


def materiality(area: str, confidence: str, assessment: str, relevance: str, soonest_watch_days: int | None) -> int:
    """Consequence for Australia, systemic exposure and urgency; never whether the judgement is new. A technical advisory with no stated
    Australian exposure ranks low."""
    score = area_name(area)[1] * 3 + {"high": 3, "moderate": 2}.get(confidence, 1)
    kind = relevance_kind(relevance)
    score += 2 if kind == "exposure" and _DIRECT.search(relevance) else 0 if kind else -1
    if soonest_watch_days is not None and soonest_watch_days <= 14:
        score += 1
    if _TECHNICAL.search(assessment) and not (kind == "exposure" and _DIRECT.search(relevance)):
        score -= 6
    return score


def is_technical(assessment: str, relevance: str) -> bool:
    return bool(_TECHNICAL.search(assessment)) and not _DIRECT.search(relevance)


def freshness(evidence_dates: list[str], today: date | None, status: str) -> str:
    """Plain wording that keeps apart a new event, newly published information and a new assessment of older information."""
    plain = {"new": "New assessment", "changed": "Changed assessment", "standing": "Standing assessment"}[status]
    if not evidence_dates or today is None or status == "standing":
        return plain
    newest = max(date.fromisoformat(d) for d in evidence_dates)
    age = (today - newest).days
    stamp = f"{newest.day} {newest.strftime('%B')}"
    if status == "changed":
        return f"{plain}, evidence to {stamp}"
    return plain + (f", reporting published {stamp}" if age <= 3 else f" of earlier reporting (published {stamp}, {age} days ago)")


def parse_when(text: str, today: date | None) -> date | None:
    """A calendar date written in the text, or None. A day and month without a year is the next such date."""
    if today is None:
        return None
    if iso := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
    found = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*(?:\s+(\d{4}))?\b", text)
    if not found or found.group(2).lower() not in _MONTHS:
        return None
    month, day = _MONTHS[found.group(2).lower()], int(found.group(1))
    try:
        if found.group(3):
            return date(int(found.group(3)), month, day)
        candidate = date(today.year, month, day)
        return candidate if candidate >= today - timedelta(days=1) else date(today.year + 1, month, day)
    except ValueError:
        return None


def _level(confidence: str) -> str:
    return bc._level(confidence) or "unstated"


def _today(title: str) -> date | None:
    if found := _TITLE_DATE.search(title):
        try:
            parsed = time.strptime(found.group(1), "%d %B %Y")
        except ValueError:
            return None
        return date(parsed.tm_year, parsed.tm_mon, parsed.tm_mday)
    return None


def _items(lines: list[str], previous: str, today: date | None) -> list[dict]:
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
        evidence = [m.group(1) for x in block if (m := _EVIDENCE_DATE.match(x))]
        relevance = bc._field(block, "- Australian relevance:")
        soonest = min((((parse_when(c, today) or today) - today).days for _i, _t, c in watch), default=None) if today else None
        item = {"area": area, "status": status, "assessment": assessment, "confidence": _level(confidence), "limit": uncertainty,
                "implication": bc._field(block, "- Implications (forecast, not fact):"), "relevance": relevance,
                "since": since.group(1) if since else "", "watch": watch, "evidence": evidence}
        item["score"] = materiality(area, item["confidence"], assessment, relevance, soonest)
        item["technical"] = is_technical(assessment, relevance)
        item["fresh"] = freshness(evidence, today, status)
        out.append(item)
    out.sort(key=lambda j: (-j["score"], j["assessment"]))
    return out


def _headline(j: dict, detail: bool) -> list[str]:
    label, _w = area_name(j["area"])
    lines = [f"• <b>{lead_text(j['assessment'])}</b> ({j['fresh']}; {label.lower()}; {j['confidence']} confidence)"]
    if not detail:
        return lines
    if j["implication"]:
        lines.append(f"  Why it matters: {_first(j['implication'])}")
    if j["relevance"]:
        kind = relevance_kind(j["relevance"])
        lines.append(("  Australian exposure: " if kind == "exposure" else "  Regulatory coverage (operational exposure not shown): ") + _first(j["relevance"]))
    if j["limit"]:
        lines.append(f"  Main uncertainty: {_first(j['limit'])}")
    return lines


def _warnings(sections) -> list[str]:
    found = [bc._clean(x) for _, body in sections for x in body if x.startswith(("- Official warnings", "- Warning:"))]
    if not found:
        return ["Official warnings: no warning status was available from this brief's alert sources, so none is confirmed or ruled out."]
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


def _notice(text: str) -> str:
    preamble, _ = bc._sections(text)
    return next((re.sub(r"^⚠️ <b>(.*)</b>$", r"\1", x) for x in preamble if x.startswith("⚠️ <b>")), "")


def _developments(sections) -> tuple[list[str], list[str], list[str]]:
    """(new, diminishing, unresolved) from the brief's own change lines, malformed records removed."""
    lines = [re.sub(r"; \d+ reports?; inc-[0-9a-f]{10}\)", ")", x) for x in bc._developments(sections) if usable_record(x) and "(current hazard" not in x]
    new = [x for x in lines if x.startswith("• NEW")]
    easing = [x for x in lines if "estor" in x]
    stuck = [x for x in lines if x not in new and x not in easing and not x.startswith("• No material change")]
    return new, easing, stuck


def _investigations(lines: list[str], previous: str) -> list[dict]:
    blocks, _ = bc._blocks(lines, bc._INVESTIGATION)
    old = {b[0].split(" (")[0]: b for b in bc._blocks(previous.split("\n"), bc._INVESTIGATION)[0]}

    def core(b):                     # what a reader would call a change: the assessment, its confidence and its last-assessed date
        return (bc._field(b, "- Assessment (judgement):"), bc._field(b, "- Confidence:"), bc._field(b, "- Last assessed"))
    out = []
    for block in blocks:
        key = block[0].split(" (")[0]
        name = " ".join(w if len(w) <= 3 else w.capitalize() for w in key.removeprefix("INV-").split("-"))
        out.append({"name": name, "assessment": core(block)[0], "changed": key in old and core(old[key]) != core(block), "new": key not in old,
                    "watch": [m.groups() for x in block if (m := _WATCH.match(x))]})
    return out


def _themes(items: list[dict], invs: list[dict], sections, today: date | None, horizon: int, triggers: bool = True) -> list[str]:
    """What could develop and what would strengthen or weaken the assessment, by theme. Only dated events inside the horizon are shown,
    labelled as the dates they are; a review date of ours is never presented as an event."""
    dated: list[tuple] = []
    themed: dict[str, list] = {}
    sources = [(area_name(j["area"])[0], j["watch"]) for j in items if not j["technical"]] + [(i["name"], i["watch"]) for i in invs]
    for theme, watch in sources:
        for indicator, trigger, _check in watch:
            text = f"{indicator} {trigger}"
            when = parse_when(text, today) if _DATE_TEXT.search(text) else None
            if when is not None:
                if today and 0 <= (when - today).days <= horizon:
                    dated.append((when, indicator, theme))
            else:
                themed.setdefault(theme, []).append((indicator, trigger))
    expected = [bc._clean(x) for x in bc._find(sections, "OVERNIGHT WATCH", "FORWARD WATCH") if x.startswith("- ") and usable_record(x)]
    out = []
    if dated:
        out += ["<b>Dated events inside the horizon</b>", *[f"• {w.day} {w.strftime('%B')}: {what} ({theme})" for w, what, theme in sorted(set(dated))[:4]]]
    if expected:
        out += ["<b>Expected developments</b>", *[f"• {x}" for x in expected[:3]]]
    if themed and triggers:
        out.append("<b>What would strengthen or weaken the assessments (no date set)</b>")
        for theme, rows in sorted(themed.items(), key=lambda kv: -len(kv[1]))[:MAX_THEMES]:
            unique = list(dict.fromkeys(rows))
            out.append(f"• {theme}: " + "; ".join(f"{what} ({trigger})" for what, trigger in unique[:2])
                       + (f"; and {len(unique) - 2} more in the dossier" if len(unique) > 2 else ""))
    return out


_TOP_SPLIT = re.compile(r";\s+(?![^()]*\))")


def _notice_entries(notice: str, label: str) -> list[str]:
    found = re.search(rf"{label}: (.*?)\. (?=[A-Z][A-Za-z ]+:|A quiet|Official|Check)", notice + " ")
    return [x.strip() for x in _TOP_SPLIT.split(found.group(1))] if found else []


def _sector_status(notice: str, gaps: list[str]) -> list[str]:
    """One line per sector from the collection notice and the day's unserved requirements. 'Partial collection' (a source or two operating, the
    rest not) is kept apart from 'no permitted collection' and from 'collecting but not enough relevant evidence'."""
    partial, missing = _notice_entries(notice, "Partial collection"), _notice_entries(notice, "Not collected")
    if not partial and not missing:                                    # an older, unstructured notice: the sector words alone
        missing = [notice.split("Not collected:")[-1]] if "Not collected:" in notice else []
    rows = []
    for sector, words in _SECTORS:
        part = next((x for x in partial if any(w in x.lower() for w in words)), "")
        none = next((x for x in missing if any(w in x.lower() for w in words)), "")
        unserved = any(any(w in g.lower() for w in words) for g in gaps)
        if part:
            inner = re.search(r"\((.*)\)", part)
            rows.append(f"{sector}: partial collection" + (f" ({inner.group(1)})" if inner else "")
                        + ("; today's evidence did not serve the requirement" if unserved else ""))
        elif none:
            rows.append(f"{sector}: no permitted collection" + (", so today's requirement is unserved" if unserved else ""))
        elif unserved:
            rows.append(f"{sector}: collecting, but not enough relevant evidence today")
    return rows


def _coverage(notice: str, run_gaps: list[str], previous_notice: str, sections, evening: bool) -> list[str]:
    missing = (notice or "").split("Not collected:")[-1].strip().rstrip(".") if "Not collected:" in (notice or "") else ""
    gaps = (*bc._find(sections, "UNCERTAINTY AND INTELLIGENCE GAPS", "INTELLIGENCE GAPS"), *bc._find(sections, "SUPPORTING DETAIL"))
    degraded = [bc._clean(x) for x in gaps if x.startswith("- ") and any(k in x for k in ("Feeds failing", "may be incomplete", "is thin today"))]
    rows = _sector_status(notice or "", run_gaps)
    out = ["Sector coverage: " + "; ".join(rows) + "."] if rows else []
    if missing and not rows:
        out.append(f"Not collected: {missing}.")
    out += [f"Degraded: {x}" for x in degraded[:2]]
    baseline = "the morning brief" if evening else "the previous brief"
    state = ("unchanged since " + baseline if previous_notice and previous_notice == notice
             else "changed since " + baseline if previous_notice else "not compared with an earlier brief")
    out.append(f"Collection coverage is {state}. A quiet sector here is not evidence that nothing happened.")
    return out


def _plain_gaps(lines: list[str]) -> list[str]:
    for line in lines:
        if line.startswith("- Requirements today's evidence could not serve:"):
            return [g.strip() for g in line.split(":", 1)[1].rstrip(".").split(";") if g.strip()]
    return []


def _synthesis(lines: list[str]) -> str:
    return next((x.split(":", 1)[1].strip() for x in lines if x.startswith("- Strategic hypothesis")), "")


def _period(when_line: list[str], evening: bool, today: date | None) -> str:
    clock = (_CLOCK.search(when_line[0]).group(1) if when_line and _CLOCK.search(when_line[0]) else "18:00" if evening else "07:00")
    if today is None:
        return ""
    day = f"{today.strftime('%A')} {today.day} {today.strftime('%B')}"
    if evening:
        return f"Period covered: 07:00 to {clock} AEDT, {day}; compared with the morning brief of the same day."
    yesterday = today - timedelta(days=1)
    return (f"Period covered: 18:00 {yesterday.strftime('%A')} {yesterday.day} {yesterday.strftime('%B')} to {clock} AEDT, {day}; "
            "compared with yesterday's evening assessment.")


def _changes_block(full: str, previous: str, new, easing, stuck, items, invs, baseline: bool) -> list[str]:
    now_counts, then_counts = _counts(full), _counts(previous)
    if new or easing or stuck:
        world = f"• Monitored developments: {len(new)} new, {len(easing)} easing, {len(stuck)} continuing."
    else:
        world = "• Monitored developments: no material change in monitored incidents and regulator actions since the morning brief."
    if now_counts and then_counts:
        world += (f" Open disruptions and detected hazards went from {sum(then_counts)} to {sum(now_counts)}; counts alone do not show whether the "
                  "operating environment improved or deteriorated (severity, duration, exposure and consequences are not compared), so the overall direction cannot be reliably assessed.")
    else:
        world += " Counts of open disruptions and hazards were not available in both briefs, so the overall direction cannot be reliably assessed."
    n_inv = sum(1 for i in invs if i["changed"] or i["new"])
    if not baseline:
        analysis = f"• Assessments: {len(items)} in force; the morning brief carried no assessments to compare with, so new and changed cannot be told apart."
    else:
        new_n, changed_n = (sum(1 for j in items if j["status"] == s) for s in ("new", "changed"))
        tech = sum(1 for j in items if j["technical"] and j["status"] != "standing")
        analysis = (f"• Assessments: {new_n} new, {changed_n} changed, {len(items) - new_n - changed_n} standing ({len(items)} in force)"
                    + (f"; {tech} of the new or changed are technical advisories (daily layer)" if tech else "")
                    + (f"; {n_inv} investigation(s) updated" if n_inv else "") + ".")
    return ["", "<b>WHAT CHANGED SINCE THE MORNING BRIEF</b>", world, analysis]


_SEEN = re.compile(r"last seen (\d{1,2}) ([A-Z][a-z]{2}) (\d{2}):(\d{2}) AEDT")


def _within_cutoff(lines: list[str], today: date | None, when_line: list[str]) -> tuple[list[str], int]:
    """Warning lines last seen after the brief's own clock are not evidence available to it: they are left out and counted."""
    clock = _CLOCK.search(when_line[0]) if when_line else None
    if today is None or clock is None:
        return lines, 0
    cutoff = int(clock.group(1).split(":")[0]) * 60 + int(clock.group(1).split(":")[1])
    kept, dropped = [], 0
    for line in lines:
        seen = _SEEN.search(line)
        if seen and seen.group(2).lower() in _MONTHS:
            day, month = int(seen.group(1)), _MONTHS[seen.group(2).lower()]
            minutes = int(seen.group(3)) * 60 + int(seen.group(4))
            if (month, day, minutes) > (today.month, today.day, cutoff):
                dropped += 1
                continue
        kept.append(line)
    return kept, dropped


def compose(full: str, previous: str) -> str:
    _, sections = bc._sections(full)
    bluf = bc._find(sections, "EXECUTIVE BOTTOM LINE")
    if not sections or not bluf:
        raise ValueError("not the expected brief")
    heading = sections[0][0]
    evening = "END-OF-DAY" in heading.upper()
    when = [x for x in sections[0][1] if x.startswith("<i>")][:1]
    today = _today(heading)
    judgement_lines = bc._find(sections, "JUDGEMENTS")
    items = _items(judgement_lines, previous, today)
    invs = _investigations(bc._find(sections, "INVESTIGATIONS"), previous)
    new, easing, stuck = _developments(sections)
    warnings, hazards = _warnings(sections), _hazards(sections, bluf)
    warnings, late = _within_cutoff(warnings, today, when)
    if late:
        warnings.append(f"{late} warning(s) last seen after this brief's cutoff are not shown.")
    baseline = bool(bc._blocks(previous.split("\n"), bc._JUDGEMENT)[0])
    live_warning = any(("active" in w and "none active" not in w) for w in warnings)
    headline_items = [j for j in items if not j["technical"]]
    technical = [j for j in items if j["technical"]]
    changed = [j for j in headline_items if j["status"] != "standing"]
    standing = [j for j in headline_items if j["status"] == "standing"]
    hypothesis = _synthesis(judgement_lines)
    inv_changed = any(i["changed"] or i["new"] for i in invs)
    quiet = evening and not (new or changed or inv_changed or any(t["status"] != "standing" for t in technical))

    out = [f"<b>{heading}</b>", *when]
    if period := _period(when, evening, today):
        out.append(f"<i>{period}</i>")
    if live_warning:
        out += ["", "<b>⚠️ OFFICIAL WARNINGS</b>", *[f"• {w}" for w in warnings]]

    if evening:
        out += _changes_block(full, previous, new, easing, stuck, items, invs, baseline)
        if changed:
            out += ["", "<b>CHANGES TO ASSESSMENTS</b>"]
            for j in changed[:MAX_ASSESSMENTS]:
                out += _headline(j, detail=True)
        if technical and any(t["status"] != "standing" for t in technical):
            out.append(f"• {len(technical)} technical advisory assessment(s) (no Australian exposure shown): see the daily layer.")
        if new or easing or stuck:
            out += ["", "<b>DEVELOPMENTS</b>", *(new[:bc.MAX_CHANGES] + easing + stuck[:3])]
        existing = [f"{i['name']} investigation" for i in invs] + ([f"{len(standing)} standing assessment(s)"] if standing else []) + (
            [f"{len(stuck)} continuing incident(s)"] if stuck else [])
        newly = ([f"{len(new)} new monitored development(s)"] if new else []) + [f"new assessment: {lead_text(j['assessment']).rstrip('.')}" for j in changed if j["status"] == "new"]
        out += ["", "<b>RISKS</b>", "• Newly identified: " + ("; ".join(newly) if newly else "none since the morning brief") + ".",
                "• Existing and still unresolved: " + ("; ".join(existing) if existing else "none identified in this record") + ".",
                *(["• Easing: " + "; ".join(bc._clean(x) for x in easing[:3]) + "."] if easing else [])]
        environment = [*[f"• {w}" for w in warnings if not live_warning], *hazards]
        out += (["", "<b>OPERATING ENVIRONMENT</b>", *environment] if environment else [])
        themes = _themes(items, invs, sections, today, EVENING_HORIZON_DAYS, triggers=not quiet)
        if themes:
            out += ["", "<b>OVERNIGHT AND TOMORROW</b>", *themes]
    else:
        lead = (f"• {hypothesis}" if hypothesis else
                (f"• {len(items)} assessment(s) are in force; the most consequential for Australia is first." if headline_items else
                 "• No assessment is currently available."))
        out += ["", "<b>OVERALL POSITION</b>", lead]
        if hypothesis:
            out.append("  (Analytical hypothesis drafted from the assessments below, not a verified judgement; alternatives and limits are in the portal.)")
        if headline_items:
            out += ["", "<b>MOST CONSEQUENTIAL ASSESSMENTS</b>"]
            lead_items = headline_items[:MAX_LEAD]
            for j in lead_items:
                out += _headline(j, detail=True)
            rest = len(headline_items) - len(lead_items)
            if rest > 0:
                out.append(f"• {rest} further assessment(s) in force (new, changed or standing): see the daily layer.")
        if technical:
            out.append(f"• {len(technical)} technical advisory assessment(s) (no Australian exposure shown): see the daily layer.")
        out += ["", "<b>OVERNIGHT DEVELOPMENTS</b>", *((new[:bc.MAX_CHANGES] + easing + stuck[:3]) or ["• No material overnight development in monitored incidents and regulator actions."])]
        environment = [*[f"• {w}" for w in warnings if not live_warning], *hazards]
        out += (["", "<b>OPERATING ENVIRONMENT</b>", *environment] if environment else [])
        themes = _themes(items, invs, sections, today, MORNING_HORIZON_DAYS)
        if themes:
            out += ["", "<b>LOOKING AHEAD</b>", *themes]
    out += ["", "<b>COVERAGE</b>", *_coverage(_notice(full), _plain_gaps(judgement_lines), _notice(previous), sections, evening)]
    out += ["", "Model-drafted from public sources and checked by a second model pass, not human verified. Evidence, history and review schedules: portal."]
    for head, body in sections:
        if "CAPACITY" in head or "PLATFORM HEALTH" in head:
            out += ["", f"<b>{head}</b>", *[x for x in body if x.strip() and not x.startswith("🤖")]]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
