"""Data model: records, spans, claims and verdicts. Statement kinds are types, not labels on text."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Kind(str, Enum):
    """What a statement is. Only FACT, after verification, may be evidence for a later stage."""
    FACT = "fact"                    # a claim about the sources that must be verified
    INTERPRETATION = "interpretation"    # generated meaning: exposure, what is new, significance. Never evidence.
    HYPOTHESIS = "hypothesis"        # questions, alternatives, assumptions, what would change the view. Never evidence.
    JUDGEMENT = "judgement"          # an analytical judgement entered with its basis. Never a fact.


class Status(str, Enum):
    FACT = "fact"                    # provenance and structure verified; semantic support not further checked (see ``needs_l3``)
    UNVERIFIED = "unverified"        # could not be decided by L1+L2; shown labelled, never evidence
    REJECTED = "rejected"            # unsupported or contradicted; dropped


@dataclass(frozen=True)
class Record:
    """A permitted source record. ``rights`` is carried to every span; restricted records are never verified against."""
    id: str
    text: str
    rights: str          # no default: the caller must state the rights class; anything not in RIGHTS_PERMITTED fails closed
    title: str = ""


@dataclass(frozen=True)
class Span:
    record: str
    start: int
    end: int
    text: str
    how: str = "aligned"             # "quoted": the generator gave it and it matched verbatim; "aligned": found by the verifier
    context: str = ""                # the enclosing sentence, kept with a quote so qualifiers outside the quote are judged


@dataclass(frozen=True)
class Claim:
    kind: Kind
    text: str
    refs: tuple[str, ...] = ()
    field: str = ""                  # where it came from in the generated output
    quote: str = ""                  # optional verbatim span supplied by the generator


@dataclass
class Verdict:
    claim: Claim
    status: Status
    spans: list[Span] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    coverage: float = 0.0
    needs_l3: bool = False           # L2 passed but the claim type is not fully checkable by rules


# Fail closed: a record whose class is missing, empty or unknown is never verified against. "synthetic" is only for fixtures and is set
# explicitly by the harness that loads them.
RIGHTS_PERMITTED = frozenset({"open_licence", "synthetic"})
