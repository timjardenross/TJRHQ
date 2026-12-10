"""L1 provenance and L2 structural consistency, plus the L3 interface (abstains by default). Deterministic; no model.

Fail-closed rules (P2.2, after the independent assessment of 6e8b478ef):
- A record whose rights class is missing or not permitted is never verified against.
- A claim is accepted as a FACT by rules only when every content word, number, name and qualifier it carries is present in the supporting
  span(s), in the same order, and nothing material (negation, hedge, attribution, condition, quantifier) is added or dropped. Anything else that
  is not contradicted stays UNVERIFIED for L3 or review; it is not promoted and not discarded.
- Evidence handed on is the source span text; the generated wording travels only as a labelled gloss (see adapt.py).
"""
from __future__ import annotations

import re
from typing import Protocol

from . import text as tx
from .model import RIGHTS_PERMITTED, Claim, Kind, Record, Span, Status, Verdict

REJECT_COVERAGE = 0.35   # below this nothing in the cited records states the claim
MAX_SPANS = 3
_FAILURE = re.compile(r"\b(?:fail\w*|outage\w*|disrupt\w*|unavailab\w*|down|unable|degrad\w*|interrupt\w*)\b", re.IGNORECASE)


class SemanticVerifier(Protocol):
    """L3: an independent verifier (a different model from the generator; sees only claim and span). Not implemented in P2.2."""
    def supports(self, claim: str, spans: list[str]) -> str: ...      # "supported" | "unsupported" | "abstain"


class AbstainingVerifier:
    def supports(self, claim: str, spans: list[str]) -> str:
        return "abstain"


def _candidates(claim_stems: set[str], records: list[Record]) -> list[tuple[float, Span]]:
    out = []
    for r in records:
        t = tx.norm(r.text)
        for a, b in tx.sentences(t):
            sent = t[a:b]
            hit = len(claim_stems & tx.content_stems(sent)) / len(claim_stems) if claim_stems else 0.0
            out.append((hit, Span(r.id, a, b, sent)))
    return sorted(out, key=lambda x: -x[0])


def _quoted(claim: Claim, by_id: dict[str, Record]) -> Span | None:
    """A generator-supplied quote must occur verbatim, on word boundaries, in a cited record. The enclosing sentence is kept as context."""
    q = tx.norm(claim.quote)
    if not q:
        return None
    for ref in claim.refs:
        rec = by_id.get(ref)
        if not rec:
            continue
        t = tx.norm(rec.text)
        for m in re.finditer(r"(?<![\w])" + re.escape(q) + r"(?![\w])", t):
            sent = next((t[a:b] for a, b in tx.sentences(t) if a <= m.start() < b), q)
            return Span(rec.id, m.start(), m.end(), q, how="quoted", context=sent)
    return None


def verify(claim: Claim, records: list[Record], l3: SemanticVerifier | None = None) -> Verdict:
    """Verify one FACT claim against its cited records. Other kinds are never verified as facts."""
    v = Verdict(claim, Status.REJECTED)
    if claim.kind is not Kind.FACT:
        v.reasons.append(f"{claim.kind.value} is not evidence and is not verified as a fact")
        v.status = Status.UNVERIFIED
        return v
    by_id = {r.id: r for r in records}
    cited = [by_id[r] for r in claim.refs if r in by_id]
    if not claim.refs or not cited:
        v.reasons.append("no valid cited record")
        return v
    blocked = [r.id for r in cited if r.rights not in RIGHTS_PERMITTED]
    if blocked:
        v.reasons.append("cited record rights missing, unknown or not permitted: " + ",".join(blocked))
        return v
    q = None
    if claim.quote:
        q = _quoted(claim, by_id)
        if q is None:
            v.reasons.append("quoted span not found verbatim in the cited records")
            return v
    cstems = tx.content_stems(claim.text)
    if not cstems:
        v.reasons.append("no checkable content")
        return v
    # a quote is judged inside its sentence: qualifiers, negation and attribution outside the quote still count
    spans: list[Span] = [Span(q.record, q.start, q.end, q.context or q.text, how="quoted", context=q.context)] if q else []
    covered: set[str] = tx.content_stems(spans[0].text) if spans else set()
    for hit, sp in _candidates(cstems, cited):
        if len(spans) >= MAX_SPANS or cstems <= covered:
            break
        if (cstems & tx.content_stems(sp.text)) - covered and (hit > 0 or not spans):
            spans.append(sp)
            covered |= tx.content_stems(sp.text)
    v.spans = [Span(s.record, s.start, s.end, q.text if (q and i == 0) else s.text, s.how, s.context or (s.text if q and i == 0 else "")) for i, s in enumerate(spans)]
    v.coverage = len(cstems & covered) / len(cstems)
    if not spans or v.coverage < REJECT_COVERAGE:
        v.reasons.append(f"no span states it (coverage {v.coverage:.2f})")
        return v
    all_text = " ".join(r.text + " " + r.title for r in cited)
    span_text = " ".join(s.text for s in spans)
    hard, soft = _structure(claim.text, span_text, all_text)
    v.reasons += hard + soft
    if hard:
        return v
    # each sentence of the claim must be carried by one sentence of a cited record: words gathered from different sentences are not support
    pool = [tx.content_stems(sp.text) for _, sp in _candidates(set(), cited)] + [tx.content_stems(s.text) for s in spans]
    if not all(any(tx.content_stems(cs) <= p for p in pool) for cs in (tx.norm(claim.text)[a:b] for a, b in tx.sentences(tx.norm(claim.text)))):
        soft.append("the claim's words are spread across different sentences of the record (support not established by rules)")
        v.reasons.append(soft[-1])
    missing = cstems - covered
    if missing:
        v.reasons.append("words not in the supporting span: " + ", ".join(sorted(missing)))
        soft.append(v.reasons[-1])
    if soft:
        v.status = Status.UNVERIFIED
        v.needs_l3 = True
        return v
    v.status = Status.FACT
    v.needs_l3 = True                     # rules cannot establish that the span means what the claim says; L3 or the human gate does
    if l3 is not None:
        verdict = l3.supports(claim.text, [s.text for s in spans])
        if verdict == "unsupported":
            v.status, v.reasons = Status.REJECTED, [*v.reasons, "L3: unsupported"]
        elif verdict == "supported":
            v.needs_l3 = False
        else:
            v.status, v.reasons = Status.UNVERIFIED, [*v.reasons, "L3: abstained"]
    return v


def _structure(claim: str, span: str, record_text: str) -> tuple[list[str], list[str]]:
    """L2. Returns (hard failures, soft doubts). Hard = contradicted or fabricated; soft = not established by rules."""
    hard: list[str] = []
    soft: list[str] = []
    cn, sn = tx.numbers(claim), tx.numbers(span)
    missing = cn - sn
    if missing:
        if missing - tx.numbers(record_text):
            hard.append("number in no cited record: " + ", ".join(f"{m:g}" for m in sorted(missing - tx.numbers(record_text))))
        else:
            soft.append("number only elsewhere in the record: " + ", ".join(f"{m:g}" for m in sorted(missing)))
    elif not tx.is_subsequence(tx.numbers_ordered(claim), tx.numbers_ordered(span)):
        soft.append("numbers present but not in the span's order (which quantity goes with what is not established)")
    cm, sm = tx.months(claim), tx.months(span)
    if cm - sm:
        (hard if (cm - sm) - tx.months(record_text) else soft).append("date or month not in the supporting span")
    ce, se, re_ = tx.entities(claim), tx.entities(span), tx.entities(record_text)
    gone = ce - se
    if gone - re_:
        hard.append("named entity in no cited record: " + ", ".join(sorted(gone - re_)))
    elif gone:
        soft.append("named entity only elsewhere in the record: " + ", ".join(sorted(gone)))
    elif not tx.is_subsequence(tx.entities_ordered(claim), tx.entities_ordered(span)) and len(tx.entities_ordered(claim)) > 1:
        soft.append("named things present but not in the span's order (roles or direction not established)")
    first = {tx.stem(m.group(0)) for m in (re.match(r"[A-Za-z][A-Za-z'-]*", tx.norm(claim)[a:b]) for a, b in tx.sentences(tx.norm(claim))) if m}
    unknown_first = {w for w in first if w not in tx.content_stems(record_text) and w not in tx.content_stems(span) and w.lower() not in tx.STOP}
    if unknown_first:
        soft.append("sentence-initial word in no cited record: " + ", ".join(sorted(unknown_first)))
    # negation, hedging and qualifiers are judged on the span clause that best carries the claim
    cstems = tx.content_stems(claim)

    def score(c: str) -> float:
        cs = tx.content_stems(c)
        shared = len(cs & cstems)
        return shared * shared / max(1, len(cs))
    scored = sorted(((score(c), c) for c in tx.clauses(span)), key=lambda x: -x[0])
    top = scored[0][0] if scored else 0.0
    near = [c for n, c in scored if n >= top - 1e-9] if top > 0 else [span]
    span_neg = any(tx.negated(c) for c in near)
    if tx.negated(claim) != span_neg:
        if tx.negated(claim) and any(tx.negated(c) and len(tx.content_stems(c) & cstems) >= 2 for c in tx.clauses(record_text)):
            soft.append("negation stated in another sentence of the cited record")
        elif span_neg and _FAILURE.search(claim):
            soft.append("span negates an ability; the claim states the failure (paraphrase, not decided by rules)")
        else:
            hard.append("polarity differs between claim and span")
    if any(tx.hedged(c) for c in near) and not tx.hedged(claim):
        hard.append("span is hedged or attributed; the claim states it flatly")
    elif tx.attributed(span) and not (tx.attributed(claim) or tx.hedged(claim)):
        soft.append("span reports what someone said; the claim states it without attribution (needs L3 or review)")
    near_text = " ".join(near)
    qd = tx.qualifiers(claim) ^ tx.qualifiers(near_text)
    if qd:
        soft.append("qualifier added or dropped (condition, modal, quantifier, superlative): " + ", ".join(sorted(qd)))
    return hard, soft
