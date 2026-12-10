"""Adapters: turn a generated Understand reply into typed claims, and expose only verified facts to the next stage (the evidence gate)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Claim, Kind, Record, Status, Verdict
from .verify import SemanticVerifier, verify

_REF = re.compile(r"\b[rh]\d+\b", re.IGNORECASE)


def clean_refs(refs) -> tuple[str, ...]:
    """Reference tokens as written by a generator ("r1", "<token>|r1", "Metro Daily, r1") -> record ids."""
    if isinstance(refs, str):
        refs = [refs]
    return tuple(dict.fromkeys(m.lower() for x in (refs or []) for m in _REF.findall(str(x))))


def records_from_reports(reports: list[dict], rights: str) -> list[Record]:
    """Understand input reports -> records. Title and summary are the permitted text; publisher and date are context, not claimed text."""
    return [Record(id=str(r.get("ref")).lower(), text=f"{r.get('title', '')}. {r.get('summary', '')}".strip(), rights=rights,
                   title=f"{r.get('title', '')} {r.get('publisher', '')} {r.get('published', '')}") for r in reports]


def claims_from_understand(reply: dict, all_refs: tuple[str, ...]) -> list[Claim]:
    """Kind is assigned by field, never by wording. Only facts, the development line and a cited consequence are FACT candidates."""
    out: list[Claim] = []
    if reply.get("development"):
        out.append(Claim(Kind.FACT, str(reply["development"]), all_refs, "development"))
    for i, f in enumerate(reply.get("facts") or []):
        if isinstance(f, dict):
            out.append(Claim(Kind.FACT, str(f.get("text", "")), clean_refs(f.get("refs")), f"facts[{i}]", str(f.get("quote", ""))))
    cons = reply.get("consequence")
    if isinstance(cons, dict) and cons.get("statement"):
        out.append(Claim(Kind.FACT, str(cons["statement"]), clean_refs(cons.get("refs")), "consequence"))
    for key, sub in (("what_is_new", "statement"), ("exposure", "statement")):
        v = reply.get(key)
        if isinstance(v, dict) and v.get(sub):
            out.append(Claim(Kind.INTERPRETATION, str(v[sub]), (), f"{key}.{sub}"))
    for key in ("significance_reason", "confidence_reason"):
        if reply.get(key):
            out.append(Claim(Kind.INTERPRETATION, str(reply[key]), (), key))
    for i, q in enumerate(reply.get("open_questions") or []):
        out.append(Claim(Kind.HYPOTHESIS, str(q), (), f"open_questions[{i}]"))
    return out


@dataclass
class VerifiedFinding:
    verdicts: list[Verdict] = field(default_factory=list)

    def facts(self) -> list[Verdict]:
        return [v for v in self.verdicts if v.claim.kind is Kind.FACT and v.status is Status.FACT]

    def evidence_for_next_stage(self) -> list[dict]:
        """The only evidence a later stage may use: the source text of verified spans, with provenance. Interpretation, hypotheses and
        unverified claims are not returned, whatever their wording; generated claim text is returned only as a labelled gloss."""
        return [{"evidence": [s.context or s.text for s in v.spans], "refs": list(v.claim.refs), "field": v.claim.field,
                 "spans": [{"record": s.record, "start": s.start, "end": s.end, "text": s.text, "context": s.context, "how": s.how} for s in v.spans],
                 "generated_gloss": v.claim.text,        # the generator's wording: a label for readers, never authoritative evidence
                 "needs_l3": v.needs_l3} for v in self.facts()]

    def unresolved(self) -> list[Verdict]:
        """Claims neither accepted nor contradicted. They stay visible, labelled, and are never evidence."""
        return [v for v in self.verdicts if v.claim.kind is Kind.FACT and v.status is Status.UNVERIFIED]


def verify_understand(reply: dict, records: list[Record], l3: SemanticVerifier | None = None) -> VerifiedFinding:
    claims = claims_from_understand(reply, tuple(r.id for r in records))
    return VerifiedFinding([verify(c, records, l3) for c in claims])
