"""What may enter the local intelligence copy from free text: nothing of the excluded publisher and nothing personal.

Brief text fails closed: only sections under a heading known to hold public-source intelligence are kept. An unknown heading, the
capacity sections and the personal digests are withheld, with a line saying so. Values elsewhere lose the lines or list items that
name the excluded publisher, link to it, or quote one of its headlines. Identifiers are kept, so citations still resolve.
"""
import json
import re

WITHHELD_PUBLISHER = "[withheld: restricted publisher]"
WITHHELD_PERSONAL = "[withheld: personal or unclassified section]"
PUBLISHER = re.compile(r"theguardian\.com|\bguardian\s+australia\b|\bthe\s+guardian\b|\bguardian\b(?=\s*[\]\):|,;])|\[guardian", re.IGNORECASE)
PERSONAL_LINE = re.compile(r"capacitybot|no check-in yet|\bcapacity\s*<b>|\b(pain|recovery pulse|executive function|regulation)\s*:", re.IGNORECASE)
PUBLIC_BRIEF_TYPES = ("morning", "midday", "eod", "weekly")
PUBLIC_HEADINGS = frozenset("""executive intelligence assessment|executive assessment|priority intelligence developments|
operational disruptions and hazards|strategic risk outlook|today's forward watch|intelligence limitations|key judgements|
what changed since the morning brief|how the position has changed since the morning brief|overnight and tomorrow|
dated events inside the horizon|expected developments|changed since yesterday|reported, unverified|new event|new signals|
weekly intelligence report|collection health|what matters today|full detail""".replace("\n", "").split("|"))
# headings of older brief formats whose sections hold public-source intelligence (matched as a prefix: some carry a count or date)
PUBLIC_PREFIXES = ("intelligence posture", "intelligence (24h)", "executive bottom line", "international leading indicators",
                   "operational resilience", "emerging themes", "forward watch", "material changes since the morning brief",
                   "national and systemic resilience", "professional and sector developments", "incident continuity and systemic exposure",
                   "tech osint", "full detail", "weekly intelligence report", "overnight watch", "outstanding uncertainty", "key intelligence judgements",
                   "professional and sector intelligence", "material changes and emerging patterns", "intelligence gaps", "supporting detail",
                   "end-of-day assessment", "developments and changes", "standing investigations", "coverage and confidence",
                   "collection incomplete", "analyst judgements", "critical collection degradation", "outage alerts")
PUBLIC_EXACT_EXTRA = ("intelligence", "investigations", "watch")
HEADING = re.compile(r"^\s*(?:[^\w<]{0,4}\s*)?<b>(.*?)</b>\s*$")
TITLE = re.compile(r"(MORNING BRIEF|MIDDAY|END[ -]OF[ -]DAY|EVENING|EOD|WEEKLY INTELLIGENCE)", re.IGNORECASE)


class Markers:
    """The publisher's name and address, plus the headlines of its stored events (held in memory only)."""

    def __init__(self, headlines=()):
        self.headlines = tuple(sorted({h.strip().casefold() for h in headlines if h and len(h.strip()) >= 25}))

    def hit(self, text: str) -> bool:
        if PUBLISHER.search(text):
            return True
        lowered = text.casefold()
        return any(h in lowered for h in self.headlines)


def _heading_key(line: str) -> str | None:
    match = HEADING.match(line)
    if not match:
        return None
    words = re.sub(r"^[^A-Za-z]+", "", re.sub(r"<[^>]+>", "", match.group(1))).strip()
    return words.replace("’", "'").casefold()


def brief_text(text: str, brief_type: str, markers: Markers) -> tuple[str, dict]:
    stats = {"lines": 0, "publisher": 0, "personal": 0, "withheld_headings": []}
    lines = text.split("\n")
    stats["lines"] = len(lines)
    if brief_type not in PUBLIC_BRIEF_TYPES:
        stats["personal"] = len(lines)
        return WITHHELD_PERSONAL, stats
    out: list[str] = []
    allowed = True          # before the first section heading: the title and period lines
    seen_heading = False

    def withhold(label: str):
        if not out or out[-1] != label:
            out.append(label)

    for line in lines:
        key = _heading_key(line)
        if key is not None and TITLE.search(key) and key.startswith(("morning brief", "midday", "end of day", "end-of-day summary", "evening")):
            allowed = True          # a title line, wherever a notice placed it
        elif key is not None and not (not seen_heading and TITLE.search(key)):
            seen_heading = True
            allowed = key in PUBLIC_HEADINGS or key in PUBLIC_EXACT_EXTRA or key.startswith(PUBLIC_PREFIXES)
            if not allowed:
                stats["withheld_headings"].append(key[:48])
        if not allowed or PERSONAL_LINE.search(line):
            if line.strip():
                stats["personal"] += 1
                withhold(WITHHELD_PERSONAL)
        elif markers.hit(line):
            stats["publisher"] += 1
            withhold(WITHHELD_PUBLISHER)
        else:
            out.append(line)
    return "\n".join(out), stats


def value(item, markers: Markers):
    """A stored text, list or object with the publisher's material removed. Returns (new value, number of removals)."""
    if isinstance(item, str):
        if not markers.hit(item):
            return item, 0
        kept = [WITHHELD_PUBLISHER if markers.hit(line) else line for line in item.split("\n")]
        return "\n".join(kept), sum(line == WITHHELD_PUBLISHER for line in kept)
    if isinstance(item, list):
        out, removed = [], 0
        for entry in item:
            if isinstance(entry, dict) and markers.hit(json.dumps(entry, default=str)):
                stub = {k: v for k, v in entry.items() if k in ("event_id", "id", "event_ids")}
                out.append({**stub, "withheld": "restricted publisher"})
                removed += 1
            else:
                new, count = value(entry, markers)
                out.append(new)
                removed += count
        return out, removed
    if isinstance(item, dict):
        out, removed = {}, 0
        for key, entry in item.items():
            new, count = value(entry, markers)
            out[key] = new
            removed += count
        return out, removed
    return item, 0


# Where the publisher's material can be carried by something else the platform compiled. None means every text column. Everything not
# listed is left exactly as it is: the source registry names the publisher so that the restriction can be applied at all, and another
# publisher's own headline that mentions the name is that publisher's text.
SCOPE = {"intelligence_briefs": None, "intelligence_products": None, "intelligence_products_revisions": None, "intelligence_incident_snapshots": None,
         "incident_alert_state": None, "ori_source_documents": None, "watchlist_items": None, "brief_lessons_learned": None,
         "intelligence_events": ("verified_against", "enriched_summary", "analysis_summary", "relevance_reason", "score_breakdown", "llm_score_breakdown"),
         "signal_escalation_history": ("reason",), "intelligence_event_validation": ("validation_detail",)}


def applies(table: str, name: str) -> bool:
    return table in SCOPE and (SCOPE[table] is None or name in SCOPE[table])


def column(raw, is_json: bool, markers: Markers):
    """One database value as the driver returns it: JSON columns arrive as text and leave as text."""
    if raw is None:
        return None, 0
    if is_json:
        if not markers.hit(raw):
            return raw, 0
        new, removed = value(json.loads(raw), markers)
        return json.dumps(new), removed
    if isinstance(raw, list):
        return value(raw, markers)
    return value(raw, markers) if isinstance(raw, str) else (raw, 0)
