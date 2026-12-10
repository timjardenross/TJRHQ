"""Reason and Synthesise adapters (P2.2). Separate from the frozen verifier: they only type what a later stage generated and check what it cites.

Principle: nothing a Reason or Synthesise reply says is a FACT. Judgements, interpretations, hypotheses and gaps are typed by field, carry the
finding ids they cite, and are *grounded* only if every cited finding has verified evidence in the index built from the evidence gate.
The index holds source span text and provenance, never generated wording, so generated text cannot become authoritative evidence however
many stages it passes through. Whether a judgement follows from its evidence is semantic (L3 or human review), not decided here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .adapt import VerifiedFinding
from .model import Kind


@dataclass
class EvidenceIndex:
    """finding id -> verified evidence items (source text, spans, provenance) as returned by ``VerifiedFinding.evidence_for_next_stage``."""
    items: dict[str, list[dict]] = field(default_factory=dict)

    @classmethod
    def build(cls, verified: dict[str, VerifiedFinding]) -> EvidenceIndex:
        return cls({fid: vf.evidence_for_next_stage() for fid, vf in verified.items()})

    def evidence(self, fid: str) -> list[dict]:
        return self.items.get(str(fid), [])

    def has_evidence(self, fid: str) -> bool:
        return bool(self.evidence(fid))


@dataclass
class StageItem:
    kind: Kind                      # never FACT
    field: str
    text: str                       # generated wording; a label, never evidence
    basis: tuple[str, ...] = ()
    grounded: bool = False          # every cited finding has verified evidence in the index
    ungrounded: tuple[str, ...] = ()
    evidence: tuple[dict, ...] = ()  # verified source spans of the cited findings: the only authoritative content


def _item(index: EvidenceIndex, kind: Kind, fld: str, text: object, basis: object = ()) -> StageItem:
    ids = tuple(dict.fromkeys(str(b) for b in (basis if isinstance(basis, (list, tuple)) else [basis]) if b))
    missing = tuple(b for b in ids if not index.has_evidence(b))
    ev = tuple(e for b in ids for e in index.evidence(b))
    return StageItem(kind, fld, str(text), ids, grounded=bool(ids) and not missing, ungrounded=missing, evidence=ev)


_JUDGEMENT_TEXT = {"assessment": Kind.JUDGEMENT, "reasoning": Kind.INTERPRETATION, "key_assumption": Kind.HYPOTHESIS, "challenge": Kind.HYPOTHESIS,
                   "competing_explanation": Kind.HYPOTHESIS, "what_would_change": Kind.HYPOTHESIS, "uncertainty": Kind.HYPOTHESIS}


def adapt_reason(reply: dict, index: EvidenceIndex) -> list[StageItem]:
    out: list[StageItem] = []
    for i, j in enumerate(reply.get("judgements") or []):
        if not isinstance(j, dict):
            continue
        for name, kind in _JUDGEMENT_TEXT.items():
            if j.get(name):
                out.append(_item(index, kind, f"judgements[{i}].{name}", j[name], j.get("basis")))
    for i, s in enumerate(reply.get("standing_reviews") or []):
        if isinstance(s, dict) and s.get("why"):
            out.append(_item(index, Kind.INTERPRETATION, f"standing_reviews[{i}].why", s["why"], s.get("basis")))
    for i, o in enumerate(reply.get("indicator_outcomes") or []):
        if isinstance(o, dict) and o.get("note"):
            out.append(_item(index, Kind.INTERPRETATION, f"indicator_outcomes[{i}].note", o["note"], o.get("basis")))
    return out


def adapt_synthesise(reply: dict, index: EvidenceIndex) -> list[StageItem]:
    out: list[StageItem] = []
    for i, b in enumerate(reply.get("bottom_line") or []):
        if isinstance(b, dict) and b.get("text"):
            out.append(_item(index, Kind.INTERPRETATION, f"bottom_line[{i}]", b["text"], b.get("basis")))
    for i, d in enumerate(reply.get("developments") or []):
        if isinstance(d, dict) and d.get("why_it_matters"):
            out.append(_item(index, Kind.INTERPRETATION, f"developments[{i}].why_it_matters", d["why_it_matters"], [d.get("finding"), *(d.get("basis") or [])]))
    for i, c in enumerate(reply.get("connections") or []):
        if isinstance(c, dict) and c.get("statement"):
            out.append(_item(index, Kind.INTERPRETATION, f"connections[{i}]", c["statement"], c.get("findings")))
    for i, w in enumerate(reply.get("watch") or []):
        if isinstance(w, dict) and (w.get("indicator") or w.get("why")):
            out.append(_item(index, Kind.HYPOTHESIS, f"watch[{i}]", f"{w.get('indicator', '')} {w.get('why', '')}".strip(), w.get("basis")))
    for i, g in enumerate(reply.get("gaps") or []):
        out.append(_item(index, Kind.HYPOTHESIS, f"gaps[{i}]", g))
    return out


def evidence_for_publication(items: list[StageItem]) -> list[dict]:
    """What a reader may be shown as established: the verified source spans behind grounded items, deduplicated. The generated items
    themselves are shown, if at all, labelled as generated interpretation, judgement or hypothesis."""
    seen: set[tuple] = set()
    out: list[dict] = []
    for it in items:
        if it.grounded:
            for e in it.evidence:
                key = tuple((s["record"], s["start"], s["end"]) for s in e["spans"])
                if key not in seen:
                    seen.add(key)
                    out.append(e)
    return out
