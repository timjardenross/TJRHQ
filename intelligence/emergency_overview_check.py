"""Is the AI-written emergency overview supported by the alert rows? Used by emergency_alert_summary; any failure means
the digest carries the deterministic overview instead (the official warnings never depend on this).

Two checks over the whole text, and both must pass. The shared claim gate (invented names and figures, unsupported or
causal statements), fed each alert's facts as sentences plus neutral wording that carries no fact. And a strict reading
of every sentence, because the gate matches words across all alerts: each word must be a warning level, a hazard, a
state, a place held in an alert, or a listed connecting word, so anything else (a number, a negation, an unknown place,
a consequence, a pronoun) fails. A sentence states at most one level and one hazard, and every place it names must have
one alert, in the state named, with that level and that hazard together. Many truthful sentences fail this; the digest
then carries the count-only overview.
"""

from __future__ import annotations

import functools
import re

from intelligence import claim_gate

STATES = {"NSW": "New South Wales", "VIC": "Victoria", "QLD": "Queensland", "SA": "South Australia", "WA": "Western Australia",
          "TAS": "Tasmania", "ACT": "Australian Capital Territory", "NT": "Northern Territory"}
LEVELS = {"emergency_warning": "Emergency Warning", "watch_and_act": "Watch and Act", "advice": "Advice"}
# Wording with no fact in it: no level, place, hazard, number or consequence.
_NEUTRAL = ("Alerts, warnings and incidents are current, listed, active, issued, reported and in place. One remains; others relate to, "
            "are subject to, cover, apply to, affect, include and remain for areas, regions, districts, localities, parts, sites and communities near, around, "
            "across, within and surrounding places. Several, multiple, other, various, additional, also, including, further, "
            "elsewhere in these states, alongside, level, status, overview, today.")
_LEVEL_PHRASES = {"emergency warning": "emergency_warning", "emergency warnings": "emergency_warning",
                  "emergency level": "emergency_warning", "watch and act": "watch_and_act", "advice": "advice"}
_HAZARD_PHRASES = {
    "bushfire": ("bushfire",), "bushfires": ("bushfire",), "bush fire": ("bushfire",), "bush fires": ("bushfire",),
    "fire": ("bushfire", "structure_fire"), "fires": ("bushfire", "structure_fire"),
    "structure fire": ("structure_fire",), "structure fires": ("structure_fire",),
    "hazard reduction": ("hazard_reduction",), "planned burn": ("hazard_reduction",), "planned burns": ("hazard_reduction",),
    "flood": ("flood",), "floods": ("flood",), "flooding": ("flood",), "storm": ("storm",), "storms": ("storm",),
    "severe weather": ("severe_weather",), "cyclone": ("cyclone",), "cyclones": ("cyclone",),
    "tropical cyclone": ("cyclone",), "heatwave": ("heatwave",), "heatwaves": ("heatwave",), "tsunami": ("tsunami",),
    "thunderstorm asthma": ("thunderstorm_asthma",),
}
_WARNING_NOUNS = {"warning", "warnings"}
# The only other words a sentence may use. No negation, number, quantity, time, pronoun, cause or effect belongs here.
_CONNECTING = {
    "a", "an", "the", "and", "in", "on", "at", "near", "for", "of", "to", "with", "around", "across", "within",
    "there", "is", "are", "has", "have", "been", "level", "current", "currently", "active", "listed", "issued",
    "reported", "covering", "covers", "cover", "applies", "apply", "relates", "relate", "including", "includes",
    "remain", "remains", "subject", "other", "alert", "alerts", "incident", "incidents", "area", "areas",
    "region", "district", "today", "overview",
} | _WARNING_NOUNS
_NOT_A_PLACE = _CONNECTING | {w for phrase in [*_LEVEL_PHRASES, *_HAZARD_PHRASES] for w in phrase.split()}
_ODD_CHARACTER = re.compile(r"[^A-Za-z0-9'\u2019 ,;:.!?()\-\u2013\u2014/\n\r\t]")


def _words(value: object) -> list[str]:
    return re.findall(r"[A-Za-z0-9'\u2019]+", str(value or ""))


def _places(alert: dict) -> set[str]:
    """The names this alert may be referred to by: each part of its location (its headline only when it has none), kept
    whole so that "North Hobart" is never read as "Hobart". Parts holding a figure, or only generic words, are not names."""
    found: set[str] = set()
    source = str(alert.get("location") or alert.get("headline") or "")
    for part in re.split(r"[,;:()\[\]/|]| - | \u2014 | \u2013 | at | to | near ", source):
        words = [w.lower() for w in _words(part)]
        if words and words[0] == "the":
            words = words[1:]
        for name in (words, words[:-1] if words and words[-1] in ("area", "areas") else []):
            if name and all(w.isalpha() or w.replace("'", "").replace("\u2019", "").isalpha() for w in name) \
                    and not all(w in _NOT_A_PLACE for w in name):
                found.add(" ".join(name))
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


def _read(sentence: str, names: dict[str, list[dict]], states: dict[str, str]) -> list[tuple[str, str]] | None:
    """The sentence as (kind, value) pieces, longest match first. None when any word is not accounted for."""
    words = _words(sentence)
    low = [w.lower() for w in words]
    longest = max((len(k.split()) for k in [*names, *states, *_LEVEL_PHRASES, *_HAZARD_PHRASES]), default=1)
    pieces: list[tuple[str, str]] = []
    i = 0
    while i < len(words):
        for n in range(min(longest, len(words) - i), 0, -1):
            phrase, exact = " ".join(low[i:i + n]), " ".join(words[i:i + n])
            if phrase in _LEVEL_PHRASES:
                pieces.append(("level", _LEVEL_PHRASES[phrase]))
                if phrase.endswith(("warning", "warnings")):
                    pieces.append(("word", "warning"))
            elif exact in states or (phrase in states and words[i][0].isupper()):  # codes are case-sensitive: "ACT" is not "Act"
                pieces.append(("state", states[exact if exact in states else phrase]))
            elif phrase in names and words[i][0].isupper():
                pieces.append(("place", phrase))
            elif phrase in _HAZARD_PHRASES:
                pieces.append(("hazard", phrase))
            elif n == 1 and phrase in _CONNECTING:
                pieces.append(("word", phrase))
            else:
                continue
            i += n
            break
        else:
            return None
    return pieces


def _holds(a: dict, *, levels: set[str], kinds: tuple[str, ...], warning: bool) -> bool:
    """Whether this one alert carries the sentence's level and hazard together."""
    severity = str(a.get("severity"))
    return ((not levels or severity in levels) and (not kinds or str(a.get("alert_type")) in kinds)
            and (not warning or severity in LEVELS))


def _association_failures(text: str, alerts: list[dict]) -> list[str]:
    names: dict[str, list[dict]] = {}
    states: dict[str, str] = {}
    for a in alerts:
        for name in _places(a):
            names.setdefault(name, []).append(a)
    for code, full in STATES.items():
        states[code] = code
        states[full.lower()] = code
    if _ODD_CHARACTER.search(text):
        return ["unrecognised_character"]
    sentences = _sentences(text)
    if not any(_words(s) for s in sentences):
        return ["empty_overview"]
    failures = []
    for sentence in sentences:
        pieces = _read(sentence, names, states)
        if pieces is None:
            failures.append("unrecognised_wording")
            continue
        found = {kind: {v for k, v in pieces if k == kind} for kind in ("level", "hazard", "state", "place", "word")}
        hazards = {_HAZARD_PHRASES[h] for h in found["hazard"]}
        if len(found["level"]) > 1 or len(hazards) > 1:
            failures.append("more_than_one_level_or_hazard_in_a_sentence")
            continue
        if found["place"] and len(found["state"]) > 1:
            failures.append("more_than_one_state_with_places")
            continue

        levels, kinds, warning = found["level"], next(iter(hazards), ()), bool(found["word"] & _WARNING_NOUNS)
        holds = functools.partial(_holds, levels=levels, kinds=kinds, warning=warning)
        matching = [a for a in alerts if holds(a)]
        held_states = {str(a.get("jurisdiction")) for a in matching}
        supported = bool(matching) and found["state"] <= held_states
        for name in found["place"]:
            # with no state named, a name used in several states must hold the claim in every one of them
            wanted = found["state"] or {str(a.get("jurisdiction")) for a in names[name]}
            supported = supported and wanted <= {str(a.get("jurisdiction")) for a in names[name] if holds(a)}
        if not supported:
            failures.append("level_hazard_or_place_not_held_by_one_alert")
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
        return sorted(set(found + _association_failures(text, alerts)))
    except Exception as exc:  # noqa: BLE001 - fail closed
        return [f"checker_error:{type(exc).__name__}"]
