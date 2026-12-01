"""Is the AI-written emergency overview supported by the alert rows? Used by emergency_alert_summary; any failure means
the digest carries the deterministic overview instead (the official warnings never depend on this).

Two checks over the whole text. The shared claim gate (invented names and figures, unsupported or causal statements),
fed each alert's facts as sentences plus neutral wording that carries no fact. And a pairing rule the gate cannot
make, because it matches words across all alerts: a sentence states at most one warning level, and every place or
state it names must have an alert at that level. A statement that there is no warning at some level is refused.
"""

from __future__ import annotations

import re

from intelligence import claim_gate

STATES = {"NSW": "New South Wales", "VIC": "Victoria", "QLD": "Queensland", "SA": "South Australia", "WA": "Western Australia",
          "TAS": "Tasmania", "ACT": "Australian Capital Territory", "NT": "Northern Territory"}
LEVELS = {"emergency_warning": "Emergency Warning", "watch_and_act": "Watch and Act", "advice": "Advice"}
_LEVEL_WORDS = {"emergency_warning": re.compile(r"\bemergency[- ]warnings?\b|\bemergency[- ]level\b", re.IGNORECASE),
                "watch_and_act": re.compile(r"\bwatch[- ]and[- ]act\b", re.IGNORECASE),
                "advice": re.compile(r"\badvice\b", re.IGNORECASE)}
_NEGATED = re.compile(r"\b(?:no|none|not|nothing|without|never|neither)\b", re.IGNORECASE)
# Wording with no fact in it: no level, place, hazard, number or consequence.
_NEUTRAL = ("Alerts, warnings and incidents are current, listed, active, issued, reported and in place. One remains; others relate to, "
            "are subject to, cover, apply to, affect, include and remain for areas, regions, districts, localities, parts, sites and communities near, around, "
            "across, within and surrounding places. Several, multiple, other, various, additional, also, including, further, "
            "elsewhere in these states, alongside, level, status, overview, today.")
_GENERIC = {"alert", "advice", "warning", "bushfire", "fire", "flood", "storm", "watch", "act", "emergency", "incident", "update",
            "the", "and", "for", "near", "area", "areas", "shire", "city", "town", "district", "river", "creek", "road", "street",
            "grass", "structure", "smoke", "minor", "moderate", "major", "cad", "other", "north", "south", "east", "west"}


def _places(alert: dict) -> set[str]:
    """The place names an alert can be referred to by: parts of its location and headline, minus generic words."""
    found: set[str] = set()
    for field in (alert.get("location"), alert.get("headline")):
        for part in re.split(r"[,;:()\[\]/|]| - | — | – | at | to | near ", str(field or "")):
            words = [w for w in re.findall(r"[A-Za-z][A-Za-z']+", part) if w.lower() not in _GENERIC]
            name = " ".join(words)
            if len(name) >= 4 and words[0][0].isupper():
                found.add(name.lower())
    return found


def evidence_for(alerts: list[dict]) -> list[dict]:
    out = [{"id": "A0", "title": f"{len(alerts)} active alerts in total", "summary": _NEUTRAL, "source": "Emergency Alert Hub"}]
    for i, a in enumerate(alerts[:200], 1):
        code = str(a.get("jurisdiction") or "")
        state = STATES.get(code, code)
        kind = str(a.get("alert_type") or "incident").replace("_", " ")
        where = f"{a.get('location') or a.get('headline') or ''} in {state} ({code})"
        level = LEVELS.get(str(a.get("severity")))
        facts = (f"A {level} {kind} warning is current for {where}. {level}-level {kind} warnings cover {where}."
                 if level else f"A {kind} incident is current and listed for {where}.")
        out.append({"id": f"A{i}", "title": str(a.get("headline") or ""), "summary": f"{facts} {str(a.get('description') or '')[:400]}",
                    "source": f"{state} {code} feed", "published_at": str(a.get("issued_at") or "")})
    return out


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _pairing_failures(text: str, alerts: list[dict]) -> list[str]:
    places: dict[str, set[str]] = {}
    states: dict[str, set[str]] = {}
    codes: dict[str, set[str]] = {}
    for a in alerts:
        level = str(a.get("severity") or "unknown")
        for name in _places(a):
            places.setdefault(name, set()).add(level)
        code = str(a.get("jurisdiction") or "")
        states.setdefault(STATES.get(code, code).lower(), set()).add(level)
        codes.setdefault(code, set()).add(level)
    failures = []
    for sentence in _sentences(text):
        named = [level for level, pattern in _LEVEL_WORDS.items() if pattern.search(sentence)]
        if not named:
            continue
        if len(named) > 1:
            failures.append("more_than_one_level_in_a_sentence")
            continue
        level, low = named[0], sentence.lower()
        if _NEGATED.search(sentence):
            failures.append("negative_level_statement")
        elif not any(level in levels for levels in states.values()):
            failures.append("level_not_held")
        for lookup in (places, states):
            if any(level not in levels and re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", low)
                   for name, levels in lookup.items()):
                failures.append("level_does_not_match_place")
        if any(level not in levels and code and re.search(rf"(?<![A-Za-z]){re.escape(code)}(?![A-Za-z])", sentence)
               for code, levels in codes.items()):  # case-sensitive: "ACT" is not the "Act" of Watch and Act
            failures.append("level_does_not_match_place")
    return failures


def failures(text: str, alerts: list[dict]) -> list[str]:
    """Why the text cannot be used; empty when the whole of it passed. A checker error is a failure."""
    try:
        evidence = evidence_for(alerts)
        found: list[str] = []
        piece = ""
        for sentence in [*_sentences(text), None]:  # in pieces under the gate's limit, so every sentence is checked
            if sentence is not None and len(piece) + len(sentence) + 1 <= claim_gate.MAX_STR_LEN:
                piece = f"{piece} {sentence}".strip()
                continue
            if piece:
                result = claim_gate.validate_text(piece, evidence, field="executive_snapshot", mode="enforce",
                                                  context={"alert_count": len(alerts)})
                found += [f.kind for f in result.failures] or ([] if result.passed else ["claim_gate"])
            piece = sentence or ""
        return sorted(set(found + _pairing_failures(text, alerts)))
    except Exception as exc:  # noqa: BLE001 - fail closed
        return [f"checker_error:{type(exc).__name__}"]
