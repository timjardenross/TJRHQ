"""The delivered form of the morning and evening briefs when ``BRIEF_COMPACT_V2`` is on: two products with different jobs, one record.

Morning: prepare the reader for the day. Evening: close the day out against the morning. Both are a pure function of the already-assembled
full brief and the last stored one (no model, no database, no new judgement): they choose, order and label what the record already says.
Intelligence is ordered by consequence for Australia, not by whether it is new. Internal identifiers, validation wording, review schedules and
the complete indicator and evidence lists stay in the full text retained below the marker."""
from __future__ import annotations

import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from intelligence import brief_compact as bc
from intelligence import eod_assessment as ea
from intelligence.brief import significance_edition as se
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
ENERGY_NEWS_ONLY = "energy operational data: no permitted collection (news and policy reporting only)"
MAX_LEAD = 2
SELECTED_TITLE = "ALSO REPORTED, WITH A STATED CONSEQUENCE"
MAX_ASSESSMENTS = 4
MAX_THEMES = 4
MORNING_HORIZON_DAYS = 14
EVENING_HORIZON_DAYS = 3
CUTOFF_GRACE_MINUTES = 20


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
    prior_blocks: dict[str, list[list[str]]] = {}
    for pb in bc._blocks(previous.split("\n"), bc._JUDGEMENT)[0]:
        prior_blocks.setdefault(bc._JUDGEMENT.match(pb[0]).group(1), []).append(pb)
    for block in blocks:
        key = bc._JUDGEMENT.match(block[0]).group(1)
        assessment, confidence, uncertainty, _assumption = quality = bc._qualification(block)
        area, _, label = block[0].split("] ", 1)[-1].rpartition(" - ")
        if key in before:
            status = "standing" if before[key] == quality else "changed"
        else:
            status = "standing" if label.startswith("STANDING") else "changed" if label.startswith("REASSESSED") else "new"
        why_changed = ""
        if ea.fixes_enabled():
            if bc.unchanged_record(block, label, before.get(key), today):
                status = "standing"
            elif status == "standing":
                status = "changed"
            if status == "changed" and key in before:
                old_level, new_level = _level(before[key][1]), _level(confidence)
                if old_level != new_level:
                    why_changed = f"confidence moved from {old_level} to {new_level}"
        since = re.search(r"(\d{4}-\d{2}-\d{2})", label)
        watch = [m.groups() for x in block if (m := _WATCH.match(x))]
        evidence = [m.group(1) for x in block if (m := _EVIDENCE_DATE.match(x))]
        relevance = bc._field(block, "- Australian relevance:")
        soonest = min((((parse_when(c, today) or today) - today).days for _i, _t, c in watch), default=None) if today else None
        prior_facts = {re.sub(r"\s*\[[^\]]*\]\s*$", "", bc._clean(x.split(":", 1)[1])).strip() for b in prior_blocks.get(key, []) for x in b if x.startswith("- Reported:")}
        item = {"area": area, "status": status, "assessment": assessment, "confidence": _level(confidence), "limit": uncertainty,
                "implication": bc._field(block, "- Implications (forecast, not fact):"), "relevance": relevance,
                "since": since.group(1) if since else "", "watch": watch, "evidence": evidence,
                "change": bc._field(block, "- Change:"), "id": key, "prior_facts": prior_facts, "why_changed": why_changed,
                "facts": [re.sub(r"\s*\[[^\]]*\]\s*$", "", bc._clean(x.split(":", 1)[1])).strip() for x in block if x.startswith("- Reported:")]}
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

    def same_conclusion(a, b):
        return (bc._field(a, "- Assessment (judgement):"), _level(bc._field(a, "- Confidence:"))) == (
            bc._field(b, "- Assessment (judgement):"), _level(bc._field(b, "- Confidence:")))
    fixes = ea.fixes_enabled()
    out = []
    for block in blocks:
        key = block[0].split(" (")[0]
        name = " ".join(w if len(w) <= 3 else w.capitalize() for w in key.removeprefix("INV-").split("-"))
        change = bc._field(block, "- Change at this version:")
        changed, new = key in old and core(old[key]) != core(block), key not in old
        if fixes and change.lower().startswith("unchanged"):       # a re-review that records no change is not an update
            changed, new = key in old and not same_conclusion(old[key], block), False
        out.append({"id": key, "change": change, "name": name, "assessment": core(block)[0], "changed": changed, "new": new,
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


_FINDING_LABEL = {"reported_unverified": "Reported, not verified", "not_substantiated": "Not substantiated", "corrected": "Corrected reading", "verified": "Verified"}
_WARN = re.compile(r"^Warning: ([^,]+), ([^,]+), (.*), ([A-Z]{2,3}); source")


def research_findings_by_investigation() -> dict[str, list[dict]]:
    """What earlier research found about each investigation (case-note findings), read from the investigation register; {} when unavailable.
    Read-only; a failure here never stops the brief."""
    try:
        import json
        from pathlib import Path

        from core.security import public_agent_route as route
        path = route.investigations_dir() / "register.jsonl"
        rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
        return route.research_findings(rows)
    except Exception:  # noqa: BLE001 - optional enrichment
        return {}


def _short(j: dict) -> str:
    """The subject of an assessment: its recorded theme when the register carries one, else its first clause, whole or cut at a word with an ellipsis."""
    if j.get("theme"):
        return j["theme"]
    clause = re.split(r"[,;:(]|\.\s", " ".join(lead_text(j["assessment"]).split()))[0].strip().rstrip(".")
    return clause if len(clause) <= 125 else clause[:125].rsplit(" ", 1)[0] + "…"


def _trim(text: str, limit: int) -> str:
    """Whole sentence when it fits; otherwise cut back to the last complete clause and closed with a full stop, so a thought is never left hanging.
    Falls back to a word cut with an ellipsis only when there is no clause boundary to cut at."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    semi = max(cut.rfind("; "), cut.rfind(" — "))
    pos = semi if semi > limit // 4 else cut.rfind(", ")             # a semicolon ends a complete thought; a comma inside a list does not
    if pos > limit // 2 or (semi > limit // 4 and pos == semi):
        return cut[:pos].rstrip(",;") + "."
    return _clip(text, limit)


def _clip(text: str, limit: int) -> str:
    """The text whole, or cut at the last complete sentence within the limit, or at a word with an ellipsis: never mid-word or mid-clause without saying so."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    ends = max(cut.rfind(". "), cut.rfind("; "))
    if ends > limit // 2:
        return cut[:ends + 1].rstrip(";")
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"


def register_changes() -> dict[str, dict]:
    """For each judgement with more than one version in the live register: the facts the latest version added and, for an analyst-authored version, its
    change reason. A model-drafted change reason is not used here (the brief withholds it unless it passes the claim gate). {} when unavailable."""
    try:
        from intelligence import judgements as jd
        versions: dict[str, list[dict]] = {}
        themes: dict[str, str] = {}
        meanings: dict[str, list[tuple[str, str]]] = {}
        texts: dict[tuple[str, str], str] = {}
        finding_texts: list[tuple[str, str]] = []
        watch_items: list[dict] = []
        for r in jd.Register().records():
            if r.get("type") == "judgement":
                versions.setdefault(r["id"], []).append(r)
            elif r.get("type") == "theme" and r.get("id") and r.get("theme"):
                themes[str(r["id"])] = str(r["theme"])
            elif r.get("type") == "brief_text" and r.get("text"):
                if r.get("part") == "finding" and r.get("match"):
                    finding_texts.append((str(r["match"]), str(r["text"])))
                elif r.get("id") and r.get("part"):
                    texts[(str(r["id"]), str(r["part"]))] = str(r["text"])
            elif r.get("type") == "watch_item" and r.get("text") and (r.get("meaning") or _reader_on()):
                watch_items.append({k: r.get(k) for k in ("rank", "theme", "until", "text", "meaning", *(("status",) if _reader_on() else ()))})
            elif r.get("type") == "watch_meaning" and r.get("id") and r.get("match") and r.get("meaning"):
                meanings.setdefault(str(r["id"]), []).append((str(r["match"]), str(r["meaning"])))
        out = {}
        for jid, rows in versions.items():
            last = rows[-1]
            before = {f["text"] for f in rows[-2]["facts"]} if len(rows) > 1 else set()
            sources = {x["ref"]: x for x in last.get("evidence", [])}
            new_refs = [r for f in last["facts"] if f["text"] not in before for r in f["refs"]]
            first_new = next((f for f in last["facts"] if f["text"] not in before), None)
            first_date = str(sources[first_new["refs"][0]].get("publication_date") or "") if first_new and first_new["refs"] and first_new["refs"][0] in sources else ""
            out[jid] = {"first_date": first_date, "new_dates": sorted({str(sources[r].get("publication_date") or "") for r in new_refs if r in sources} - {""}), "theme": themes.get(jid, ""), "implication": str(last.get("implications") or ""), "limit": str(last.get("uncertainty") or ""),
                        "relevance": str(last.get("australian_relevance") or ""), "kind": str(last.get("kind") or ""), "new_facts": [f["text"] for f in last["facts"] if f["text"] not in before],
                        "reason": str(last.get("change_reason") or "") if str(last.get("author", "")).startswith("pdb (hosted AI)") else ""}
        out["__meanings__"] = meanings
        out["__texts__"] = {"parts": texts, "findings": finding_texts}
        out["__watch__"] = active_watch_items(watch_items) if _reader_on() else watch_items
        return out
    except Exception:  # noqa: BLE001 - optional enrichment
        return {}


def _reader_on() -> bool:
    """BRIEF_READER_EDITORIAL_V1. The watch-item, once-only and sub-heading corrections below belong to the reader form: with the flag
    off the delivered edition is exactly as on main (PR 935 assurance, 9 Dec)."""
    from intelligence import reader_editorial as re_
    return re_.enabled()


_MONITORING = re.compile(r"\b(?:would|if|whether|unless|could)\b", re.IGNORECASE)
_CLOSED = ("resolved", "withdrawn", "retired", "closed", "expired")


def active_watch_items(rows: list[dict]) -> list[dict]:
    """Register watch items that may be published (Captain, 8 Dec 2026): the latest record for each item, not resolved or withdrawn, and
    worded as monitoring (what a development WOULD show), never as an assertion that an unverified event occurred. Expiry is applied
    against the edition date in _forward_watch. Such an item is publishable on its own: it is not suppressed because the finding it
    monitors is unchanged, unverified or not repeated (_without_suppressed ``keep``), on quiet and full editions alike."""
    latest: dict[str, dict] = {}
    for r in rows:
        latest[str(r.get("text")).strip().casefold()] = r
    return [r for r in latest.values() if str(r.get("status") or "").lower() not in _CLOSED and r.get("meaning")
            and _MONITORING.search(str(r["meaning"]))]


def _plain(text: str) -> str:
    return html.unescape(text)


# ── what an item is recorded as affecting (PDB_P3_BRIEF_FIXES) ─────────────────

_NO_EFFECT_KINDS = ("hazard or emergency; effect on services not established", "impact not established", "potential exposure, no disruption established",
                    "warning or forecast, not an incident", "hazard reported downgraded or contained")
_ITEM_HEAD = re.compile(r"^- (?:\[[^\]]*\] (?:\(known at [^)]*\) )?)?(.*?)(?: \([^()]*; \d+ reports?; inc-[0-9a-f]{10}\))?$")


def _item_key(title: str) -> str:
    return " ".join(_plain(title).split()).rstrip("… .").casefold()[:60]


def _no_effect_keys(sections) -> set[str]:
    """Headlines whose own assessment line records no essential service, no established effect and nothing to do but monitor. An item
    without such a line, or recording anything else, keeps its rank."""
    found, head = set(), ""
    for title, body in sections:
        if not any(w in title.upper() for w in ("NATIONAL AND SYSTEMIC", "PROFESSIONAL AND SECTOR", "INTERNATIONAL LEADING")):
            continue
        for line in body:
            if line.startswith("- "):
                m = _ITEM_HEAD.match(line)
                head = _item_key(m.group(1)) if m else ""
                continue
            text = line.strip()
            if not head or not text.startswith("ASSESSMENT: no recognised essential service; "):
                continue
            said, _, decision = text.partition(". Decision: ")
            kind = said.removeprefix("ASSESSMENT: no recognised essential service; ")
            if kind in _NO_EFFECT_KINDS and (decision == "monitor." or decision.startswith("monitor. ")):
                found.add(head)
    return found


def _without_effect(line: str, keys: set[str]) -> bool:
    if not line.startswith("• NEW: "):
        return False
    shown = _item_key(line.removeprefix("• NEW: "))
    return any(k.startswith(shown) or shown.startswith(k) for k in keys if len(shown) >= 15)


def _lower_priority(lines: list[str]) -> str:
    names = [bc._clean(x).removeprefix("• ").removeprefix("NEW: ") for x in lines]
    more = f"; and {len(names) - 3} more" if len(names) > 3 else ""
    return f"• Lower priority, no essential service or effect on services recorded (monitor): {'; '.join(names[:3])}{more}."


# ── warnings against the previous edition (PDB_P3_BRIEF_FIXES) ─────────────────

_EDITION = re.compile(r"(MORNING BRIEF|END-OF-DAY ASSESSMENT) — [A-Za-z]+ (\d{1,2} [A-Z][a-z]+ \d{4})")
_CUT = re.compile(r"^- \d+ further active warning")
_LEVELS = {"emergency warning": 3, "watch and act": 2, "advice": 1}


def _warning_rows(lines: list[str]) -> dict[tuple[str, str, str], tuple[str, str, str, str]]:
    """{(state, hazard, place): (severity, hazard, place, state)}; the higher level where a place is listed twice."""
    rows: dict[tuple[str, str, str], tuple[str, str, str, str]] = {}
    for line in lines:
        if m := _WARN.match(_plain(bc._clean(line))):
            severity, hazard, place, state = (x.strip() for x in m.groups())
            key = (state, hazard.lower(), " ".join(place.lower().split()))
            if key not in rows or _LEVELS.get(severity.lower(), 0) > _LEVELS.get(rows[key][0].lower(), 0):
                rows[key] = (severity, hazard, place, state)
    return rows


def _named_warning(row: tuple) -> str:
    severity, hazard, place, state = row
    return f"{severity} {hazard.lower()} at {place.split(',')[0].strip()} ({state})"


_HIGHER_WARNINGS = "• New, newly listed or upgraded official warnings are marked under disruptions and hazards."


def warning_changes(sections, warnings: list[str], dropped: int, previous: str, today: date | None) -> tuple[dict, list[str]]:
    """(marks for the listed warnings, lines) against the previous stored edition of today or yesterday. A level is called higher or
    lower only when both editions list the warning; absence from a list is never a downgrade, an end or an all-clear."""
    now = _warning_rows(warnings)
    kept = previous.split(f"\n{bc.MARKER}", 1)[-1]
    edition = _EDITION.search(kept)
    before: dict = {}
    then_cut = then_none = False
    if edition and today:
        then = _today(edition.group(2))
        if then and 0 <= (today - then).days <= 1:
            old = kept.split("\n")
            clock = [x for x in old if x.startswith("<i>") and _CLOCK.search(x)][:1]
            listed, late = _within_cutoff([x for x in old if x.startswith("- Warning:")], then, clock)
            before, then_cut = _warning_rows(listed), bool(late) or any(_CUT.match(x) for x in old)
            then_none = any(x.startswith("- Official warnings: none active") for x in old)
    if not before and not then_none:
        return {}, (["• Warning changes: not compared, as no earlier edition from today or yesterday holds a warning list."] if now else [])
    since = f"the {then.day} {then.strftime('%B')} {'morning brief' if edition.group(1).startswith('MORNING') else 'evening assessment'}"
    held = [x for _, body in sections for x in body]
    cut = bool(dropped) or any(_CUT.match(x) for x in held)
    if not now and not any(x.startswith("- Official warnings: none active") for x in held):
        return {}, [f"• Warning changes since {since}: cannot be told, as this edition holds no warning list. This is not an all-clear."]
    marks, counted, lower = {}, {}, []
    for key, row in now.items():
        level, was = _LEVELS.get(row[0].lower(), 0), before.get(key)
        if was is None:
            word = "newly listed" if then_cut else "new"
            mark = word
        elif was[0].lower() == row[0].lower():
            counted["unchanged"] = counted.get("unchanged", 0) + 1
            continue
        else:
            old_level = _LEVELS.get(was[0].lower(), 0)
            word = "level changed" if not (level and old_level) else "upgraded" if level > old_level else "downgraded"
            mark = f"{word} from {was[0]}"
            if level < 2:                                   # not listed one by one below, so it is named here
                lower.append(f"• Warning {word}: {_named_warning(row)}, previously {was[0]}.")
        counted[word] = counted.get(word, 0) + 1
        marks[(row[0], row[1].lower(), row[3], row[2].split(",")[0].strip())] = mark
    gone = [row for key, row in before.items() if key not in now]
    order = ("upgraded", "new", "newly listed", "downgraded", "level changed", "unchanged")
    summary = ", ".join(f"{counted[w]} {w}" for w in order if w in counted)
    if gone:
        summary += (", " if summary else "") + f"{len(gone)} " + ("not among those now listed" if cut else "no longer listed")
    lines = [f"• Warning changes since {since}: {summary or 'none in the listed warnings'}.", *lower]
    if gone:
        named = [_named_warning(r) for r in gone if _LEVELS.get(r[0].lower(), 0) != 1]
        advice = len(gone) - len(named)
        said = "; ".join(named + ([f"{advice} Advice warning(s)"] if advice else []))
        lines.append(f"• Warning{'s' if len(gone) > 1 else ''} {'not among those now listed' if cut else 'no longer listed'}: {said}. "
                     + ("This list holds only the most serious, so these may still be current. " if cut else "")
                     + "Absence does not show that a warning ended or was lowered; this is not an all-clear.")
    if then_cut and counted.get("newly listed"):
        note = "A newly listed warning may already have been active, as the earlier list held only the most serious."
        if gone:
            lines[-1] += f" {note}"
        else:
            lines.append(f"• Warning note: {note[0].lower()}{note[1:]}")
    return marks, [html.escape(x, quote=False) for x in lines]


def _warning_summary(warnings: list[str]) -> list[str]:
    """Official warnings by severity and place instead of one line each; effects are said to be unassessed once."""
    parsed, other = [], []
    for w in warnings:
        m = _WARN.match(_plain(w))
        (parsed if m else other).append(m.groups() if m else w)
    out = [html.escape(x, quote=False) for x in other if not x.startswith("Warning:")]
    order = {"emergency warning": 0, "watch and act": 1, "advice": 2}
    groups: dict[str, list[tuple]] = {}
    for severity, hazard, place, state in parsed:
        groups.setdefault(severity.strip(), []).append((hazard.strip(), place.strip(), state))
    for severity, rows in sorted(groups.items(), key=lambda kv: order.get(kv[0].lower(), 3)):
        states = sorted({r[2] for r in rows})
        places = "; ".join(f"{r[1].split(',')[0].strip()} ({r[0]}, {r[2]})" for r in rows[:3])
        out.append(html.escape(f"• {severity}: {len(rows)} warning(s) in {', '.join(states)}; {places}" + (f"; and {len(rows) - 3} more" if len(rows) > 3 else "") + ".", quote=False))
    if parsed:
        out.append("• Effects of these warnings on communities, services and infrastructure are not assessed here.")
    return out


def _dev_clean(line: str) -> str:
    """A development line in plain words: provenance in words, and whether the reporting is new or was already carried."""
    text = re.sub(r"\(FACT, from the body's own publication; related reporting predates the morning brief\)", "(official publication; reporting of it predates the morning brief, so previously reported)", line)
    text = re.sub(r"\(FACT, from the body's own publication\)", "(official publication)", text)
    return re.sub(r"^• DECISION or enforcement action:", "• Regulatory action:", text)


def _position(headline: list[dict], technical: list[dict], new: list[str], bluf: list[str], sector_rows: list[str], live_warning: bool,
              findings_changed: bool) -> list[str]:
    """The opening assessment: what matters for Australia and why, whether the position changed, and where the evidence does not reach. Built from the
    reviewed assessments' own sentences, word for word; nothing is added that the record does not already say."""
    if not headline:
        return ["• No current assessment is available. That is a gap in analysis, not a finding of low risk."]
    lines = []
    shown = sorted(headline, key=lambda j: (j["status"] == "standing", -j["score"]))[:4]       # new and revised assessments are never left out
    shown = sorted(shown, key=lambda j: -j["score"])
    for n, j in enumerate(shown, 1):
        currency = (j["fresh"] if j["status"] != "standing"
                    else f"standing since {_fmt_date(j['since'])}" if j["since"] else "standing")
        why = f" Why it matters: {_first(j['implication'])}" if j["implication"] and n == 1 else ""
        j["ref"] = n
        lines.append(f"• <b>{n}.</b> {lead_text(j['assessment'])} ({currency}; {j['confidence']} confidence.){why}")
        if j["relevance"] and (n == 1 or relevance_kind(j["relevance"]) == "applicability"):
            exposure = relevance_kind(j["relevance"]) == "exposure"
            lines.append(("  Australian exposure: " if exposure else "  Regulatory coverage (operational exposure not shown): ") + _first(j["relevance"]))
    changed = [j for j in shown if j["status"] != "standing"]
    if changed:
        parts = []
        for j in changed[:3]:
            reason = (j["change"].split(": ", 1)[1].rstrip(".") if ": " in j["change"]
                      else "newly issued" if j["status"] == "new" else "text revised with additional evidence; conclusion and confidence unchanged (reason in the portal)")
            parts.append(f"assessment {j['ref']} ({'new' if j['status'] == 'new' else 'revised'}): {_clip(reason, 200)}")
        lines.append("• Position since the last brief: changed. " + "; ".join(parts) + ".")
    else:
        lines.append("• Position since the last brief: no assessment has changed." + (" Research findings on open investigations have been updated (below)." if findings_changed else ""))
    if any("0 Australian incident" in x for x in bluf):
        lines.append("• No Australian operational incident or development met the materiality bar in the reporting collected. " + (
            "Given the coverage gaps below, that is limited reassurance, not an all-clear." if sector_rows else "That is not an all-clear."))
    none = [r.split(":", 1)[0] for r in sector_rows if "no permitted collection" in r]
    partial = [r.split(":", 1)[0] for r in sector_rows if "partial collection" in r or "not enough relevant evidence" in r]
    if none or partial:
        lines.append("• Where the evidence does not reach: " + (f"no collection for {', '.join(none)}" + ("; " if partial else "") if none else "")
                     + (f"only partial collection for {', '.join(partial)}" if partial else "") + ". For these areas the assessment cannot say whether anything changed.")
    if technical:
        lines.append(f"• {len(technical)} technical advisory item(s) without demonstrated Australian exposure are held in the daily layer and do not drive this assessment.")
    return lines


def _evening_position(items: list[dict], invs: list[dict], new: list[str], easing: list[str], stuck: list[str], sector_rows: list[str],
                      findings: dict[str, list[dict]], today: date | None, baseline: bool = True,
                      counts: tuple[tuple[int, int] | None, tuple[int, int] | None] = (None, None)) -> list[str]:
    """How the position moved since the morning brief, in a verdict first: improved, deteriorated or unchanged, for the areas collected only. A quiet day gets a
    short answer, not a repeat of standing assessments."""
    headline = [j for j in items if not j["technical"]]
    changed = [j for j in headline if j["status"] != "standing"]
    inv_changed = [i for i in invs if i["changed"] or i["new"]]
    today_iso = today.isoformat() if today else ""
    fresh_findings = [(inv, f) for inv, fs in findings.items() for f in fs if f.get("as_of", "") == today_iso]
    moved = bool(new or changed or inv_changed or fresh_findings)
    fixes = ea.fixes_enabled()
    if fixes and not (easing and not new and not changed):
        verdict = "cannot be assessed: no change in severity, duration, exposure or consequence is established"
    elif new and not (easing and len(easing) >= len(new)):
        verdict = "deteriorated: new monitored development(s) since 07:00"
    elif easing and not new and not changed:
        verdict = "improved: monitored disruption(s) are easing and nothing new has emerged"
    elif counts[0] and counts[1] and sum(counts[0]) != sum(counts[1]) and not moved:
        verdict = (f"{'improved' if sum(counts[0]) < sum(counts[1]) else 'deteriorated'}: open disruptions and hazards went from {sum(counts[1])} to {sum(counts[0])}"
                   " (a count does not show severity, duration or exposure)")
    elif moved:
        verdict = "changed in analysis, not in events: assessments or investigations were revised since 07:00"
    else:
        verdict = "unchanged: no new development, revised assessment or investigation change was detected since 07:00"
    none = [r.split(":", 1)[0] for r in sector_rows if "no permitted collection" in r]
    partial = [r.split(":", 1)[0] for r in sector_rows if "partial collection" in r or "not enough relevant evidence" in r]
    lines = [f"• Operational resilience outlook since 07:00: {verdict}. This applies to the areas collected only."]
    if none or partial:
        lines.append("• Insufficient coverage to assess change: " + ("no collection for " + ", ".join(none) + ("; " if partial else "") if none else "")
                     + (f"partial collection for {', '.join(partial)}" if partial else "") + ". Quiet there is not evidence of stability.")
    if not baseline and (items or not fixes):
        lines.append(f"• The morning brief carried no assessments to compare with, so new and changed cannot be told apart for the {len(items)} assessment(s) in force.")
    for j in [] if fixes else changed[:MAX_ASSESSMENTS]:
        reason = j["change"].split(": ", 1)[-1].rstrip(".") if j["change"] else ""
        lines.append(f"• {j['fresh'].split(',')[0]}: {lead_text(j['assessment'])} ({j['confidence']} confidence.)" + (f" Why it changed: {_clip(reason, 220)}." if reason else ""))
    for inv in [] if fixes else inv_changed:
        lines.append(f"• Investigation updated: {inv['name']}" + (f" ({_clip(inv['change'].split(': ', 1)[-1].rstrip('.'), 180)})." if inv["change"] else "."))
    tech = sum(1 for j in items if j["technical"] and j["status"] != "standing")
    if tech:
        lines.append(f"• {tech} technical advisory item(s) without demonstrated Australian exposure are in the daily layer.")
    if continuing := [x for x in stuck if not (fixes and _regulatory(x))]:
        lines.append(f"• {len(continuing)} previously reported incident(s) continue; they are not repeated here.")
    return lines


def _fmt_date(value: str | None) -> str:
    try:
        d = date.fromisoformat(str(value))
        return f"{d.day} {d.strftime('%B')}"
    except (TypeError, ValueError):
        return str(value or "")


def _investigation_lines(invs: list[dict], findings: dict[str, list[dict]]) -> list[str]:
    """What changed in each open investigation, and what research has since found, rather than that it exists. Corrected claims are shown as the corrected
    reading only, never restated."""
    out, quiet = [], []
    for inv in invs:
        found = findings.get(inv["id"], [])
        if not (inv["changed"] or inv["new"] or found):
            quiet.append(inv["name"])
            continue
        head = f"• <b>{inv['name']}</b>: {_clip(_first(inv['assessment']), 330)}"
        if inv["changed"] or inv["new"]:
            head += f" Change: {_clip(inv['change'].split(': ', 1)[-1].rstrip('.'), 200)}." if inv["change"] else " Updated."
        out.append(head)
        for f in found[:3]:
            label = _FINDING_LABEL.get(f["status"], f["status"])
            body = (f"{_clip(f['claim'], 110)}: " if f["status"] == "corrected" else f"{_clip(f['claim'], 170)}. ") + _clip(_first(f["finding"]), 260)
            limit = f" Limit: {_clip(_first(f['limits']), 170)}" if f["limits"] and f["status"] != "corrected" else ""
            out.append(f"  {label} (as of {_fmt_date(f['as_of'])}): {body}{limit}")
    if quiet:
        out.append("• No change: " + ", ".join(quiet) + ".")
    return out


_PAYMENTS = re.compile(r"austraclear|\brits\b|payments|settlement|card", re.IGNORECASE)


def _warning_groups(major: list) -> list[tuple[str, str, str, list[str]]]:
    """Warnings grouped by level, hazard and state, highest level first, so that no warning is ever described with another warning's level, hazard or state."""
    groups: dict[tuple[str, str, str], list[str]] = {}
    for severity, hazard, place, state in sorted(major, key=lambda r: 0 if r[0].strip().lower() == "emergency warning" else 1):
        names = groups.setdefault((severity.strip(), hazard.strip().lower(), state), [])
        name = place.split(",")[0].strip()
        if name not in names:
            names.append(name)
    return [(*key, names) for key, names in groups.items()]


def _named(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _warning_phrase(groups: list[tuple[str, str, str, list[str]]], limit: int = 3) -> str:
    """The highest groups in words; any not named are counted, never silently left out."""
    left = len(groups) - limit
    return "; ".join(f"{severity} {hazard} at {_named(names)} ({state})" for severity, hazard, state, names in groups[:limit]) + (
        f"; and {left} further warning group(s) listed under disruptions and hazards" if left > 0 else "")


def _forward_watch(items: list[dict], invs: list[dict], sections, today: date | None, horizon: int, limit: int = 4, major: list | None = None,
                   meanings: dict | None = None, watch_items: list[dict] | None = None) -> list[str]:
    """What external developments would mean for Australia, led by the most consequential themes (active hazards, payments resilience, cyber threat) before
    regulatory publications. A review date of ours is never shown as an event, and escalation of a warning is kept apart from confirmed disruption."""
    ranked: list[tuple[int, str]] = []
    dated = []
    for j in items:
        if j["technical"]:
            continue
        for indicator, trigger, _check in j["watch"]:
            when = parse_when(f"{indicator} {trigger}", today) if _DATE_TEXT.search(f"{indicator} {trigger}") else None
            if when is not None and today and 0 <= (when - today).days <= horizon:
                dated.append((when, indicator, trigger))
            elif when is None:
                means = next((m for match, m in (meanings or {}).get(j["id"], []) if match.lower() in indicator.lower()), "")
                theme = j.get("theme") or f"Australia's {area_name(j['area'])[0].lower()} outlook"
                line = f"• {indicator.split(',')[0]}: {means}" if means else f"• {indicator}: if {trigger}, that would bear on {theme}."
                ranked.append((2 if _PAYMENTS.search(indicator) else 6 + (0 if means else 1), line))
    if major:
        groups = _warning_groups(major)
        if len(groups) == 1:
            severity, hazard, state, names = groups[0]
            subject = f"{severity} {hazard} warnings at {_named(sorted(names))} ({state})"
        else:
            subject = f"Active warnings, {_warning_phrase(groups)}"
        below = [g[0].lower() != "emergency warning" for g in groups]
        if all(below):
            outlook = "escalation to an Emergency Warning would raise the hazard level but is not itself evidence of disruption"
        elif any(below):
            outlook = "escalation of a lower-level warning to an Emergency Warning would raise the hazard level but is not itself evidence of disruption"
        else:
            outlook = "an Emergency Warning states the hazard level and is not itself evidence of disruption"
        hazard_line = f"• {subject}: {outlook}; reported loss of power, telecommunications or road access would be."
        if ea.fixes_enabled():
            hazard_line = ("• Warnings listed above: a warning level is not itself evidence of disruption; reported loss of power, "
                           "telecommunications or road access would be.")
        ranked.append((0, hazard_line))
    for item in watch_items or []:
        if today and str(item.get("until") or "9999") < today.isoformat():
            continue
        ranked.append((int(item.get("rank") or 4), f"• {item['text']}: {item['meaning']}"))
    ranked += [(3, f"• {w.day} {w.strftime('%B')}: {what}. If {trig}, that would bear on Australian resilience.") for w, what, trig in sorted(set(dated))[:3]]
    expected = [re.sub(r"\s*\[inc-[0-9a-f]{10}\]|\.\s*Next check:.*$", "", bc._clean(x)) for x in bc._find(sections, "OVERNIGHT WATCH", "FORWARD WATCH") if x.startswith("- ") and usable_record(x)]
    ranked += [(1, f"• {x}") for x in expected if _australian(x)][:2]
    seen, out = set(), []
    for _rank, line in sorted(ranked, key=lambda r: r[0]):
        key = line.split(":")[0].lower()
        if key not in seen and len(out) < limit:
            seen.add(key)
            out.append(line)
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
        if sector == "energy" and "news" in part.lower():     # news about a sector is not authoritative data on its operation
            rows.append(ENERGY_NEWS_ONLY + (", so today's requirement is unserved" if unserved else ""))
        elif part:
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
    collecting = re.search(r"Collecting: (.*?)\.(?= (?:Partial collection|Not collected|Emergency|Check|A quiet))", (notice or "") + " ")
    out = []
    if collecting:
        out.append(f"Collected (a quiet result here means no material change was detected): {collecting.group(1)}.")
    if rows:
        out.append("Insufficient coverage to assess change: " + "; ".join(rows) + ".")
    elif missing:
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
    cutoff = int(clock.group(1).split(":")[0]) * 60 + int(clock.group(1).split(":")[1]) + CUTOFF_GRACE_MINUTES   # generation and sending take minutes after the label time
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


_AU = re.compile(r"\b(?:australia\w*|nsw|vic|victoria|qld|queensland|tas|tasmania|wa\b|south australia|northern territory|act\b|canberra|sydney|melbourne|brisbane|perth|adelaide|"
                 r"telstra|optus|nbn|vodafone|tpg|asx|apra|asic|rba|reserve bank|acma|acsc|ato\b|aemo|cba|nab|anz|westpac)\b", re.IGNORECASE)
_CONSEQUENCES = (("bushfire", "road closures, evacuations and disruption to power and telecommunications"), ("fire", "road closures, evacuations and disruption to power and telecommunications"),
                 ("flood", "road and rail closures and local power and telecommunications disruption"), ("storm", "power outages and transport disruption"),
                 ("cyclone", "power outages, transport and port disruption"), ("wind", "power outages and transport disruption"), ("heat", "grid demand stress and transport disruption"))
_SIGNIFICANT = ("emergency warning", "watch and act")


def _australian(text: str) -> bool:
    return bool(_AU.search(text))


def _hazard_section(warnings: list[str], incidents: list[str], marks: dict | None = None, compared: list[str] | None = None,
                    low: list[str] | None = None) -> list[str]:
    """Significant warnings first, with hazard, place, severity and what that kind of hazard typically does to operations (said to be typical, not assessed for the
    event); lesser warnings in one line. Australian operational disruptions follow; none is said plainly."""
    parsed = []
    for w in warnings:
        m = _WARN.match(_plain(w))
        if m:
            parsed.append(m.groups())
    out = []
    major = [r for r in parsed if r[0].strip().lower() in _SIGNIFICANT]
    major.sort(key=lambda r: 0 if r[0].strip().lower() == "emergency warning" else 1)
    groups: dict[tuple, list[str]] = {}
    for severity, hazard, place, state in major:
        groups.setdefault((severity.strip(), hazard.strip().lower(), state), []).append(place.split(",")[0].strip())
    fixes = ea.fixes_enabled()
    for (severity, hazard, state), places in list(groups.items())[:5]:
        listed = ", ".join(places[:4]) + (f" and {len(places) - 4} more" if len(places) > 4 else "")
        said = [(p, (marks or {}).get((severity, hazard, state, p))) for p in places]
        if any(mark for _p, mark in said):                  # a changed warning is never inside "and N more"
            listed = ", ".join(f"{p} [{mark}]" if mark else p for p, mark in said)
        out.append(html.escape(f"• {severity}: {hazard}{'s' if len(places) > 1 else ''} at {listed} ({state}).", quote=False))
    if fixes and major:
        if len(groups) > 5:
            out.append(f"• {len(groups) - 5} further warning group(s) are not listed.")
        out.append("• Effects of these warnings are not assessed here.")
    elif major:
        kinds = " ".join(h.lower() for _s, h, _p, _st in major)
        seen, phrases = set(), []
        for word, consequence in _CONSEQUENCES:
            if word in kinds and consequence not in seen:
                seen.add(consequence)
                phrases.append(f"{word if word != 'fire' else 'bushfire'}: {consequence}")
        if phrases:
            out.append("• Typical consequences of this hazard type, not assessed for these events: " + "; ".join(phrases[:1]) + ".")
    minor = [r for r in parsed if r[0].strip().lower() not in _SIGNIFICANT]
    if minor and not major:
        out.append(f"• Lower-level advice warnings are active in {', '.join(sorted({r[3] for r in minor}))} with no indicated operational impact.")
    if not parsed:
        out += [html.escape(f"• {w}", quote=False) for w in warnings if not w.startswith("Warning:")]
    out += compared or []
    ops = [_dev_clean(x) for x in incidents if _australian(x)]
    if low:
        out += [*ops[:4], _lower_priority(low)]
    else:
        out += ops[:4] if ops else ["• No Australian service disruption or hazard in the collected reporting met the reporting threshold."]
    return out


REVIEW_STATEMENT = "Judgements are AI-drafted and checked by a second AI pass; not human verified."


def _limitations(sector_rows: list[str], texts: list[str], judged: bool = True) -> list[str]:
    """One short paragraph. A specific gap is named only where an assessment or investigation shown in the product depends on that sector."""
    none = [r.split(":", 1)[0] for r in sector_rows if "no permitted collection" in r]
    partial = [r.split(":", 1)[0] for r in sector_rows if "partial collection" in r and not r.startswith("physical hazards")]
    parts = []
    if none or partial:
        gaps = ([f"absent for {' and '.join(none)}"] if none else []) + ([f"partial for {', '.join(partial)}"] if partial else [])
        parts.append(f"Collection is {' and '.join(gaps)}; silence in those areas is not evidence of stability.")
    blob = " ".join(texts).lower()
    if any(r.startswith(ENERGY_NEWS_ONLY) for r in sector_rows):
        parts.append("Energy news and policy reporting is collected, but it is not authoritative operational data: AEMO notices and grid outage data are still not collected.")
    row = next((r for r in sector_rows if r.startswith("telecommunications")), "")
    if row and "triple zero" in blob and "telecommunications" not in none:
        parts.append("Outage data from Telstra, Optus, NBN and Vodafone is not collected, which limits the Triple Zero assessment.")
    if not ea.fixes_enabled():
        parts.append("Assessments are AI-drafted and independently AI-reviewed, not human-verified; detail is in the portal.")
    elif judged:                                       # said only where a reviewed judgement stands behind the brief
        parts.append(REVIEW_STATEMENT)
    if not parts:                                      # the section is never empty: others are placed before it
        parts.append("Only the sources collected are covered; silence is not evidence of stability.")
    return [" ".join(parts)]


_REGULATORY_WORDS = re.compile(r"\b(?:apra|rba|reserve bank|asic|acma|home affairs|regulators?|regulator's|rules|council of financial|consultation|standard|designat\w+|supervis\w+)\b", re.IGNORECASE)


def _executive(shown: list[dict], syn: dict | None, warnings_major: list[tuple], incidents_au: list[str], sector_rows: list[str], findings_recent: bool,
               texts: dict | None = None) -> list[str]:
    """The collective position as prose: what the intelligence adds up to, whether it is regulatory direction or operational conditions, why it matters. It names the
    subject but does not repeat the assessments' text, which the outlook carries. Reviewed executive wording from the register is used when it exists."""
    pool = ([syn] if syn else []) + shown
    if not pool:
        return ["No current assessment is available. That is a gap in analysis, not a finding of low risk."]
    themes = [re.sub(r"\s*\([^)]*\)", "", j["theme"]) for j in shown[:4] if j.get("theme")]
    written = (texts or {}).get((syn["id"], "executive"), "") if syn else ""
    first = written or (_clip(lead_text(syn["assessment"]), 520) if syn else "")
    regulatory = bool(shown) and sum(bool(_REGULATORY_WORDS.search(j["assessment"])) for j in shown) >= max(1, (len(shown) * 3) // 4)
    hazard = ""
    if warnings_major and ea.fixes_enabled():        # each warning is named once, under disruptions and hazards
        hazard = " No infrastructure impact from the active official warnings listed below is reported in the sources collected."
    elif warnings_major:
        hazard = f" No infrastructure impact is reported in the sources collected for the active warnings: {_warning_phrase(_warning_groups(warnings_major))}."
    topics = ("; ".join(themes[:-1]) + f"; and {themes[-1]}") if len(themes) > 1 else (themes[0] if themes else "")
    if incidents_au and ea.fixes_enabled():          # a hazard report is not called a disruption
        conditions = f"On operational conditions, {len(incidents_au)} Australian incident or hazard report(s) are given below." + hazard
    elif incidents_au:
        conditions = f"On operational conditions, {len(incidents_au)} Australian disruption(s) are reported below; the assessments in force do not describe operational failure." + hazard
    elif regulatory:
        conditions = ("This is regulatory direction rather than operational failure" + ("" if written or not topics else f" ({topics})")
                      + ": no Australian service disruption met the reporting threshold." + hazard)
    else:
        conditions = "On operational conditions, no Australian service disruption met the reporting threshold." + hazard
    sig = syn or shown[0]
    why = re.sub(r"\s*\((?:forecast|illustrative)[^)]*\)", "", _trim(_first(sig["implication"]), 200)) if sig["implication"] else ""
    lead = f"{first} {conditions}".strip()
    return [lead, why] if why else [lead]


def _morning_status(shown: list[dict], changed_invs: list[dict], major: list, incidents_au: list[str]) -> str:
    """The opening line when no new synthesis was written: what is new or revised, then the operating conditions."""
    new = sum(1 for j in shown if j["status"] == "new")
    revised = sum(1 for j in shown if j["status"] == "changed")
    said = ", ".join(x for x in (f"{new} new assessment(s)" if new else "", f"{revised} revised" if revised else "",
                                 f"{len(changed_invs)} investigation(s) updated" if changed_invs else "") if x)
    lead = f"Since the last brief: {said}, set out below." if said else "No assessment or investigation is new or changed since the last brief."
    if incidents_au:
        conditions = f" {len(incidents_au)} Australian incident or hazard report(s) are given below."
    else:
        conditions = " On operational conditions, no Australian service disruption met the reporting threshold."
    if major:
        conditions += " Official warnings are listed under disruptions and hazards; no infrastructure impact from them is reported in the sources collected."
    return lead + conditions


def _publication(line: str) -> bool:
    return "regulator publication, not a decision:" in line or "PUBLICATION (not a decision" in line


def _regulatory(line: str) -> bool:
    return "DECISION" in line or "Regulatory action" in _dev_clean(line) or _publication(line)


QUIET_OFFICIAL_LIMIT = 3


_HEADLINE_REASON = re.compile(r"classified (?:as a publication: headline names|on (?:the headline )?[\w ]*?wording)[^;()]*(?=[;)])|nature taken from the headline only")


def _short_basis(text: str) -> str:
    """The same provenance in fewer words: whose publication, whether reported before, and that only the headline was read."""
    text = text.replace("FACT, from the body's own publication", "official publication").replace(
        "related reporting predates the morning brief", "reported before")
    return _HEADLINE_REASON.sub("from the headline only", text)


def _official_entries(sections, listed: list[str]) -> list[str]:
    """Regulator actions and legislation entries held by the full brief: the regulation-and-policy lines and the monitored lines
    marked regulatory. Cluster references and source keys are dropped; nothing is added or interpreted."""
    held = [x for x in bc._find(sections, "PROFESSIONAL AND SECTOR")]
    start = next((n for n, x in enumerate(held) if x.startswith("Regulation and policy since")), None)
    policy = [x for x in held[start + 1:] if x.startswith("- ")] if start is not None else []
    out: dict[str, None] = {}
    for line in [*policy, *(x for x in listed if _regulatory(x))]:
        text = re.sub(r" ?\[[^\]]*#?[0-9a-f]{8,10}\]", "", bc._clean(line)).lstrip("-• ").strip()
        if ea.fixes_enabled():
            text = _short_basis(text)
        if text and not text.startswith("No regulatory development") and "further regulatory item" not in text:
            out.setdefault(html.escape(_plain(text), quote=False), None)
    return list(out)


def _outlook_lines(shown: list[dict]) -> list[str]:
    """Persistent and emerging risk: the conclusion, its confidence and, when it is short enough to say whole, what is not known. What happened, and why it matters, is under the developments."""
    out = []
    for j in [x for x in shown if x.get("kind") != "synthesis"]:
        caveat = " Regulatory coverage only." if j["relevance"] and relevance_kind(j["relevance"]) == "applicability" else ""
        unknown = _first(j["limit"]) if j["limit"] else ""
        out.append(f"• <b>{_trim(lead_text(j['assessment']), 260)}</b> ({j['confidence']} confidence){caveat}" + (f" Not known: {unknown}" if unknown and len(unknown) <= 100 else ""))
    return out


_DISPLAYED_AGO = 3


def _event_label(dates: list[str], today: date | None, status: str) -> str:
    """New event, newly published information, newly discovered historical information, or a new assessment of an existing development."""
    if dates and today:
        try:
            newest = max(date.fromisoformat(d[:10]) for d in dates)
        except ValueError:
            newest = None
        if newest is not None:
            age = (today - newest).days
            if age <= _DISPLAYED_AGO:
                return "Newly published"
            return f"Newly discovered historical information (published {newest.day} {newest.strftime('%B')})"
    return "New assessment of an existing development" if status != "new" else "New assessment"


def _investigation_outlook(invs: list[dict]) -> list[str]:
    out = []
    for inv in invs:
        text = re.sub(r"^Australian regulators now agree that", "Joint statements from Australian financial regulators (APRA, ASIC and the RBA) say that", _first(inv["assessment"]))
        out.append(f"• <b>{inv['name']}</b>: {_trim(text, 340)}")
    return out


def finding_changes(today: date | None, evening: bool, path=None) -> dict[tuple[str, str], str] | None:
    """{(investigation, claim): what changed} for research findings whose recorded content changed since the previous brief
    (07:00 today for the evening, 18:00 yesterday for the morning). "" means first recorded since then. A finding that is only recorded
    again is not a change. None when the register cannot be read, so nothing is suppressed on missing evidence."""
    if today is None:
        return None
    try:
        from core.security import public_agent_route as route
        path = path or route.investigations_dir() / "register.jsonl"
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh.read().splitlines() if x.strip()]
        day, hour = (today, 7) if evening else (today - timedelta(days=1), 18)
        cutoff = datetime(day.year, day.month, day.day, hour, tzinfo=ZoneInfo("Australia/Melbourne"))
        held: dict[tuple[str, str], dict] = {}
        out: dict[tuple[str, str], str] = {}
        for r in rows:
            if r.get("type") != "case_note" or not isinstance(r.get("research_findings"), list):
                continue
            at = datetime.fromisoformat(str(r.get("at")).replace("Z", "+00:00"))
            for f in r["research_findings"]:
                key = (str(r.get("id")), str(f.get("claim") or "")[:500])
                now_held = {k: str(f.get(k) or "") for k in ("status", "finding", "limits")}
                before = held.get(key)
                held[key] = now_held
                if before == now_held or at <= cutoff:
                    continue
                words = [w for k, w in (("status", "status"), ("finding", "what was found"), ("limits", "stated limits"))
                         if before and before[k] != now_held[k]]
                out[key] = "" if not before else " and ".join(words) + " revised"
        return out
    except Exception:  # noqa: BLE001 - cannot tell: the caller keeps the finding
        return None


_PORTAL = (("; detail is in the portal.", "."), (" (reason in the portal)", ""), ("; and {n} more in the dossier", "; and {n} more"),
           (" Wording and limits are in the portal.", ""))


# ── wording that must hold on every rendering path (PDB_P3_BRIEF_FIXES) ───────

_REVIEW_CLAIMS = tuple((re.compile(p, re.IGNORECASE), r) for p, r in (
    (r"\bindependently AI[- ](?:reviewed|checked|verified)\b", "checked by a second AI pass"),
    (r"\bAI[- ](?:reviewed|checked|verified) independently\b", "checked by a second AI pass"),
    (r"\bindependently (?:reviewed|checked|verified) by (?:an? )?(?:second |separate )?(?:AI|model)(?: reviewer| pass)?\b",
     "checked by a second AI pass"),
    (r"\b(?:reviewed|checked|verified) by an independent (?:AI|model)(?: reviewer| review| pass)?\b", "checked by a second AI pass"),
    (r"\b(?:an )?independent (?:second[- ])?AI(?:[- ](?:evidence )?(?:review|reviewer|check|verification|pass))\b", "a second AI pass"),
    (r"\b(?:an )?independent AI\b(?= review| check|, not human)", "a second AI pass"),
))
_POINTERS = tuple((re.compile(p, re.IGNORECASE), r) for p, r in (
    (r"; detail is in the portal\.", "."),
    (r" \(reason in the portal\)", ""),
    (r"; and (\d+) more in the dossier", r"; and \1 more"),
    (r" ?Wording and limits are in the portal\.", ""),
    (r"(?m)^(?:• )?Evidence, reasoning, alternatives and history: portal brief panel[^\n]*\n?", ""),
    (r"Facts, publications, register rows and history are in the portal at /intelligence-workbench/investigations\.",
     "Facts, publications, register rows and history are not included here."),
    (r"\bIn the portal: ", "Not included here: "),
    (r"could NOT be written for the portal today", "could NOT be written today"),
    (r" ?See the portal\.", ""),
    (r" ?The portal has the full text\.", ""),
    (r" ?Read it in the portal or check the Telegram transport\.", " Check the Telegram transport."),
    (r" ?\((?:full )?(?:detail|reasons?|evidence|history)(?: is| are)? in the portal\)", ""),
    (r"[;,] (?:full )?(?:detail|reasons?|evidence|history)(?: is| are)? in the portal\b", ""),
    (r" ?/intelligence-workbench[\w/#?=&.-]*[\w/]", ""),
))


def honest_wording(text: str) -> str:
    """No pointer to the retired portal, and review described as what it was: a second AI pass, never an independent one."""
    for rx, new in (*_POINTERS, *_REVIEW_CLAIMS):
        text = rx.sub(new, text)
    return text


_WARNINGS_LISTED = re.compile(r"(?m)^[•-] (?:<b>)?(?:Warning: )?(?:Emergency Warning|Watch and Act)\b|Official warnings are active|"
                              r"Active Watch and Act|Active Emergency Warning|Lower-level advice warnings are active|"
                              r"active official warnings listed")
_NONE_REPORTED = "• No Australian service disruption is reported in the sources collected; the warnings listed are hazard warnings, not reported disruptions."


def _threshold_wording(text: str) -> str:
    """"Nothing met the threshold" never sits beside a listed warning as if nothing were happening."""
    if not _WARNINGS_LISTED.search(text):
        return text
    text = text.replace("• No Australian service disruption or hazard in the collected reporting met the reporting threshold.", _NONE_REPORTED)
    text = re.sub(r"[Nn]o Australian service disruption met the reporting threshold",
                  lambda m: m.group(0)[0] + "o Australian service disruption is reported in the sources collected", text)
    text = text.replace("Nothing met the change threshold since 07:00", "No change in monitored events was established since 07:00")
    text = text.replace("No Australian incident, current hazard or service disruption met the materiality bar",
                        "No Australian incident or service disruption met the news-reporting selection rules (official warnings are "
                        "listed separately)")
    text = re.sub(r"(No Australian (?:development|operational incident or development)) met the materiality bar",
                  r"\1 beyond the official warnings met the news-reporting selection rules", text)
    text = re.sub(r"\bcurrent hazards: 0\b", "hazards in news reporting: 0 (official warnings are listed separately)", text)
    text = text.replace("No material change in monitored events or regulator actions since 07:00.",
                        "No material change in monitored events or regulator actions since 07:00 (official warnings are listed separately).")
    return text


_HEADING = re.compile(r"^<b>(.*)</b>$")
_LABEL = re.compile(r"^(?:(?:new event|new|escalating|deteriorating|improving|resolved|confirmation strengthened|further reporting|"
                    r"lower priority, no essential service or effect on services recorded \(monitor\)|"
                    r"hazard|regulatory decision(?: or (?:enforcement )?action)?|regulatory action|regulator publication, not a decision)"
                    r"(?:, international)?(?::| (?=regulat|new)))\s*", re.IGNORECASE)
_SUFFIX = re.compile(r"\s(?:consequence: cannot|effect: |why it matters).*$|(?:\s*\([^()]*(?:\([^()]*\))?[^()]*\))+\.?$")


def _bullet_body(line: str) -> str:
    return " ".join(html.unescape(re.sub(r"</?[bi]>", "", line)).split()).casefold().removeprefix("• ").removeprefix("- ")


def headline_core(line: str) -> str:
    """The headline a bullet is about, without its label, qualification or consequence; "" when the bullet is not a short item."""
    body, before = _bullet_body(line), None
    while body != before:
        before, body = body, _LABEL.sub("", body)
    body = _SUFFIX.sub("", body).strip(" .")
    return body[:60] if 25 <= len(body) <= 220 else ""


def _warning_line(plain: str) -> bool:
    return plain.startswith(("official warning", "warning", "emergency warning", "watch and act", "advice", "lower-level advice")) \
        or "restoration:" in plain


_SUBHEADING = re.compile(r"^<i>[^<]{2,80}:</i>$")


def _without_empty_subheadings(lines: list[str]) -> list[str]:
    """A sub-heading such as "Next 7 days:" is kept only when an item follows it."""
    following = lambda i: next((x for x in lines[i + 1:] if x.strip()), "")
    item = lambda x: x.startswith(("• ", "  ")) and not x.startswith(("• Not restated", "• Watch items already", "• Developments already"))
    return [x for i, x in enumerate(lines) if not (_SUBHEADING.match(x) and not item(following(i)))]


def _once(lines: list[str], earlier: str) -> list[str]:
    """Each item once in the edition; watch items and developments already given unchanged are counted, not repeated."""
    given = {_bullet_body(x) for x in earlier.split("\n") if x.startswith("• ")}
    given_developments = {_bullet_body(x).split("): ", 1)[1] for x in earlier.split("\n")
                          if x.startswith("• <b>") and "): " in x and len(_bullet_body(x).split("): ", 1)[1]) > 80}
    heading, seen, out = "", [], []
    dropped: dict[str, int] = {}
    dropping = False                       # a bullet left out takes its indented commentary with it: no orphaned lines
    reader = _reader_on()
    for line in lines:
        if found := _HEADING.match(line):
            heading = found.group(1).upper()
        if reader and line.startswith("  ") and dropping:
            continue
        dropping = False
        if not line.startswith("• "):
            out.append(line)
            continue
        plain = _bullet_body(line)
        if not _warning_line(plain):
            core = headline_core(line)
            if core and any(core.startswith(k) or k.startswith(core) for k in seen):
                dropping = reader
                continue
            if core:
                seen.append(core)
            watch = heading in ("TODAY'S FORWARD WATCH", "OVERNIGHT AND TOMORROW", "WATCH")
            if watch and plain in given and "warnings listed above" not in plain:
                dropped["Watch items"] = dropped.get("Watch items", 0) + 1
                dropping = reader
                continue
            if heading.startswith(("PRIORITY INTELLIGENCE", "PRIORITY DEVELOPMENTS") if reader else "PRIORITY INTELLIGENCE") and "): " in plain \
                    and plain.split("): ", 1)[1] in given_developments:
                dropped["Developments"] = dropped.get("Developments", 0) + 1
                dropping = reader
                continue
        out.append(line)
    if reader:
        out = _without_empty_subheadings(out)
    for what, n in dropped.items():
        note = f"• {what} already given and unchanged, not repeated: {n}."
        words = "WATCH" if what == "Watch items" else ("PRIORITY" if reader else "PRIORITY INTELLIGENCE")
        start = next((i for i, x in enumerate(out) if (m := _HEADING.match(x)) and (words in m.group(1).upper()
                      or (words == "WATCH" and "OVERNIGHT" in m.group(1).upper()))), None)
        if start is None:
            out += ["", note]
            continue
        end = next((i for i in range(start + 1, len(out)) if not out[i].strip() or _HEADING.match(out[i])), len(out))
        out.insert(end, note)
    following = lambda i: next((x for x in out[i + 1:] if x.strip()), "")
    return [x for i, x in enumerate(out)
            if not (_HEADING.match(x) and x != lines[0] and (not following(i) or _HEADING.match(following(i))))]


def finish_edition(text: str, earlier: str = "") -> str:
    """The last pass over a brief before it is stored and sent. Only the delivered part is touched; the full detail below the
    marker is not. ``earlier``: recently delivered briefs. Items are removed only from the compact form (the marker is present):
    a brief sent whole keeps every line, because the next brief is compared with them."""
    marker = f"\n{bc.MARKER}"
    head = text.split(marker, 1)[0]
    rest = text[len(head):]
    if rest:
        head = re.sub(r"\n{3,}", "\n\n", "\n".join(_once(head.split("\n"), earlier)))
    return _threshold_wording(honest_wording(head)) + rest


def without_portal(text: str) -> str:
    """The delivered text without pointers to the portal (the frontend is being retired)."""
    for old, new in _PORTAL:
        if "{n}" in old:
            text = re.sub(re.escape(old).replace(re.escape("{n}"), r"(\d+)"), new.replace("{n}", r"\1"), text)
        else:
            text = text.replace(old, new)
    return text


def _priority_developments(shown: list[dict], new, easing, stuck, findings: dict[str, list[dict]], invs, today: date | None, changes: dict[str, dict] | None = None,
                           texts: dict | None = None, changed_findings: dict | None = None) -> list[str]:
    """What happened, typed as a new event, newly published information, newly discovered older information or a new assessment, each with why it matters to
    resilience. Corrected or unsubstantiated research stays in the investigation records and surfaces here only when its status materially changes."""
    parts = (texts or {}).get("parts", {})
    out = []
    fixes = ea.fixes_enabled()
    publications = [x for x in new if fixes and _publication(x) and _australian(x)]
    for line in [x for x in new if _australian(x) and x not in publications][:2]:
        out.append(f"• <b>New event</b>: {_dev_clean(line).lstrip('• ').removeprefix('NEW ').removeprefix('NEW: ')}"
                   + (" Consequence: cannot be assessed from the reporting held." if fixes else ""))
    for j in shown:
        if j["status"] == "standing" or j.get("kind") == "synthesis":
            continue
        known = (changes or {}).get(j["id"], {})
        written = parts.get((j["id"], "development"), "")
        added = [f for f in j.get("facts", []) if f not in j.get("prior_facts", set())]
        fresh_facts = known.get("new_facts") or (added or ([] if fixes else j.get("facts", [])[-1:]))   # an old fact is never given as new
        if fixes:
            out.append(_changed_judgement(j, written or (_trim(_first(fresh_facts[0]), 290) if fresh_facts else ""), known, today, written))
            continue
        if not written and not fresh_facts:
            continue
        if written:
            happened = written
        else:
            happened = _trim(_first(fresh_facts[0]), 290)
            happened = happened if happened.endswith((".", "…")) else happened + "."
        why = _trim(_first(j["implication"]), 230) if j["implication"] else ""
        dates = sorted(set(known.get("new_dates", []))) if written else ([known["first_date"]] if known.get("first_date") else known.get("new_dates", []))
        label = _event_label(dates, today, j["status"])
        if written and len(dates) > 1 and label.startswith("Newly discovered"):
            when = " and ".join(f"{date.fromisoformat(d[:10]).day} {date.fromisoformat(d[:10]).strftime('%B')}" for d in (dates[0], dates[-1]))
            label = f"Newly discovered historical information (published {when})"
        out.append(f"• <b>{label}</b> ({j['confidence']} confidence): {happened}" + (f" Why it matters: {why}" if why else ""))
    for inv in invs:
        if (inv["changed"] or inv["new"]) and inv["change"]:
            out.append(f"• <b>Investigation update, {inv['name']}</b>: {_trim(inv['change'].split(': ', 1)[-1].rstrip('.'), 220)}.")
    cutoff = (today - timedelta(days=1)).isoformat() if today else ""
    for key, fs in findings.items():
        for f in fs[:6]:
            what_changed = None
            if changed_findings is not None:
                what_changed = changed_findings.get((key, f["claim"]))
                if what_changed is None:
                    continue                                    # nothing changed since the previous brief: not repeated
            if f["status"] == "reported_unverified" and f.get("as_of", "") >= cutoff:
                custom = next((t for m, t in reversed((texts or {}).get("findings", [])) if m in f["claim"]), "")
                if custom:
                    head, _, rest = custom.partition(":")
                    out.append(f"• <b>{head}</b>:{rest}")
                else:
                    limit = f" {_clip(_first(f['limits']), 320)}" if f["limits"] else ""
                    out.append(f"• <b>Reported, unverified</b>: {_clip(f['claim'], 190)}. {_clip(f['finding'], 760)}{limit}")
                if what_changed:
                    out[-1] += f" Changed since the last brief: {what_changed}."
    for line in publications[:2]:
        out.append(f"• <b>Regulator publication, not a decision</b>: {line.split(': ', 1)[1]} (from the headline only; effect not assessed)")
    if len(publications) > 2:
        out.append(f"• {len(publications) - 2} further regulator publication(s) not listed.")
    return out


_LIMITING = re.compile(r"\b(?:not|no|nothing|none|never|neither|nor|without|unverified|unconfirmed|unknown|unclear|inference|forecast|draft|yet|"
                       r"only|may|might|could|if|alleg\w+|cannot)\b|n't\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|no|nothing|none|never|neither|nor|without|unverified|unconfirmed|unknown|unclear|inference|cannot)\b|n't\b",
                       re.IGNORECASE)
_PURPOSE = re.compile(r"\b(?:aims? to|intends? to|(?:is|are) intended to|designed to|seeks to)\b", re.IGNORECASE)


def _sentence_list(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())) if x]


def _core_of_development(text: str) -> str:
    """Reviewed development wording without a later sentence that only states a publisher's aim. A sentence with a limit or a figure,
    and every other sentence, stays."""
    return " ".join(x for n, x in enumerate(_sentence_list(text))
                    if not n or not _PURPOSE.search(x) or _LIMITING.search(x) or re.search(r"\d", x))


def _stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z]{3,}", text.casefold()) if w not in ("the", "and", "for", "its", "has", "are", "that", "with")}


def _without_restated(synthesis: str, developments: list[str]) -> str:
    """The synthesis without a later sentence that a development below already says. The first sentence and any sentence with a
    negation or other limit on the conclusion always stay."""
    below = [_stems(x) for x in developments]

    def restated(sentence: str) -> bool:
        words = _stems(sentence)
        limits = {w.casefold()[:6] for w in _LIMITING.findall(sentence) if len(w) > 2}
        return len(words) >= 6 and not _NEGATION.search(sentence) and any(limits <= b and len(words & b) >= 0.75 * len(words) for b in below)

    return " ".join(x for n, x in enumerate(_sentence_list(synthesis)) if not n or not restated(x))


def _changed_judgement(j: dict, happened: str, known: dict, today: date | None, written: str) -> str:
    """One new or revised assessment: what is new or changed, then the consequence the record states, else that it states none."""
    dates = sorted(set(known.get("new_dates", []))) if written else ([known["first_date"]] if known.get("first_date") else
                                                                   known.get("new_dates", []))
    label = "New assessment" if j["status"] == "new" else "Revised assessment"
    if happened and dates and today:
        event = _event_label(dates, today, j["status"])
        label += f", {event[0].lower()}{event[1:]}"
    reason = j.get("why_changed") or (j["change"].split(": ", 1)[1].rstrip(".") if ": " in j["change"] else "")
    lead = _clip(lead_text(j["assessment"]), 330)
    said = _core_of_development(written) or lead   # reviewed development wording says what happened and stands in for the conclusion
    parts = [f"• <b>{label}</b> ({j['confidence']} confidence): {said}"]
    if happened and not written:
        parts.append(f"New fact: {happened}" if happened.endswith(("…", ".")) else f"New fact: {happened}.")
    if j["status"] != "new":
        parts.append(f"What changed: {_clip(reason, 220).rstrip('.')}." if reason else
                     "What changed: the record states no reason; the conclusion may read as before.")
    parts.append(f"Why it matters (forecast): {_trim(_first(j['implication']), 230)}" if j["implication"]
                 else "Why it matters: cannot be assessed from the record.")
    return " ".join(parts)


def _known_unchanged(standing: list[dict], invs: list[dict]) -> list[str]:
    """What the reader already holds, named in one line and not restated."""
    if not standing and not invs:
        return []
    names = list(dict.fromkeys([re.sub(r"\s*\([^)]*\)", "", j.get("theme") or area_name(j["area"])[0].lower()) for j in standing]
                               + [i["name"] for i in invs]))
    counts = " and ".join(x for x in (f"{len(standing)} standing assessment(s)" if standing else "",
                                      f"{len(invs)} investigation(s)" if invs else "") if x)
    return [f"• No change, not restated: {counts} ({'; '.join(names[:6])}{'; and others' if len(names) > 6 else ''})."]


_WATCH_GENERIC = frozenset(["australia", "australian", "statement", "reported", "report", "bank", "banks", "regulator", "scheme", "would", "that", "this", "from", "with", "about"])


def _without_suppressed(watch: list[str], findings: dict[str, list[dict]], changed: dict, keep: set[str] | None = None) -> list[str]:
    """No watch line about an unverified finding that this brief does not repeat because it has not changed. ``keep``: active register
    watch items (active_watch_items), which are monitoring for confirmation and remain publishable on their own."""
    words = lambda text: {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _WATCH_GENERIC}
    held = [words(f["claim"]) for key, fs in findings.items() for f in fs[:6]
            if f["status"] == "reported_unverified" and changed.get((key, f["claim"])) is None]
    return [x for x in watch if x in (keep or set()) or "warning" in x.lower() or not any(len(words(x) & claim) >= 3 for claim in held)]


SIGNIFICANCE_TITLE = "PRIORITY DEVELOPMENTS ACROSS DOMAINS, BY SIGNIFICANCE"
SIGNIFICANCE_EXTRA_LIMIT = 6         # reader lines of connections, and of horizons; the rest stays in the full text


def _reader_criteria(parts: list[str], most: int = 2) -> list[str]:
    """The criteria the reader sees: the first ``most``, except that a named Australian dependency is always kept (it is why an item
    abroad is relevant here) and shown by name only, e.g. "touches an Australian dependency (fuel imports)"."""
    dep = next((p for p in parts if p.startswith(se.DEPENDENCY)), "")
    rest = [p for p in parts if p != dep]
    if not dep:
        return rest[:most]
    name = dep.removeprefix(se.DEPENDENCY).strip(" ()").split(":", 1)[0].replace("-", " ")
    return [*rest[: most - 1], f"{se.DEPENDENCY} ({name})"]


def _significance_entries(sections, previous: str = "") -> list[tuple[bool, list[str]]]:
    """[(stated consequence, reader lines)] from the significance-led section (EDITION_SIGNIFICANCE_V1), in its order. A reason already
    given, in this edition or the previous one, is referred to rather than restated."""
    entries: list[tuple[bool, list[str]]] = []
    given = html.unescape(previous or "")
    seen: set[str] = set()
    for line in bc._find(sections, se.SIGNIFICANCE_HEADING):
        plain = html.escape(bc._clean(_plain(line)), quote=False) if line.strip() else ""
        if line.startswith(("- Not shown", "- No development", "- Routine", "- Not listed", "- Coverage")):
            entries.append((False, [f"• {plain}"]))
        elif line.startswith("- ["):
            label, _, rest = plain.partition("] ")
            entries.append((False, [f"• <b>{label.removeprefix('[')}:</b> {_trim(rest, 220)}"]))
        elif line.startswith("    ") and entries:
            body = plain.strip()
            if body.startswith("Significance:"):
                consequence = "stated consequence" in body or "a regulator's decision" in body
                entries[-1] = (consequence, entries[-1][1])
                criteria = body.removeprefix("Significance: ").rstrip(".").split("; ")
                body = "Selected for: " + "; ".join(_reader_criteria(criteria)) + "."
                if dep := next((c for c in _reader_criteria(criteria) if c.startswith(se.DEPENDENCY)), ""):
                    entries[-1][1].append(f"  {body}")      # process line: the reader editorial pass removes it
                    body = f"Australian relevance [rule-based inference, not reported]: {dep.removeprefix(se.DEPENDENCY).strip(' ()')}."
            elif body.startswith("Why it matters"):
                reason = body.removeprefix("Why it matters: ")
                if reason in seen or html.unescape(reason)[:90] in given:
                    if reason.startswith("[rule-based]"):
                        continue
                    body = f"Why it matters: bears on {reason.split('] ', 1)[0]}] (stated earlier)."
                else:
                    seen.add(reason)
                    body = _trim(body, 240)
            elif not body.startswith(("Connects to", "Earlier:")):
                continue
            entries[-1][1].append(f"  {body}")
    return entries


def _significance_opening(sections) -> list[str]:
    """One sentence for the executive assessment on what the edition adds beyond the standing assessments, in the edition's own terms:
    how many developments are listed and in which domains, that they are not assessed, and what was counted rather than ranked."""
    lines = bc._find(sections, se.SIGNIFICANCE_HEADING)
    labels = list(dict.fromkeys(m.group(1) for x in lines if (m := re.match(r"- \[([^\]]+)\]", x))))
    if not labels:
        return []
    domains = [x.split(" · ", 1)[-1] for x in labels]
    shown = ", ".join(domains[:4]) + (f" and {len(domains) - 4} other domain(s)" if len(domains) > 4 else "")
    count = sum(1 for x in lines if x.startswith("- ["))
    text = (f"Beyond the standing assessments, this edition lists {count} development(s) ({shown}), selected on stated criteria and "
            "not yet assessed against the standing record.")
    cited = next((x for x in lines if x.startswith("- Not listed again") and "cited as evidence" in x), "")
    if found := re.search(r"(\d+) already cited as evidence", cited):
        text += f" {found.group(1)} further development(s) are already evidence in the standing assessments above."
    return [text]


def _significance_block(sections, priority: list[str], previous: str = "") -> list[str]:
    """One ordered list: the standing-assessment developments first (substantive intelligence is never displaced by an unassessed
    item), then developments with a stated consequence, then the rest.
    The order inside each group is the significance order from the edition; every item the edition shows is given."""
    entries = _significance_entries(sections, previous)
    if not entries:
        return priority
    tail = [e for e in entries if e[1][0].startswith(("• Not shown", "• No development", "• Routine", "• Not listed"))]
    entries = [e for e in entries if e not in tail]
    first = [x for c, e in entries if c for x in e]
    rest = [x for c, e in entries if not c for x in e]
    return priority + first + rest + [x for _, e in tail for x in e]


def _significance_extra(sections, heading: str, previous: str) -> list[str]:
    """Reader lines of a significance-led full-text section: what the previous edition did not already give, capped; the rest is counted."""
    given = html.unescape(previous or "")
    out, repeated, held = [], 0, 0
    for line in bc._find(sections, heading):
        plain = html.escape(bc._clean(_plain(line)), quote=False).strip()
        if not plain or line.startswith("- Candidate link"):
            continue
        if line.startswith(("- ", " ")) and bc._clean(_plain(line)).strip()[:90] in given:
            repeated += 1
            continue
        row = f"• {plain.removeprefix('- ')}" if line.startswith("- ") else f"  {_trim(plain, 240)}" if line.startswith(" ") else f"<i>{plain}</i>"
        if sum(1 for x in out if not x.startswith("<i>")) >= SIGNIFICANCE_EXTRA_LIMIT and not row.startswith("<i>"):
            held += 1
            continue
        out.append(row)
    out = [x for n, x in enumerate(out) if not (x.startswith("<i>") and (n + 1 == len(out) or out[n + 1].startswith("<i>")))]
    if repeated or held:
        out.append(f"• Not restated: {repeated} line(s) unchanged since the last edition, {held} further line(s); all in the full text.")
    return out


LEARNED_TITLE = "WHAT WE LEARNED SINCE THIS MORNING"


def compose(full: str, previous: str) -> str:
    """The delivered form. With BRIEF_READER_EDITORIAL_V1 the reader carries intelligence only: process wording is removed and
    uncertainty is stated once (``reader_editorial``); the full text below the marker is unchanged."""
    text = _compose(full, previous)
    from intelligence import reader_editorial as re_
    return re_.edit(text) if re_.enabled() else text


def _compose(full: str, previous: str) -> str:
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
    warnings, late = _within_cutoff(_warnings(sections), today, when)             # a count of withheld warnings is audit detail, not reader content
    headline_items = [j for j in items if not j["technical"]]
    hypothesis = _synthesis(judgement_lines)
    findings = research_findings_by_investigation()
    sector_rows = _sector_status(_notice(full), _plain_gaps(judgement_lines))
    parsed = [m.groups() for m in (_WARN.match(_plain(w)) for w in warnings) if m]
    major = [r for r in parsed if r[0].strip().lower() in _SIGNIFICANT]
    incidents = [x for x in (new + easing + stuck) if "Regulatory action" not in _dev_clean(x) and "DECISION" not in x and not _publication(x)]
    marks, compared, low = {}, [], []
    if ea.fixes_enabled():
        marks, compared = warning_changes(sections, warnings, late, previous, today)
        no_effect = _no_effect_keys(sections)
        low = [x for x in new if _australian(x) and _without_effect(x, no_effect)]
        incidents = [x for x in incidents if x not in low]
    ranked_new = [x for x in new if x not in low]
    changes = register_changes()
    meanings = changes.pop("__meanings__", {})
    brief_texts = changes.pop("__texts__", {})
    watch_items = changes.pop("__watch__", [])
    for j in items:
        known = changes.get(j["id"]) or {}
        j["kind"], j["theme"] = known.get("kind", ""), known.get("theme", "")
        for field in ("implication", "limit", "relevance"):
            j[field] = j[field] or _first(known.get(field, "")) if field != "limit" else (j[field] or _first(known.get("limit", "")))
    syn = next((j for j in headline_items if j["kind"] == "synthesis"), None)
    others = [j for j in headline_items if j is not syn]
    shown = sorted(sorted(others, key=lambda j: (j["status"] == "standing", -j["score"]))[:4], key=lambda j: -j["score"])
    for n, j in enumerate(shown, 1):
        j["ref"] = n
    for j in headline_items:
        j.setdefault("ref", None)
    if syn:
        syn["ref"] = None
    fixes = ea.fixes_enabled()
    higher = ([_HIGHER_WARNINGS] if any(m in ("new", "newly listed") or m.startswith("upgraded") for m in marks.values()) else [])
    assessed = [f"• {html.escape(bc._clean(_plain(x)), quote=False)}" for x in bc._find(sections, ea.CHANGE_ASSESSMENT_HEADING) if x.startswith("- ")]
    if ea.fixes_enabled():
        assessed = [_short_basis(x).replace(" Effect: cannot be assessed from the reporting held.", " Effect: not assessed.")
                    .replace(" Effect: cannot be assessed from the headline.", " Effect: not assessed.") for x in assessed]
    cluster_ref = re.compile(r" ?\[inc-[0-9a-f]{10}\]")                    # kept out of the f-string: CI runs Python 3.11
    selected = [f"• {cluster_ref.sub('', x.removeprefix('- '))}" for x in bc._find(sections, ea.SELECTED_HEADING) if x.startswith("- ")]
    changed_findings = finding_changes(today, evening) if fixes else None
    title = f"<b>{heading}</b>"
    span = "Covering 07:00 to 18:00 AEDT" if evening else "Covering 18:00 yesterday to 07:00 AEDT"
    out = [title, f"<i>{span}</i>"]
    significant = bool(se.enabled() and (not evening or ea.revisit_enabled()) and _significance_entries(sections))
    texts = [j["assessment"] for j in ([syn] if syn else []) + shown] + [i["assessment"] for i in invs]

    notes_unchanged: list[str] = []
    changed_invs = invs
    if fixes:
        standing = [j for j in [*([syn] if syn else []), *others] if j["status"] == "standing" and not j["technical"]]
        changed_invs = [i for i in invs if i["changed"] or i["new"]]
        notes_unchanged = _known_unchanged(standing, [i for i in invs if i not in changed_invs])

    def quiet_edition(since: str, developments: list[str], open_incidents: list[str]) -> str | None:
        """A short edition when nothing is new or changed and a judgement record exists to say so; else None."""
        if developments or any(_australian(x) and not _regulatory(x) for x in new + easing) or selected or changed_invs or not items \
                or significant \
                or not previous or any(j["status"] != "standing" for j in items):
            return None
        section = ("HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF" if evening else "PRIORITY INTELLIGENCE DEVELOPMENTS")
        body = [(f"• No new or changed assessment or investigation, and no new Australian disruption, since {since}: a quiet edition. "
                 "Collected sources only; this is not an all-clear.")]
        # regulator actions and legislation are named, never folded into a count: quiet is about disruption and assessments only
        official = _official_entries(sections, new + easing + stuck)
        body += [f"• Regulatory or legislative, effect not assessed: {x}" for x in official[:QUIET_OFFICIAL_LIMIT]]
        if len(official) > QUIET_OFFICIAL_LIMIT:
            body.append(f"• {len(official) - QUIET_OFFICIAL_LIMIT} further regulatory or legislative entr(ies) not shown.")
        if other := [x for x in new + easing if not _regulatory(x)]:
            body.append(f"• Not listed: {len(other)} monitored item(s) with no stated Australian link.")
        if continuing := [x for x in stuck if not _regulatory(x)]:
            body.append(f"• {len(continuing)} previously reported incident(s) continue.")
        if major:
            body += higher or ["• Official warnings are listed below."]
        quiet = [*out, "", f"<b>{section}</b>", *body, *notes_unchanged]
        unknown = [html.escape(f"• {w}", quote=False) for w in warnings if w.startswith("Official warnings: no warning status")]
        if parsed or low or any(_australian(x) for x in open_incidents):
            quiet += ["", "<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>", *_hazard_section(warnings, open_incidents, marks, compared, low)]
        elif unknown or compared:                          # missing warning status is never dropped for brevity
            quiet += ["", "<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>", *unknown, *compared]
        watch = _forward_watch([], [], sections, today, EVENING_HORIZON_DAYS, limit=2, major=major, meanings=meanings, watch_items=watch_items)
        if watch:
            quiet += ["", "<b>OVERNIGHT AND TOMORROW</b>" if evening else "<b>TODAY'S FORWARD WATCH</b>", *watch]
        quiet += ["", "<b>INTELLIGENCE LIMITATIONS</b>", *_limitations(sector_rows, texts)]
        return honest_wording(re.sub(r"\n{3,}", "\n\n", "\n".join(quiet)).strip())

    if evening:
        today_iso = today.isoformat() if today else ""
        recent = any(f.get("as_of", "") == today_iso for fs in findings.values() for f in fs)
        position = _evening_position(items, invs, new, easing, stuck, sector_rows, findings, today, bool(bc._blocks(previous.split(chr(10)), bc._JUDGEMENT)[0]), (_counts(full), _counts(previous)))
        listed_above = False
        if fixes and assessed:
            # direction and change come from the assessed record; coverage is stated once, under limitations
            direction = assessed[0].removeprefix("• Direction: ").rstrip(".")
            analysis = [x for x in position[1:] if not x.startswith("• Insufficient coverage") and "previously reported incident(s) continue" not in x]
            position = [f"• Operational resilience outlook since 07:00: {direction}. This applies to the areas collected only.", *assessed[1:], *analysis]
            listed = " ".join(assessed)
            new, ranked_new, low = [], [], []                      # listed once, in the block above
            kept = [x for x in incidents if "regulatory" not in x.lower()
                    and re.sub(r"^• (?:[A-Z][A-Z ,]+: )?", "", x).split(" (")[0][:60] not in listed]
            listed_above = any(_australian(x) and "regulatory" not in x.lower() for x in incidents if x not in kept)
            incidents = kept
        if fixes:
            position = [x for x in position if not x.startswith("• Insufficient coverage")]      # stated once, under limitations
            position[1:1] = higher
            moved = [x for x in assessed[1:] if not x.startswith("• No material change")]
            fresh = [{**j, "kind": ""} for j in [*([syn] if syn else []), *shown] if j["status"] != "standing"]     # a new synthesis too
            priority = _priority_developments(fresh, ranked_new, easing, stuck, findings, changed_invs, today, changes, brief_texts, changed_findings)
            if assessed and not moved and "cannot be assessed: there is no" not in assessed[0] \
                    and "nothing was collected" not in assessed[0] and (text := quiet_edition("07:00", priority, incidents)):
                return text
        out += ["", "<b>HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF</b>", *position, *notes_unchanged]
        if significant:                                  # evening revisit: what was learned since 07:00, across every domain
            out += ["", f"<b>{LEARNED_TITLE}</b>", *_significance_block(sections, [], previous)]
        for j in headline_items:
            j["ref"] = None                                     # the evening does not list the assessments, so it does not number them
        if not fixes:
            priority = _priority_developments([j for j in shown if j["status"] != "standing"], new, easing, stuck, findings, invs, today,
                                              changes, brief_texts, changed_findings)
        if priority:
            out += ["", "<b>PRIORITY INTELLIGENCE DEVELOPMENTS</b>", *priority]
        hazards = _hazard_section(warnings, incidents, marks, compared, low)
        if listed_above:                         # never "none" about a disruption the reader has just been given
            hazards = [x for x in hazards if not x.startswith("• No Australian service disruption")] + ["• Changes since 07:00 are listed above."]
        out += ["", "<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>", *hazards]
        if selected:
            out += ["", f"<b>{SELECTED_TITLE}</b>", *selected]
        watch = _forward_watch(items, invs, sections, today, EVENING_HORIZON_DAYS, limit=3, major=major, meanings=meanings, watch_items=watch_items)
        if changed_findings is not None:
            watch = _without_suppressed(watch, findings, changed_findings, keep={f"• {i['text']}: {i['meaning']}" for i in watch_items} if _reader_on() else None)
        out += ["", "<b>OVERNIGHT AND TOMORROW</b>", *watch]
        del recent
    else:
        recent = any(f.get("as_of", "") >= (today - timedelta(days=2)).isoformat() for fs in findings.values() for f in fs) if today else False
        executive = _executive(shown, syn, major, [x for x in incidents + low if _australian(x)], sector_rows, recent, brief_texts.get("parts"))
        if fixes and items:
            priority = _priority_developments(shown, ranked_new, easing, stuck, findings, changed_invs, today, changes, brief_texts, changed_findings)
            if text := quiet_edition("the last brief", priority, incidents):
                return text
            if not syn or syn["status"] == "standing":      # a standing synthesis is not restated: say what is new, then conditions
                executive = [_morning_status(shown, changed_invs, major, [x for x in incidents + low if _australian(x)])]
                hypothesis = ""
        priority = _priority_developments(shown, ranked_new, easing, stuck, findings, invs, today, changes, brief_texts, changed_findings)
        if fixes and executive and syn and syn["status"] != "standing":
            executive = [_without_restated(executive[0], priority), *executive[1:]]
        if significant:
            executive = [*executive, *_significance_opening(sections)]
        out += ["", "<b>EXECUTIVE INTELLIGENCE ASSESSMENT</b>", *executive]
        if hypothesis:
            out.append(f"Analytical hypothesis (unverified, not a judgement): {hypothesis}")
        if significant:
            out += ["", f"<b>{SIGNIFICANCE_TITLE}</b>", *_significance_block(sections, priority, previous)]
        else:
            out += ["", "<b>PRIORITY INTELLIGENCE DEVELOPMENTS</b>", *(priority or ["• No new development bearing on the standing assessments in the areas collected."])]
        out += ["", "<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>", *_hazard_section(warnings, incidents, marks, compared, low)]
        if selected:
            out += ["", f"<b>{SELECTED_TITLE}</b>", *selected]
        if fixes:       # only what changed is set out; what is already known is named once
            outlook = _investigation_outlook(changed_invs) + notes_unchanged       # what changed is under priority developments, once
        else:
            outlook = [*_outlook_lines([j for j in shown if j["status"] == "standing"]), *_investigation_outlook(invs)]
        if significant:
            outlook += _significance_extra(sections, se.CONNECTIONS_HEADING, previous)
        out += ["", "<b>STRATEGIC RISK OUTLOOK</b>", *outlook]
        watch = _forward_watch(items, invs, sections, today, MORNING_HORIZON_DAYS, limit=5, major=major, meanings=meanings, watch_items=watch_items)
        if changed_findings is not None:
            watch = _without_suppressed(watch, findings, changed_findings, keep={f"• {i['text']}: {i['meaning']}" for i in watch_items} if _reader_on() else None)
        if significant:
            watch += _significance_extra(sections, se.HORIZONS_HEADING, previous)
        out += ["", "<b>TODAY'S FORWARD WATCH</b>", *watch]
    out += ["", "<b>INTELLIGENCE LIMITATIONS</b>", *_limitations(sector_rows, texts, bool(items) or not fixes)]
    if significant:
        out.append(f"• {se.EPISTEMIC_KEY}")
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(_without_empty_subheadings(out) if _reader_on() else out)).strip()
    return honest_wording(text) if fixes else text
