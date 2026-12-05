"""What may enter the local intelligence copy from free text: nothing of the excluded publisher and nothing personal.

Brief text fails closed: only sections under a heading known to hold public-source intelligence are kept. An unknown heading, the
capacity sections and the personal digests are withheld, with a line saying so. In the OTHER SIGNALS section only the items that name the
excluded publisher (or link to it) are withheld, one item at a time; the other items stay. Values elsewhere lose the lines or list items
that name the excluded publisher or link to it, unless it is a plain reference. Identifiers are kept, so citations still resolve.
"""
import json
import re

WITHHELD_PUBLISHER = "[withheld: restricted publisher]"
WITHHELD_PERSONAL = "[withheld: personal or unclassified section]"
# A recorded hold: not treated as the restricted publisher's content, kept out until the originating publisher's permission is established.
HELD = "held-permission"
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
# The OTHER SIGNALS section is a list of items (a title line, then optional indented commentary). Its publisher lines are withheld item by
# item, so the permitted items survive. Any other heading that is not public still withholds its whole section.
ITEM_SECTION_PREFIXES = ("other signals (24h",)
# A heading may carry a count after the bold title: "<b>OTHER SIGNALS (24h)</b> <i>(2 HIGH)</i>". Without the count the heading would be
# unrecognised and would inherit the previous section's status, which is a fail-open path.
HEADING = re.compile(r"^\s*(?:[^\w<]{0,4}\s*)?<b>(.*?)</b>(?:\s*<i>[^<]*</i>)?\s*$")
# Identifiers, timestamps and evidence references: kept on a withheld item so that citations still resolve.
IDENTIFIERS = re.compile(
    r"\[ref:[^\]]*\]|\(id:[^)]*\)|\b[A-Z]{2,6}-\d+\b|"
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?|\b\d{1,2}:\d{2}(?::\d{2})?\b")
TITLE = re.compile(r"(MORNING BRIEF|MIDDAY|END[ -]OF[ -]DAY|EVENING|EOD|WEEKLY INTELLIGENCE)", re.IGNORECASE)


# --- provenance: the restriction follows where content came from and what may be done with it, not the publisher's name ---------
PUBLISHER_ADDRESS = re.compile(r"theguardian\.(com|co\.uk)|guardian\.co\.uk", re.IGNORECASE)
# credit and syndication forms: the text says it IS the publisher's
SYNDICATED = re.compile(
    r"originally (appeared|published)[^.]{0,40}guardian|(re)?published (from|courtesy of|with (the )?permission of)[^.]{0,40}guardian|"
    r"©\s*(\d{4}\s*)?guardian|guardian news (&|&amp;|and) media|\b(source|via|courtesy)\s*:\s*(the )?guardian|"
    r"[-–—|]\s*(the )?guardian( australia)?\s*(\(.{0,40}\))?\s*$|\[(the )?guardian( australia)?\]|\(guardian( australia)?\)",
    re.IGNORECASE | re.MULTILINE)
# phrasings that show another party's text referring to the publisher (needed only where there is no identified publisher of the line)
REFERENCE = re.compile(
    r"\b(told|speaking to|said to|interview(ed)? (with|by)|according to|sued|suing|against)\s+(the )?guardian\b|"
    r"\bguardian('s)?\s+(australia\s+)?(reported|reports|revealed|reveals|said|says|wrote|writes|understands|investigation|report(ed)? )|"
    r"\breported (by|in) (the )?guardian\b", re.IGNORECASE)
AGGREGATORS = re.compile(r"//([a-z0-9.-]*\.)?(news\.google\.|google\.com/(url|alerts)|reddit\.com|msn\.com|news\.yahoo\.|flipboard\.com|feedburner\.com|smartnews\.)",
                         re.IGNORECASE)
# The publisher as a registered source or an attributed outlet: its own names only ("Guardian Angel Security" is someone else).
PUBLISHER_NAME = re.compile(r"^\s*(the\s+)?guardian(\s+(australia|us|uk))?\s*$", re.IGNORECASE)


# Deterministic: source identity, address, attribution and syndication indicators. Text similarity is not used: shared wording can
# come from official statements, quotations or facts, and does not establish where an item came from.
def judge(text: str, publisher_identified: bool = False) -> str | None:
    """None: nothing of the publisher. "reference": keep. "reproduced" or "uncertain": withhold.

    ``publisher_identified``: the text is one publisher's own item with an established address of its own."""
    if SYNDICATED.search(text):
        return "reproduced"
    if PUBLISHER_ADDRESS.search(text):
        return "uncertain"                    # carries the publisher's link: whose words these are is not established
    if not PUBLISHER.search(text):
        return None
    if publisher_identified or REFERENCE.search(text):
        return "reference"
    return "uncertain"


def hit(text: str) -> bool:
    return judge(text) in ("reproduced", "uncertain")


# text of one publisher's own item, per table: judged together, withheld together
ITEM_TEXT = {"intelligence_events": ("raw_title", "raw_summary", "enriched_summary", "analysis_summary"),
             "content_signals": ("raw_title", "raw_summary")}


def judge_item(table: str, row: dict, restricted_sources=frozenset()) -> str | None:
    """The verdict on one event or signal, from its source, address and publisher as well as its words."""
    address = row.get("canonical_url") or ""
    origin = " ".join(str(row.get(k) or "") for k in ("canonical_url", "publisher_domain", "publisher_family"))
    if (PUBLISHER_ADDRESS.search(origin) or str(row.get("source_id")) in restricted_sources
            or any(PUBLISHER_NAME.match(str(row.get(k) or "")) for k in ("source_name", "publisher_family"))):
        return "reproduced"
    text = "\n".join(str(row.get(c) or "") for c in ITEM_TEXT[table])
    identified = bool(address) and not AGGREGATORS.search(address)
    return judge(text, publisher_identified=identified)


def withhold_item(table: str, row: dict) -> dict:
    """The item with its words removed; identity, address and dates stay so that it is not collected again."""
    out = dict(row)
    for column in ITEM_TEXT[table]:
        if column in out:
            out[column] = WITHHELD_PUBLISHER if column == "raw_title" else None
    if "suppressed" in out:
        out["suppressed"] = True
        out["suppression_reason"] = "withheld: restricted publisher content or uncertain provenance"
    return out


def _heading_key(line: str) -> str | None:
    match = HEADING.match(line)
    if not match:
        return None
    words = re.sub(r"^[^A-Za-z]+", "", re.sub(r"<[^>]+>", "", match.group(1))).strip()
    return words.replace("’", "'").casefold()


def _item_groups(lines: list[str]) -> list[list[str]]:
    """Items of an item section: a line indented two spaces or less starts an item; deeper-indented lines are the commentary under the
    item above. Each blank line is its own group."""
    groups: list[list[str]] = []
    for line in lines:
        if not line.strip():
            groups.append([line])
            continue
        indent = len(line) - len(line.lstrip(" "))
        if groups and groups[-1][-1].strip() and indent > 2:
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups


def _identifiers(text: str) -> list[str]:
    """Identifiers, timestamps and evidence references in a withheld item, except any that is itself the publisher's."""
    return [token for token in IDENTIFIERS.findall(text) if not hit(token)]


def _item_lines(block: list[str], stats: dict) -> list[str]:
    """One item section's lines, judged item by item. A personal item is removed; a restricted item is replaced by a label that keeps its
    identifiers. Its commentary goes with it, since it is a derivative of the same item. Other items are kept exactly as they were."""
    out: list[str] = []
    for group in _item_groups(block):
        text = "\n".join(group)
        if not text.strip():
            out.extend(group)
            continue
        indent = group[0][: len(group[0]) - len(group[0].lstrip(" "))]
        if any(PERSONAL_LINE.search(line) for line in group):
            stats["personal"] += sum(1 for line in group if line.strip())
            out.append(indent + WITHHELD_PERSONAL)
        elif any(hit(line) for line in group) or hit(text):
            stats["publisher"] += 1
            out.append(" ".join([indent + WITHHELD_PUBLISHER, *_identifiers(text)]))
        else:
            out.extend(group)
    return out


def brief_text(text: str, brief_type: str) -> tuple[str, dict]:
    stats = {"lines": 0, "publisher": 0, "personal": 0, "withheld_headings": []}
    lines = text.split("\n")
    stats["lines"] = len(lines)
    if brief_type not in PUBLIC_BRIEF_TYPES:
        stats["personal"] = len(lines)
        return WITHHELD_PERSONAL, stats
    out: list[str] = []
    allowed = True          # before the first section heading: the title and period lines
    items_section = False   # inside a section whose publisher lines are withheld item by item
    seen_heading = False
    pending: list[str] = []  # the lines of the current item section, judged when the section ends

    def flush():
        if pending:
            out.extend(_item_lines(pending, stats))
            pending.clear()

    def withhold(label: str):
        if not out or out[-1] != label:
            out.append(label)

    for line in lines:
        key = _heading_key(line)
        if key is not None and TITLE.search(key) and key.startswith(("morning brief", "midday", "end of day", "end-of-day summary", "evening")):
            flush()
            items_section = False
            allowed = True          # a title line, wherever a notice placed it
        elif key is not None and not (not seen_heading and TITLE.search(key)):
            flush()
            seen_heading = True
            allowed = key in PUBLIC_HEADINGS or key in PUBLIC_EXACT_EXTRA or key.startswith(PUBLIC_PREFIXES + ITEM_SECTION_PREFIXES)
            items_section = allowed and key.startswith(ITEM_SECTION_PREFIXES)
            if not allowed:
                stats["withheld_headings"].append(key[:48])
        if items_section and key is None:
            pending.append(line)
            continue
        flush()
        if not allowed or PERSONAL_LINE.search(line):
            if line.strip():
                stats["personal"] += 1
                withhold(WITHHELD_PERSONAL)
        elif hit(line):
            stats["publisher"] += 1
            withhold(WITHHELD_PUBLISHER)
        else:
            out.append(line)
    flush()
    return "\n".join(out), stats


def value(item):
    """A stored text, list or object with the publisher's material removed. Returns (new value, number of removals)."""
    if isinstance(item, str):
        if not hit(item):
            return item, 0
        kept = [WITHHELD_PUBLISHER if hit(line) else line for line in item.split("\n")]
        return "\n".join(kept), sum(line == WITHHELD_PUBLISHER for line in kept)
    if isinstance(item, list):
        out, removed = [], 0
        for entry in item:
            if isinstance(entry, dict) and hit(json.dumps(entry, default=str)):
                stub = {k: v for k, v in entry.items() if k in ("event_id", "id", "event_ids")}
                out.append({**stub, "withheld": "restricted publisher"})
                removed += 1
            else:
                new, count = value(entry)
                out.append(new)
                removed += count
        return out, removed
    if isinstance(item, dict):
        out, removed = {}, 0
        for key, entry in item.items():
            new, count = value(entry)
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


def column(raw, is_json: bool):
    """One database value as the driver returns it: JSON columns arrive as text and leave as text."""
    if raw is None:
        return None, 0
    if is_json:
        if not hit(raw):
            return raw, 0
        new, removed = value(json.loads(raw))
        return json.dumps(new), removed
    if isinstance(raw, list):
        return value(raw)
    return value(raw) if isinstance(raw, str) else (raw, 0)
