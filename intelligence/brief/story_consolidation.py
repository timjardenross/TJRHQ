"""Story-level consolidation of reports for the delivered edition (pure, deterministic, no model call).

Two reports about the same development are joined into one story; how they relate is kept, so consolidation never discards
corroboration, provenance or changed intelligence:

  DUPLICATE         the same development reported again by the same publisher (or the same address)
  CORROBORATION     the same development reported by an independent publisher
  NEW_EVIDENCE      a later report of the same development adds facts (figures, named consequences) the earlier lacked
  ESCALATION        a later report widens scope or consequence (escalation wording or a higher stated severity)
  CONTRADICTION     a later report disputes or corrects the earlier account
  RELATED_DISTINCT  same actor or subject area, but a different development: never merged
  UNRELATED         nothing in common

Distinct developments are not joined because they share an organisation, sector or underlying risk: joining needs most of the
distinctive subject words in common, not one shared word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

DUPLICATE = "duplicate"
CORROBORATION = "corroboration"
NEW_EVIDENCE = "new evidence"
ESCALATION = "escalation"
CONTRADICTION = "contradiction"
RELATED_DISTINCT = "related, distinct"
UNRELATED = "unrelated"
SAME_DEVELOPMENT = (DUPLICATE, CORROBORATION, NEW_EVIDENCE, ESCALATION, CONTRADICTION)

_STOP = frozenset({"the", "a", "an", "to", "of", "for", "on", "in", "and", "or", "with", "as", "at", "by", "its", "it", "is",
                   "are", "was", "were", "be", "been", "from", "into", "over", "after", "before", "about", "than", "that",
                   "this", "these", "those", "new", "more", "says", "said", "say", "report", "reports", "reported", "update",
                   "updated", "latest", "today", "amid", "australia", "australian", "australians"})
_CONTRADICT_RX = re.compile(r"\b(?:den(?:y|ies|ied)|disput\w+|refut\w+|reject(?:s|ed)? (?:claims?|reports?)|false|incorrect|inaccurate|"
                            r"not (?:affected|impacted|compromised|breached)|no evidence|retract\w*|correct(?:s|ed|ion)|walk(?:s|ed)? back)\b",
                            re.IGNORECASE)
_ESCALATE_RX = re.compile(r"\b(?:escalat\w+|widen\w*|expand\w*|spread\w*|more (?:customers|people|users|records|services|sites)|"
                          r"additional|class action|charged|criminal|ransom\w*|(?:data|records) (?:published|leaked|posted)|"
                          r"leaked online|extended|worsen\w*|state of emergency|evacuat\w+)\b", re.IGNORECASE)
_CONSEQUENCE_RX = re.compile(r"\b(?:passports?|driver'?s? licen[cs]es?|medicare|bank (?:details|accounts?)|credit cards?|tax file|"
                             r"date of birth|addresses|phone numbers|health (?:records|information)|outage|offline|closed|cancell?ed|"
                             r"suspended|restored|recalled?|deaths?|injur\w+|fined|penalt\w+)\b", re.IGNORECASE)
_NUMBER_RX = re.compile(r"\b\d[\d,.]*\s*(?:%|per ?cent|million|m|k|thousand|customers|people|records|accounts)?\b", re.IGNORECASE)


def words(text: str, generic: frozenset = frozenset()) -> set[str]:
    """Distinctive subject words: lower case, no stop or generic words, simple plural folding."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", (text or "").casefold()):
        if len(w) < 3 or w in _STOP or w in generic:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def same_development(a: set[str], b: set[str]) -> bool:
    """Most distinctive words in common. One shared word (an organisation, a sector, a verb) is never enough."""
    shared = a & b
    if len(shared) < 2:
        return False
    smaller = min(len(a), len(b)) or 1
    return len(shared) / len(a | b) >= 0.5 or (len(shared) >= 3 and len(shared) / smaller >= 0.6)


@dataclass
class Report:
    id: str
    title: str
    summary: str = ""
    source: str = ""
    family: str = ""                 # publisher family; independent corroboration means a different family
    url: str = ""
    collected_at: str = ""
    severity: int = 0                # stated severity or status rank when known (higher = worse); 0 = unknown

    @property
    def publisher(self) -> str:
        return (self.family or self.source).casefold()


def relate(earlier: Report, later: Report, generic: frozenset = frozenset()) -> str:
    a, b = words(earlier.title, generic), words(later.title, generic)
    same = (earlier.url and earlier.url == later.url) or same_development(a, b)
    if not same:
        return RELATED_DISTINCT if a & b else UNRELATED
    return within(earlier, later, generic)


def within(earlier: Report, later: Report, generic: frozenset = frozenset()) -> str:
    """How a later report of the SAME development relates to an earlier one (the caller has decided they are the same)."""
    earlier_text, later_text = f"{earlier.title} {earlier.summary}", f"{later.title} {later.summary}"
    if _CONTRADICT_RX.search(later_text) and not _CONTRADICT_RX.search(earlier_text):
        return CONTRADICTION
    if (later.severity > earlier.severity > 0) or (_ESCALATE_RX.search(later_text) and not _ESCALATE_RX.search(earlier_text)):
        return ESCALATION
    later_is_later = str(later.collected_at) >= str(earlier.collected_at)
    new_numbers = {n.strip() for n in _NUMBER_RX.findall(later_text)} - {n.strip() for n in _NUMBER_RX.findall(earlier_text)}
    new_consequence = {m.casefold() for m in _CONSEQUENCE_RX.findall(later_text)} - {m.casefold() for m in _CONSEQUENCE_RX.findall(earlier_text)}
    if later_is_later and (new_numbers or new_consequence):
        return NEW_EVIDENCE
    if earlier.url and earlier.url == later.url or earlier.publisher == later.publisher:
        return DUPLICATE
    return CORROBORATION


@dataclass
class Story:
    reports: list[Report] = field(default_factory=list)
    relations: list[str] = field(default_factory=list)          # relation of each later report to the story
    related: list[str] = field(default_factory=list)            # ids of related but distinct reports (kept as their own stories)

    @property
    def lead(self) -> Report:
        return self.reports[0]

    @property
    def publishers(self) -> set[str]:
        return {r.publisher for r in self.reports}

    @property
    def independent_sources(self) -> int:
        return len(self.publishers)

    def notes(self) -> list[str]:
        """Words for the edition: what consolidation found, so nothing material is hidden by joining."""
        out = []
        if self.independent_sources > 1:
            out.append(f"{self.independent_sources} independent sources")
        if DUPLICATE in self.relations:
            out.append(f"{self.relations.count(DUPLICATE)} repeat report(s) folded in")
        for rel, words_ in ((ESCALATION, "escalated in later reporting"), (NEW_EVIDENCE, "new evidence in later reporting"),
                            (CONTRADICTION, "contradictory reporting, not reconciled")):
            if rel in self.relations:
                out.append(words_)
        return out


def consolidate(reports: list[Report], generic: frozenset = frozenset()) -> list[Story]:
    """Reports in collection order -> stories. A report joins the first story whose reports describe the same development."""
    stories: list[Story] = []
    for r in sorted(reports, key=lambda x: (str(x.collected_at), x.id)):
        home = None
        for s in stories:
            rels = [relate(x, r, generic) for x in s.reports]
            if any(rel in SAME_DEVELOPMENT for rel in rels):
                home = s
                # the strongest relation to any report already in the story describes the newcomer
                order = (CONTRADICTION, ESCALATION, NEW_EVIDENCE, CORROBORATION, DUPLICATE)
                s.relations.append(next(rel for rel in order if rel in rels))
                s.reports.append(r)
                break
            if RELATED_DISTINCT in rels:
                s.related.append(r.id)
        if home is None:
            stories.append(Story(reports=[r]))
    return stories
