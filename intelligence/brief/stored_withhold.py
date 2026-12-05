"""The stored copy of a brief's text: personal-typed lines removed, restricted-publisher lines withheld, identifiers kept.

Applied by captains_brief._persist_brief to the text written to captains_daily_briefs, before persistence, under any heading. Delivery
is unchanged, and so is the layered shadow: the audio path reads the shadow built from unrestricted incidents, not this text.

The rules are the deterministic ones of deploy/intel-storage/operational/redact.py (PERSONAL_LINE, the publisher judgement in
``judge`` / ``hit``). That file is a standalone deploy script and is not importable from here, so the patterns are copied and
tests/test_brief_stored_withhold.py asserts they stay identical to it. Text similarity is not used: shared wording can come from
official statements and facts, and does not establish where an item came from.
"""
from __future__ import annotations

import re

PUBLISHER_PLACEHOLDER = "[withheld: restricted publisher]"

# personal-typed lines: the same patterns as redact.PERSONAL_LINE (the shadow's restricted_domain covers the typed events)
PERSONAL_LINE = re.compile(r"capacitybot|no check-in yet|\bcapacity\s*<b>|\b(pain|recovery pulse|executive function|regulation)\s*:", re.IGNORECASE)

# publisher provenance: the same patterns as redact.py
PUBLISHER_ADDRESS = re.compile(r"theguardian\.(com|co\.uk)|guardian\.co\.uk", re.IGNORECASE)
PUBLISHER = re.compile(r"theguardian\.com|\bguardian\s+australia\b|\bthe\s+guardian\b|\bguardian\b(?=\s*[\]\):|,;])|\[guardian", re.IGNORECASE)
SYNDICATED = re.compile(
    r"originally (appeared|published)[^.]{0,40}guardian|(re)?published (from|courtesy of|with (the )?permission of)[^.]{0,40}guardian|"
    r"©\s*(\d{4}\s*)?guardian|guardian news (&|&amp;|and) media|\b(source|via|courtesy)\s*:\s*(the )?guardian|"
    r"[-–—|]\s*(the )?guardian( australia)?\s*(\(.{0,40}\))?\s*$|\[(the )?guardian( australia)?\]|\(guardian( australia)?\)",
    re.IGNORECASE | re.MULTILINE)
REFERENCE = re.compile(
    r"\b(told|speaking to|said to|interview(ed)? (with|by)|according to|sued|suing|against)\s+(the )?guardian\b|"
    r"\bguardian('s)?\s+(australia\s+)?(reported|reports|revealed|reveals|said|says|wrote|writes|understands|investigation|report(ed)? )|"
    r"\breported (by|in) (the )?guardian\b", re.IGNORECASE)

# identifiers, timestamps and evidence references: kept on a withheld line, next to the placeholder
IDENTIFIERS = re.compile(
    r"\[ref:[^\]]*\]|\(id:[^)]*\)|\b[A-Z]{2,6}-\d+\b|"
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?|\b\d{1,2}:\d{2}(?::\d{2})?\b")


def publisher_hit(line: str) -> bool:
    """True when the line is the restricted publisher's: a syndication or credit line, its address, or a plain mention of it.
    Lines in which another party refers to the publisher ("told the Guardian", "the Guardian reported") are kept."""
    if SYNDICATED.search(line) or PUBLISHER_ADDRESS.search(line):
        return True
    return bool(PUBLISHER.search(line)) and not REFERENCE.search(line)


def personal_hit(line: str) -> bool:
    return bool(PERSONAL_LINE.search(line))


LEAD = re.compile(r"^\s*(?:•\s*)?")


def _withheld(line: str) -> str:
    """The placeholder in the line's place, keeping its indent or bullet and any identifiers, timestamps and references it carried."""
    lead = LEAD.match(line).group(0)
    kept = [token for token in IDENTIFIERS.findall(line) if not publisher_hit(token)]
    return lead + " ".join([PUBLISHER_PLACEHOLDER, *kept])


def _mentions(line: str, tokens) -> bool:
    low = line.lower()
    return any(token in low for token in tokens)


def stored_text(text: str, withheld_tokens=frozenset()) -> str:
    """The text as stored. A personal-typed line is removed, together with the indented commentary that follows it (its derivative);
    a line naming a personal-typed item (``withheld_tokens``: its incident id, report ids or headline, from the classifier) is removed
    the same way; a restricted-publisher line becomes the placeholder with its identifiers, timestamps and evidence references kept.
    Every other line, and its position, is unchanged."""
    tokens = [t for t in withheld_tokens if t]
    out: list[str] = []
    dropping = False
    for line in text.split("\n"):
        if personal_hit(line) or _mentions(line, tokens):
            dropping = True
            continue
        if dropping and line[:1] in (" ", "\t") and line.strip():
            continue
        dropping = False
        out.append(_withheld(line) if publisher_hit(line) else line)
    return "\n".join(out)
