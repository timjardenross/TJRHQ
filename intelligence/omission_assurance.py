"""Omission assurance: suppressed reports that the edition's own criteria say may matter (replaces the AI-13 model second opinion).

Deterministic. No model call, no write, no publication. It returns event ids, source names, criterion labels and counts only: never a
title, summary or matched word. It is an assurance input, not a reader section: the result goes to the evaluation record and, when the
reasoning transaction is redesigned, to the challenge step's omission check as event ids for the pack it already receives.

A suppressed report qualifies when any of these holds:
- ``criteria``  it meets at least BREADTH_MIN_CRITERIA of the edition's own significance criteria (significance_edition.assess). The
                same criteria rank the edition, so this asks "would the edition have weighed this, had it not been suppressed?";
- ``requirement`` it strongly matches a priority intelligence requirement;
- ``relevance`` its stored operational_relevance is at least 0.5 and its suppression reason is one the old audit covered (only where
                those columns are present; a snapshot without them is reported as not assessed on this basis, never as clean).
No keyword list is added here: the criteria are the edition's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from intelligence.brief import significance_edition as se

AUDITED_REASONS = frozenset({"media_no_or_signal", "media_source_low_relevance"})
RELEVANCE_FLOOR = 0.5
_WORD = re.compile(r"\s*\(.*\)$")


@dataclass(frozen=True)
class Item:
    event_id: str
    source: str
    grounds: tuple[str, ...]          # criteria | requirement | relevance
    criteria: tuple[str, ...]         # criterion labels, without the matched words
    considered: bool                  # the edition or reasoning pack already holds this event


@dataclass
class Result:
    suppressed: int = 0
    items: list[Item] = field(default_factory=list)
    relevance_assessed: bool = True

    @property
    def not_considered(self) -> list[Item]:
        return [i for i in self.items if not i.considered]

    def summary(self) -> dict:
        by_source: dict[str, int] = {}
        for i in self.not_considered:
            by_source[i.source] = by_source.get(i.source, 0) + 1
        return {"suppressed": self.suppressed, "qualifying": len(self.items), "already_considered": len(self.items) - len(self.not_considered),
                "not_considered": len(self.not_considered), "relevance_basis_assessed": self.relevance_assessed,
                "not_considered_by_source": dict(sorted(by_source.items(), key=lambda kv: (-kv[1], kv[0])))}


def _labels(basis: list[str]) -> tuple[str, ...]:
    return tuple(_WORD.sub("", b) for b in basis)


def suppressed_relevant(rows: list[dict], *, considered: set[str], pirs: list | None = None,
                        dependencies: list[dict] | None = None) -> Result:
    """``rows`` are stored reports (event_id, raw_title, raw_summary, source name, suppressed, optional operational_relevance and
    suppression_reason). ``considered`` is the set of event ids the edition or the reasoning pack already holds."""
    out = Result()
    if dependencies is None:
        dependencies = se.load_domains().get("dependencies") or []
    for r in rows:
        if not r.get("suppressed"):
            continue
        out.suppressed += 1
        eid = str(r.get("event_id") or "")
        source = str(r.get("source_name") or (r.get("intelligence_source_registry") or {}).get("source_name") or "")
        c = se.assess(se.Candidate(ref=eid, title=str(r.get("raw_title") or ""), summary=str(r.get("raw_summary") or ""), source=source,
                                   layer="", domain="", kind="news"), pirs, dependencies)
        grounds = []
        if c.criteria >= se.BREADTH_MIN_CRITERIA:
            grounds.append("criteria")
        if c.requirement:
            grounds.append("requirement")
        if "operational_relevance" not in r:
            out.relevance_assessed = False
        elif (r.get("operational_relevance") or 0) >= RELEVANCE_FLOOR and r.get("suppression_reason") in AUDITED_REASONS:
            grounds.append("relevance")
        if grounds:
            out.items.append(Item(event_id=eid, source=source, grounds=tuple(grounds), criteria=_labels(c.basis), considered=eid in considered))
    out.items.sort(key=lambda i: (i.considered, -len(i.criteria), i.source, i.event_id))
    return out


def challenge_refs(result: Result, most: int = 20) -> list[str]:
    """Event ids for the reasoning challenge step's omission check: qualifying reports the pack does not already hold."""
    return [i.event_id for i in result.not_considered[:most]]
