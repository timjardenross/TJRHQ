"""Batch exchange with an external processing provider (Claude Max): schema, intake validation and evidence gating. Pure: no I/O, no network.

The provider's reply is generated text. Nothing in it is evidence. Each FACT it offers must cite one item of the batch and quote that item verbatim;
the frozen verifier (L1 provenance, L2 structure) decides whether the fact is accepted, left unverified or rejected. Interpretations, risks,
judgements, connections, watch items and gaps are typed by field, kept with the items they cite, and marked as citing verified evidence or not.
Unknown fields and malformed parts are kept as unresolved items, never silently dropped and never promoted.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .adapt import VerifiedFinding
from .model import Claim, Kind, Record, Status
from .stages import EvidenceIndex, StageItem, _ids, _item
from .verify import verify

SCHEMA_VERSION = "batch-result-1"
PROMPT_VERSION = "cb-p3"
KEYS = {"batch_id", "schema", "items", "connections", "risks", "judgements", "watch", "gaps", "abstained", "synthesis", "discovered"}
CHANGES = {"strengthened", "weakened", "unchanged"}
LINKS = {"shared_dependency", "shared_actor", "reported_cause", "same_mechanism"}
CONFIDENCE = {"low", "medium", "high"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DID = re.compile(r"d\d{1,3}")
_URL = re.compile(r"https?://\S+")


@dataclass
class Report:
    batch_id: str
    errors: list[str] = field(default_factory=list)            # structural problems: the batch is not incorporated if any is blocking
    blocking: bool = False
    verdicts: dict[str, VerifiedFinding] = field(default_factory=dict)      # item_ref -> verified facts
    claude_text: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)    # item_ref -> (quote, Claude wording, gate status of the quote): generated, never promoted
    held: list[tuple[str, str, str, str]] = field(default_factory=list)     # (item_ref, quote, status, reasons) for quotes the gate did not accept
    quoted: dict[str, list[str]] = field(default_factory=dict)              # item_ref -> quotes ACCEPTED by the frozen gate (the verified evidence objects)
    discovered: dict[str, dict] = field(default_factory=dict)               # Claude-discovered evidence: kept with its source, never verified here
    stage_items: list[StageItem] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def records_from_items(items: list[dict]) -> dict[str, Record]:
    """Items as exported by the VM (item_ref, title, text, rights) -> verifier records. Rights are the class the exporter stated; no default."""
    return {str(i["item_ref"]): Record(str(i["item_ref"]), f"{i.get('title', '')}. {i.get('text', '')}".strip(), rights=str(i.get("rights", "")),
                                       title=f"{i.get('source', '')} {i.get('published', '')}") for i in items}


def validate_result(result: object, manifest: dict, records: dict[str, Record]) -> Report:
    """Intake validation of the provider's reply against the batch manifest. Never raises on malformed input."""
    rep = Report(str((result or {}).get("batch_id", "")) if isinstance(result, dict) else "")
    if not isinstance(result, dict):
        rep.errors.append("reply is not a JSON object")
        rep.blocking = True
        return rep
    if result.get("batch_id") != manifest.get("batch_id"):
        rep.errors.append("batch_id does not match the manifest")
        rep.blocking = True
    if result.get("schema") != SCHEMA_VERSION:
        rep.errors.append(f"schema is not {SCHEMA_VERSION}")
        rep.blocking = True
    if rep.blocking:
        return rep
    refs = {i["item_ref"] for i in manifest.get("items", [])}
    for n, d in enumerate(result.get("discovered") or []):
        ok = (isinstance(d, dict) and _DID.fullmatch(str(d.get("id", ""))) and str(d["id"]) not in rep.discovered and _URL.match(str(d.get("link", "")))
              and str(d.get("source", "")).strip() and str(d.get("statement", "")).strip() and len(str(d.get("quote", "")).split()) <= 30)
        if ok:
            rep.discovered[str(d["id"])] = d
        else:
            rep.unresolved.append(f"discovered[{n}]: needs a unique id d<n>, source name, http(s) link, statement and a quote of at most 30 words; kept unresolved")
    for k in result:
        if k not in KEYS:
            rep.unresolved.append(f"unrecognised field kept unresolved: {k}")
    seen: set[str] = set()
    for n, it in enumerate(result.get("items") or []):
        if not isinstance(it, dict) or it.get("item_ref") not in refs:
            rep.errors.append(f"items[{n}]: unknown or missing item_ref")
            continue
        ref = it["item_ref"]
        if ref in seen:
            rep.errors.append(f"items[{n}]: duplicate item_ref {ref}")
            continue
        seen.add(ref)
        rel = it.get("relevance")
        if not (isinstance(rel, int) and not isinstance(rel, bool) and 0 <= rel <= 3):
            rep.errors.append(f"items[{n}]: relevance must be an integer 0 to 3")
        else:
            rep.counts[f"relevance_{rel}"] += 1
        claims, gen = [], []
        for j, f in enumerate(it.get("facts") or []):
            q = str(f.get("quote", "")).strip() if isinstance(f, dict) else ""
            if isinstance(f, dict) and isinstance(f.get("text"), str) and f["text"].strip() and len(q.split()) >= 3:
                # Quote-anchored intake: the verbatim quotation is the evidence object put to the frozen gate. Claude's own wording is kept apart as generated text.
                claims.append(Claim(Kind.FACT, q, (ref,), f"items[{n}].facts[{j}]", q))
                gen.append(str(f["text"]))
            else:
                rep.unresolved.append(f"items[{n}].facts[{j}]: needs a statement and a verbatim quote of at least three words; kept unresolved")
        vf = adapt_verify(claims, records)
        for c, v, g in zip(claims, vf.verdicts, gen, strict=True):
            rep.claude_text.setdefault(ref, []).append((c.quote, g, v.status.value))
            rep.counts["quote_verbatim" if v.status is not Status.REJECTED else "quote_rejected"] += 1
            if v.status is Status.FACT:
                rep.quoted.setdefault(ref, []).append(c.quote)
            else:
                rep.held.append((ref, c.quote, v.status.value, "; ".join(v.reasons)))
        rep.verdicts[ref] = vf
        for v in vf.verdicts:
            rep.counts[f"fact_{v.status.value}"] += 1
            if v.status is not Status.FACT:
                rep.unresolved.append(f"{v.claim.field}: fact {v.status.value}: {'; '.join(v.reasons)[:120]}")
        for key in ("context",):
            if it.get(key):
                rep.stage_items.append(StageItem(Kind.INTERPRETATION, f"items[{n}].{key}", str(it[key]), (ref,)))
    for ref in refs - seen:
        if ref not in {a.get("item_ref") for a in result.get("abstained") or [] if isinstance(a, dict)}:
            rep.counts["items_not_returned"] += 1
    index = EvidenceIndex.build(rep.verdicts)
    rep.stage_items = [_regate(index, s) for s in rep.stage_items]
    _typed(rep, index, refs, "risks", "statement", Kind.HYPOTHESIS, result)
    for n, j in enumerate(result.get("judgements") or []):
        if not isinstance(j, dict) or not j.get("assessment"):
            rep.unresolved.append(f"judgements[{n}]: malformed, kept unresolved")
            continue
        if j.get("confidence") not in CONFIDENCE:
            rep.errors.append(f"judgements[{n}]: confidence must be low, medium or high")
        rep.stage_items.append(_item(index, Kind.JUDGEMENT, f"judgements[{n}].assessment", j["assessment"], _clean(j.get("basis"), refs, rep, f"judgements[{n}]")))
        for name in ("key_assumption", "what_would_change"):
            if j.get(name):
                rep.stage_items.append(_item(index, Kind.HYPOTHESIS, f"judgements[{n}].{name}", j[name], j.get("basis")))
    for n, c in enumerate(result.get("connections") or []):
        if not isinstance(c, dict) or not c.get("statement") or c.get("link") not in LINKS:
            rep.unresolved.append(f"connections[{n}]: malformed or unknown link type, kept unresolved")
            continue
        rep.stage_items.append(_item(index, Kind.INTERPRETATION, f"connections[{n}]", c["statement"], _clean(c.get("items"), refs, rep, f"connections[{n}]")))
    for n, w in enumerate(result.get("watch") or []):
        if not isinstance(w, dict) or not w.get("indicator") or not _DATE.fullmatch(str(w.get("by", ""))):
            rep.unresolved.append(f"watch[{n}]: needs an indicator and a YYYY-MM-DD date, kept unresolved")
            continue
        rep.stage_items.append(_item(index, Kind.HYPOTHESIS, f"watch[{n}]", f"{w['indicator']} by {w['by']}", _clean(w.get("basis"), refs, rep, f"watch[{n}]")))
    for n, g in enumerate(result.get("gaps") or []):
        rep.stage_items.append(_item(index, Kind.HYPOTHESIS, f"gaps[{n}]", g))
    syn = result.get("synthesis")
    if isinstance(syn, dict):
        if syn.get("summary"):
            rep.stage_items.append(_item(index, Kind.INTERPRETATION, "synthesis.summary", syn["summary"], _clean(syn.get("basis"), refs, rep, "synthesis")))
        for n, t in enumerate(syn.get("threads") or []):
            if isinstance(t, dict) and t.get("statement"):
                rep.stage_items.append(_item(index, Kind.INTERPRETATION, f"synthesis.threads[{n}]", t["statement"], _clean(t.get("basis"), refs, rep, f"synthesis.threads[{n}]")))
        for n, c in enumerate(syn.get("judgement_changes") or []):
            if isinstance(c, dict) and c.get("change") in CHANGES and c.get("reason"):
                rep.stage_items.append(_item(index, Kind.JUDGEMENT, f"synthesis.judgement_changes[{n}]", f"{c.get('judgement', '')}: {c['change']}: {c['reason']}", _clean(c.get("basis"), refs, rep, f"synthesis.judgement_changes[{n}]")))
            else:
                rep.unresolved.append(f"synthesis.judgement_changes[{n}]: malformed, kept unresolved")
    elif syn is not None:
        rep.unresolved.append("synthesis: not an object, kept unresolved")
    for it in rep.stage_items:
        rep.counts["stage_items"] += 1
        rep.counts["cite_verified_evidence" if it.cites_verified_evidence else "cite_no_verified_evidence"] += 1
        rep.counts["facts_among_stage_items"] += it.kind is Kind.FACT
    return rep


def adapt_verify(claims: list[Claim], records: dict[str, Record]) -> VerifiedFinding:
    return VerifiedFinding([verify(c, list(records.values())) for c in claims])


def _clean(basis: object, refs: set[str], rep: Report, where: str) -> tuple[str, ...]:
    ids = _ids(basis)
    refs = refs | set(rep.discovered)
    bad = [b for b in ids if b not in refs]
    if bad:
        rep.errors.append(f"{where}: basis cites item_refs not in the batch: {', '.join(bad[:3])}")
    return tuple(b for b in ids if b in refs)


def _regate(index: EvidenceIndex, s: StageItem) -> StageItem:
    return _item(index, s.kind, s.field, s.text, s.basis)


def _typed(rep: Report, index: EvidenceIndex, refs: set[str], key: str, text_key: str, kind: Kind, result: dict) -> None:
    for n, r in enumerate(result.get(key) or []):
        if isinstance(r, dict) and r.get(text_key):
            rep.stage_items.append(_item(index, kind, f"{key}[{n}]", r[text_key], _clean(r.get("basis"), refs, rep, f"{key}[{n}]")))
        else:
            rep.unresolved.append(f"{key}[{n}]: malformed, kept unresolved")


def render_candidate(rep: Report, manifest: dict, items: dict[str, dict], result: dict, links: bool = True) -> str:
    """Candidate edition text from a validated batch. Evidence shown is verified source text; generated statements are labelled by kind and never
    presented as evidence. Items and judgements that cite no verified evidence are set apart, not blended into the body. Local use only."""
    meta = {i["item_ref"]: i for i in manifest["items"]}

    def src(ref: str) -> str:
        m = meta.get(ref, {})
        link = items.get(ref, {}).get("link") if links else None
        return f"{m.get('source', '')}, {m.get('published', '')}".strip(", ") + (f", {link}" if link else "")

    def one(b: str) -> str:
        if b in rep.discovered:
            return f"{b} (CLAUDE-DISCOVERED, {rep.discovered[b].get('source', '')}; not verified by TJRHQ)"
        return f"{b} ({src(b)})"

    def cites(it: StageItem) -> str:
        return ", ".join(one(b) for b in it.basis) or "no item cited"

    def strong(it: StageItem) -> bool:
        """Verified item evidence, with any further basis limited to labelled Claude-discovered sources."""
        own = [b for b in it.basis if b not in rep.discovered]
        return bool(own) and all(b in rep.quoted or b in rep.discovered for b in own)
    out = [f"# CANDIDATE EDITION: Claude-assisted, NOT the published edition (batch {manifest['batch_id']})",
           "Generated assessments are labelled. Evidence lines are verified source text. The normal deterministic edition is the fallback and is unchanged.", ""]
    judg_all = [s for s in rep.stage_items if s.kind is Kind.JUDGEMENT and s.field.startswith("judgements[") and s.field.endswith(".assessment")]
    meta_re = re.compile(r"\b(this product|this collection|this run|the batch is|coverage (?:of|on))\b", re.IGNORECASE)          # remarks about the product itself are coverage gaps, not judgements about the world
    judg = [j for j in judg_all if not meta_re.search(j.text)]
    coverage = [j for j in judg_all if meta_re.search(j.text)]
    out.append("## What matters most (generated judgements whose cited items each carry a verbatim source quote)")
    backed = [j for j in judg if strong(j)]
    out += [f"- JUDGEMENT: {j.text}\n  Basis: {cites(j)}" for j in backed] or ["- None of this batch's judgements has quote-backed basis; none is promoted."]
    out += ["", "## Developments (source quotes verified present in the item, then generated context)"]
    rows = []
    for n, it in enumerate(result.get("items") or []):
        if isinstance(it, dict) and it.get("item_ref") in rep.verdicts and isinstance(it.get("relevance"), int):
            rows.append((-it["relevance"], n, it))
    for _, n, it in sorted(rows):
        if it["relevance"] < 2:
            continue
        ref = it["item_ref"]
        out.append(f"### {ref} (relevance {it['relevance']}; {src(ref)})")
        out += [f'- VERIFIED SOURCE QUOTE (accepted by the evidence gate): "{q}"' for q in rep.quoted.get(ref, [])] or ["- No quote from this item was accepted by the evidence gate."]
        out += [f"- GENERATED RESTATEMENT (Claude's wording, not verified): {g}" for _, g, _st in rep.claude_text.get(ref, [])]
        ctx = next((s for s in rep.stage_items if s.field == f"items[{n}].context"), None)
        if ctx:
            out.append(f"- INTERPRETATION: {ctx.text}")
    for title, key, kind in (("Connections across items", "connections", "INTERPRETATION"), ("Emerging and systemic risks", "risks", "HYPOTHESIS"),
                             ("Forward indicators", "watch", "HYPOTHESIS"), ("Cumulative synthesis", "synthesis", "INTERPRETATION")):
        sel = [s for s in rep.stage_items if s.field.startswith(key)]
        if sel:
            out += ["", f"## {title}"]
            out += [f"- {kind}: {s.text}\n  Basis: {cites(s)}{'' if strong(s) else '  [basis not verified: treat as unverified]'}" for s in sel]
    weak = [j for j in judg if not strong(j)]
    if weak:
        out += ["", "## Assessments without verified evidence (not promoted)"] + [f"- {j.text}  Basis: {cites(j)}" for j in weak]
    if rep.discovered:
        out += ["", "## Claude-discovered evidence (outside the supplied batch; sources cited, NOT verified by TJRHQ)"]
        out += [f"- {k}: {d.get('statement')}  [{d.get('source')}, {d.get('published', '')}; {d.get('link')}; quote: \"{d.get('quote', '')}\"; gap: {d.get('gap', '')}]" for k, d in rep.discovered.items()]
    gaps = [s for s in rep.stage_items if s.field.startswith("gaps")]
    out += ["", "## Intelligence gaps and abstentions"] + [f"- {g.text}" for g in gaps]
    out += [f"- PRODUCT COVERAGE (moved from judgements): {j.text}" for j in coverage]
    out += [f"- Abstained on {a.get('item_ref')}: {a.get('reason')}" for a in result.get("abstained") or [] if isinstance(a, dict)]
    c = rep.counts
    offered = c["fact_fact"] + c["fact_unverified"] + c["fact_rejected"]
    method = (f"Items in batch {len(manifest['items'])}; evidence quotations offered {offered}. Each verbatim quotation was put to the frozen evidence gate as the claim: "
              f"accepted {c['fact_fact']}, held unverified {c['fact_unverified']}, rejected {c['fact_rejected']}. Claude's own wording is shown separately as generated "
              "restatement and is never promoted to verified status because its quotation passes. Context, connections, risks, judgements, watch items and the synthesis are "
              "generated and labelled by kind. Semantic verification (L3) has not been run. Human review is required before any use.")
    held = [h for h in rep.held]
    if held:
        out += ["", "## Held and rejected evidence (not in the body above; reasons from the gate)"]
        out += [f'- {ref} ({src(ref)}): {st.upper()}: "{q}" Reason: {why}' for ref, q, st, why in held]
    out += ["", "## Provenance and method", method]
    return "\n".join(out) + "\n"
