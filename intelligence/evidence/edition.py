"""Editorial edition (ed-2): one coherent executive briefing written by the provider, checked and rendered locally. Pure: no I/O, no network.

The briefing prose is generated. This module does not make it evidence and its checks are structural and evidence-integrity checks, NOT semantic verification. It reuses
the batch intake (frozen evidence gate on every verbatim quotation) and then applies the integrity rules the Captain endorsed on 10 Dec:

R1  a conflict between evidence sources stays "unresolved": declared conflicts hold every prior item they name.
R2  an unverified or undated discovered source cannot change an accepted judgement, indicator or thread status; a status change needs gate-accepted item evidence.
R3  only reviewed and accepted intelligence enters the cumulative prior: this module produces the eligibility record, the reviewer gate lives in the roll-prior command.
R4  discoveries stay visible as labelled research leads, never as facts.

Calibration: paragraphs carry one of four kinds (established fact, supported judgement, plausible hypothesis, open question). A FACT needs a gate-accepted quotation, a
JUDGEMENT needs two independent accepted sources, the named strategic inferences need three, otherwise the paragraph is kept but visibly downgraded. Held evidence never
counts as support. Nothing here edits the generated text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .batch import Report, validate_result
from .model import Record

KINDS = ("FACT", "INTERPRETATION", "HYPOTHESIS", "JUDGEMENT", "INVESTIGATION")
SECTIONS = ("Bottom line", "The picture", "Connections and systemic risk", "Judgements", "Forward look", "What we could not see")
_ID_LEAK = re.compile(r"\b[A-Z]{1,2}\d{3,4}\b|\bitem_ref\b|\bd\d\b|\b[JWT]-[A-Z]\d+\b")
_PRIOR = re.compile(r"[JWT]-[A-Za-z0-9]+")
_COVERAGE = re.compile(r"this product|this collection|coverage of", re.IGNORECASE)
MIN_SOURCES_JUDGEMENT = 2
MIN_SOURCES_STRONG = 3
HELD = "unresolved"
CHANGING = {"judgement": {"strengthened", "weakened", "superseded"}, "indicator": {"occurred", "not_occurred", "changed", "superseded"}, "thread": {"changed", "resolved"}}
# Inferences the Captain named on 10 Dec as requiring stronger evidence before becoming established conclusions. Lexical patterns are a reviewer aid, not understanding.
_STRONG = {
    "exhaustion of incident-response capacity": re.compile(
        r"(incident[- ]response|responders?|response capacity).{0,80}(exhaust|overwhelm|stretch|deplet|saturat)|(exhaust|overwhelm|stretch|deplet|saturat)\w*.{0,80}(incident[- ]response|responders?|response capacity)", re.IGNORECASE),
    "one vendor as the dominant systemic exposure": re.compile(r"microsoft.{0,100}(dominant|single largest|most exposed|primary|concentrat)|(dominant|single largest|concentrat)\w*.{0,100}microsoft", re.IGNORECASE),
    "offensive AI shortening exploitation timelines": re.compile(
        r"(offensive|\bAI\b|artificial intelligence).{0,100}(shorten|compress|accelerat|faster).{0,60}(exploit|time ?line|window)|(shorten|compress|accelerat)\w*.{0,60}(exploit\w*|time ?lines?).{0,100}\bAI\b", re.IGNORECASE),
    "operational grid dependence on batteries": re.compile(r"(grid|network|operator|operations?).{0,80}(depend|relian|rely|relies).{0,60}batter|batter\w+.{0,80}(depend|relian).{0,60}(grid|network|operations?)", re.IGNORECASE),
}


@dataclass
class Para:
    section: str
    text: str
    kind: str                                        # effective kind after calibration
    basis: tuple[str, ...]
    flag: str = ""                                   # semicolon-joined visible reasons
    declared: str = ""                               # what the generator labelled it


@dataclass
class Change:
    area: str                                        # judgement | indicator | thread
    prior_id: str
    declared: str
    effective: str
    reason: str = ""


@dataclass
class Edition:
    report: Report
    headline: str = ""
    standfirst: str = ""
    paras: list[Para] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    id_leaks: int = 0
    words: int = 0
    changes: list[Change] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    leads: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # integrity notes that are not structural problems
    operational: tuple[int, int] = (0, 0)            # (supplied, represented)

    def held_changes(self) -> list[Change]:
        return [c for c in self.changes if c.effective != c.declared]

    def integrity(self, batch_id: str) -> dict:
        return {"batch_id": batch_id, "changes": [vars(c) for c in self.changes], "effective": {c.prior_id: c.effective for c in self.changes},
                "conflicts": [{"id": c["id"], "prior_ids": c["prior_ids"]} for c in self.conflicts], "candidates": self.candidates,
                "leads": [{"id": d["id"], "dated": d["dated"]} for d in self.leads],
                "downgraded_paragraphs": sum(p.kind != p.declared for p in self.paras), "operational": {"supplied": self.operational[0], "represented": self.operational[1]},
                "note": "structural and evidence-integrity checks only; not semantic verification"}


def _support(basis, rep: Report, src: dict[str, str]) -> tuple[list[str], list[str], set[str]]:
    acc = [b for b in basis if b in rep.quoted]
    held = [b for b in basis if b in rep.verdicts and b not in rep.quoted]
    return acc, held, {src.get(b, b) for b in acc}


def _strong(text: str) -> str:
    return next((name for name, rx in _STRONG.items() if rx.search(text)), "")


def _calibrate(kind: str, text: str, basis: tuple[str, ...], rep: Report, src: dict[str, str], flags: list[str]) -> str:
    acc, held, srcs = _support(basis, rep, src)
    if held:
        flags.append("cites held evidence")
    if kind == "FACT" and not acc:
        flags.append("unverified fact")
        return "INVESTIGATION"
    if kind == "JUDGEMENT" and len(srcs) < MIN_SOURCES_JUDGEMENT:
        flags.append(f"downgraded from judgement: {len(srcs)} independent accepted source(s), two needed")
        kind = "HYPOTHESIS"
    strong = _strong(text)
    if strong and kind in ("FACT", "JUDGEMENT", "INTERPRETATION") and len(srcs) < MIN_SOURCES_STRONG:
        flags.append(f"downgraded: {strong} is a strategic claim needing {MIN_SOURCES_STRONG} independent accepted sources, has {len(srcs)}")
        kind = "HYPOTHESIS"
    return kind


def _conflicts(result: dict, rep: Report, known: set[str], prior: set[str], ed: Edition) -> None:
    for n, c in enumerate(result.get("conflicts") or []):
        if not isinstance(c, dict):
            ed.problems.append(f"conflicts[{n}] is not an object")
            continue
        sides = [s for s in c.get("sides") or [] if isinstance(s, dict) and str(s.get("claim") or "").strip()]
        pids = [x for x in c.get("prior_ids") or [] if isinstance(x, str)]
        if len(sides) < 2:
            ed.problems.append(f"conflicts[{n}]: needs at least two sides; kept visible")
        if not str(c.get("verify") or "").strip():
            ed.problems.append(f"conflicts[{n}]: no verification step given")
        if [p for p in pids if p not in prior]:
            ed.problems.append(f"conflicts[{n}]: unknown prior id")
        if [b for s in sides for b in s.get("basis") or [] if b not in known]:
            ed.problems.append(f"conflicts[{n}]: unknown basis")
        ed.conflicts.append({"id": str(c.get("id") or f"c{n + 1}"), "statement": str(c.get("statement") or ""), "sides": sides, "verify": str(c.get("verify") or ""),
                             "prior_ids": [p for p in pids if p in prior]})


def _status_changes(result: dict, rep: Report, src: dict[str, str], ed: Edition) -> None:
    syn = result.get("synthesis") if isinstance(result.get("synthesis"), dict) else {}
    rows = [("judgement", c.get("prior_id"), c.get("change"), c.get("basis")) for c in syn.get("judgement_changes") or [] if isinstance(c, dict)]
    rows += [("indicator", u.get("prior_id"), u.get("status"), u.get("basis")) for u in result.get("indicator_updates") or [] if isinstance(u, dict)]
    rows += [("thread", t.get("id"), t.get("status"), t.get("basis")) for t in syn.get("threads") or [] if isinstance(t, dict)]
    in_conflict = {p for c in ed.conflicts for p in c["prior_ids"]}
    for area, pid, status, basis in rows:
        if not (isinstance(pid, str) and _PRIOR.fullmatch(pid)):
            continue
        basis = [b for b in (basis or []) if isinstance(b, str)]
        declared = str(status or "").lower()
        eff, why = declared, ""
        if declared in CHANGING[area]:
            acc, held, srcs = _support(basis, rep, src)
            disc = [b for b in basis if b in rep.discovered]
            if pid in in_conflict:
                eff, why = HELD, "declared conflict between sources: reconcile before changing status"
            elif not acc:
                eff, why = HELD, "no gate-accepted quotation in the basis" + (" (held evidence only)" if held else (" (discovered sources only)" if disc else ""))
            elif disc and len(srcs) < 2:
                eff, why = HELD, "unverified discovery beside fewer than two independent accepted sources"
        ed.changes.append(Change(area, pid, declared, eff, why))


def _candidates(result: dict, rep: Report, src: dict[str, str], ed: Edition) -> None:
    def add(kind: str, fld: str, text: str, basis, need: int) -> None:
        acc, _held, srcs = _support([b for b in basis or [] if isinstance(b, str)], rep, src)
        why = ""
        if _COVERAGE.search(text):
            why = "product or coverage remark, belongs in gaps"
        elif len(srcs) < need:
            why = f"{len(srcs)} independent accepted source(s), {need} needed"
        elif (strong := _strong(text)) and len(srcs) < MIN_SOURCES_STRONG:
            why = f"strategic claim ({strong}) needs {MIN_SOURCES_STRONG} sources"
        ed.candidates.append({"field": fld, "kind": kind, "eligible": not why, "reason": why, "accepted_items": len(acc)})
    for n, j in enumerate(result.get("judgements") or []):
        if isinstance(j, dict) and j.get("assessment"):
            add("J", f"judgements[{n}].assessment", str(j["assessment"]), j.get("basis"), MIN_SOURCES_JUDGEMENT)
    for n, w in enumerate(result.get("watch") or []):
        if isinstance(w, dict) and w.get("indicator"):
            add("W", f"watch[{n}]", f"{w['indicator']} by {w.get('by', '')}", w.get("basis"), 1)
    syn = result.get("synthesis") if isinstance(result.get("synthesis"), dict) else {}
    for n, t in enumerate(syn.get("threads") or []):
        if isinstance(t, dict) and str(t.get("status") or "").lower() == "new" and t.get("statement"):
            add("T", f"synthesis.threads[{n}]", str(t["statement"]), t.get("basis"), 1)


def validate_edition(result: object, manifest: dict, records: dict[str, Record]) -> Edition:
    rep = validate_result(result, manifest, records)
    ed = Edition(rep)
    rep.unresolved = [u for u in rep.unresolved if not u.startswith(("unrecognised field kept unresolved: briefing", "unrecognised field kept unresolved: edition",
                                                                      "unrecognised field kept unresolved: conflicts"))]
    if rep.blocking or not isinstance(result, dict):
        return ed
    b = result.get("briefing")
    if not isinstance(b, dict):
        ed.problems.append("no briefing object in the reply")
        return ed
    ed.headline, ed.standfirst = str(b.get("headline") or ""), str(b.get("standfirst") or "")
    if not ed.headline:
        ed.problems.append("briefing has no headline")
    src = {str(i["item_ref"]): str(i.get("source") or "") for i in manifest["items"]}
    prior = set(manifest.get("prior_ids") or [])
    known = set(src) | set(rep.discovered) | prior | {"vm"}                    # "vm" = TJRHQ's own operating data supplied as context; counts as no evidence
    heads = []
    for s in b.get("sections") or []:
        if not (isinstance(s, dict) and s.get("heading") and isinstance(s.get("paragraphs"), list)):
            ed.problems.append("malformed section kept out of the briefing")
            continue
        heads.append(str(s["heading"]))
        for p in s["paragraphs"]:
            if not (isinstance(p, dict) and str(p.get("text") or "").strip()):
                ed.problems.append(f"empty or malformed paragraph in {s['heading']}")
                continue
            kind = str(p.get("kind") or "").upper()
            basis = tuple(str(x) for x in (p.get("basis") or []) if isinstance(x, str))
            flags: list[str] = []
            if kind not in KINDS:
                ed.problems.append(f"paragraph kind {p.get('kind')!r} not recognised; treated as INTERPRETATION")
                kind = "INTERPRETATION"
            if not basis:
                flags.append("no basis")
            elif [x for x in basis if x not in known]:
                flags.append("unknown basis")
            text = str(p["text"]).strip()
            eff = _calibrate(kind, text, basis, rep, src, flags)
            ed.paras.append(Para(str(s["heading"]), text, eff, basis, "; ".join(flags), kind))
    missing = [h for h in SECTIONS if h not in heads]
    if missing:
        ed.problems.append("sections missing: " + ", ".join(missing))
    _conflicts(result, rep, known, prior, ed)
    _status_changes(result, rep, src, ed)
    _candidates(result, rep, src, ed)
    ed.leads = [{"id": k, "dated": bool(d.get("published")), "source": d.get("source")} for k, d in rep.discovered.items()]
    ex = result.get("executive") if isinstance(result.get("executive"), dict) else {}
    head_basis = [x for x in ex.get("basis") or [] if isinstance(x, str)]
    _acc, _held, srcs = _support(head_basis, rep, src)
    if len(srcs) < 2:
        ed.notes.append(f"headline rests on {len(srcs)} independent accepted source(s): check it does not state more than that supports")
    if (strong := _strong(ed.headline + " " + ed.standfirst + " " + str(ex.get("headline") or ""))) and len(srcs) < MIN_SOURCES_STRONG:
        ed.notes.append(f"headline or standfirst states a strategic claim ({strong}) above its basis ({len(srcs)} of {MIN_SOURCES_STRONG} independent sources)")
    ops = [r for r in manifest.get("operational_refs") or [] if r in src]
    shown = {x for p in ed.paras for x in p.basis if x in ops and x in rep.quoted}
    ed.operational = (len(ops), len(shown))
    if ops and not shown:
        ed.problems.append(f"{len(ops)} rights-cleared operational item(s) supplied but none represented in the briefing")
    ed.id_leaks = sum(len(_ID_LEAK.findall(p.text)) for p in ed.paras) + len(_ID_LEAK.findall(ed.headline + " " + ed.standfirst))
    ed.words = sum(len(p.text.split()) for p in ed.paras) + len((ed.headline + " " + ed.standfirst).split())
    return ed


_TAGS = {"JUDGEMENT": "judgement", "HYPOTHESIS": "hypothesis", "INVESTIGATION": "open question"}


def render_edition(ed: Edition, manifest: dict, items: dict[str, dict], result: dict, links: bool = False, title: str = "TJRHQ Priority Daily Brief") -> str:
    """One reading edition. Generated narrative with small markers; verified evidence, leads, integrity holds and the validation record sit after a rule."""
    rep, num = ed.report, {}
    meta = {i["item_ref"]: i for i in manifest["items"]}

    def mark(p: Para) -> str:
        bits = []
        for b in p.basis:
            if b in rep.discovered:
                bits.append(b)
            elif b in meta:
                num.setdefault(b, len(num) + 1)
                bits.append(f"{num[b]}" + ("" if b in rep.quoted else "*"))
        tag = "; ".join(x for x in (_TAGS.get(p.kind, ""), p.flag) if x)
        return (f" [{', '.join(bits)}]" if bits else "") + (f" ({tag})" if tag else "")
    edition = str(result.get("edition") or "").capitalize()
    held = ed.held_changes()
    down = sum(p.kind != p.declared for p in ed.paras)
    intro = (f"*Batch {manifest['batch_id']}. Candidate for human review, not the published edition; the deterministic edition remains the fallback. The text is generated "
             "from the evidence listed at the end. Numbers in brackets point to that evidence (a star: no quotation accepted by the evidence gate); d-numbers are research leads "
             "found by Claude and not verified by TJRHQ. Tags show how far the evidence carries a statement: judgement, hypothesis or open question; untagged text is "
             "description or established fact.*")
    banner = []
    if held or ed.conflicts or down:
        notice = (f"> Integrity holds on this edition: {len(held)} status change(s) held as unresolved, {len(ed.conflicts)} open conflict(s), "
                  f"{down} paragraph(s) downgraded. Details after the rule.")
        banner = [notice, ""]
    out = [f"# {title}{(': ' + edition) if edition else ''}: CANDIDATE (Claude-written)", "", intro, ""] + banner + [f"## {ed.headline}", "", ed.standfirst, ""]
    cur = None
    for p in ed.paras:
        if p.section != cur:
            out += [f"### {p.section}", ""]
            cur = p.section
        out += [p.text + mark(p), ""]
    out += ["---", "## Evidence and validation", "", "### Verified source quotations (accepted by the frozen evidence gate)", ""]
    for ref, k in sorted(num.items(), key=lambda kv: kv[1]):
        m = meta.get(ref, {})
        link = f" {items.get(ref, {}).get('link')}" if links and items.get(ref, {}).get("link") else ""
        out.append(f"[{k}] {m.get('source', '')}, {m.get('published', '')}{link}")
        out += [f'  - "{q}"' for q in rep.quoted.get(ref, [])] or ["  - no quotation from this item was accepted" + (" (a quotation was held by the gate)" if ref in rep.verdicts else "")]
    if ed.conflicts:
        out += ["", "### Open conflicts (unresolved pending verification; no earlier assessment is superseded by them)", ""]
        for c in ed.conflicts:
            out.append(f"- {c['id']}: {c['statement']} Would verify: {c['verify']}" + (f" Holds: {', '.join(c['prior_ids'])}." if c["prior_ids"] else ""))
    if held:
        out += ["", "### Status changes held as unresolved", ""] + [f"- {c.prior_id} ({c.area}): generator said {c.declared}; held: {c.reason}" for c in held]
    if rep.discovered:
        out += ["", "### Research leads found by Claude (outside the batch; not verified by TJRHQ; not evidence)", ""]
        out += [f"- {k}: {d.get('source')}, {d.get('published') or 'undated'}{(' ' + str(d.get('link'))) if links else ''}: {d.get('statement')}" for k, d in rep.discovered.items()]
    if rep.held:
        out += ["", "### Held or rejected evidence (never counted as support)", ""] + [f'- {st.upper()}: "{q}" Reason: {why}' for _, q, st, why in rep.held]
    flagged = [p for p in ed.paras if p.flag]
    c = rep.counts
    out += ["", "### Validation record", "",
            f"Quotations put to the gate: accepted {c['fact_fact']}, held {c['fact_unverified']}, rejected {c['fact_rejected']}. Paragraphs {len(ed.paras)}, words {ed.words}; "
            f"flagged paragraphs {len(flagged)}; downgraded {down}; identifier leaks in prose {ed.id_leaks}; structural problems {len(ed.problems)}"
            + (": " + "; ".join(ed.problems) if ed.problems else "") + f"; intake errors {len(rep.errors)}. Operational items represented {ed.operational[1]} of {ed.operational[0]}."]
    out += ["Integrity notes: " + "; ".join(ed.notes)] if ed.notes else []
    out += ["These are structural and evidence-integrity checks, not semantic verification: semantic verification (L3) has not been run and a human reviewer reads the prose."]
    out += [f"UNKNOWN PRIOR ID: {e}" for e in rep.errors if "prior_id" in e]
    return "\n".join(out) + "\n"
