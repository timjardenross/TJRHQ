"""Editorial edition (ed-1): one coherent executive briefing written by the provider, checked and rendered locally. Pure: no I/O, no network.

The briefing prose is generated. This module does not make it evidence. It reuses the batch intake (frozen evidence gate on every verbatim quotation), then checks the
briefing itself: structure, paragraph kinds, that every pointer resolves, that a paragraph labelled FACT rests on at least one gate-accepted quotation, and that item
identifiers have not leaked into the prose. Paragraphs that fail a check are kept and visibly marked, never silently promoted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .batch import Report, validate_result
from .model import Record

KINDS = ("FACT", "INTERPRETATION", "HYPOTHESIS", "JUDGEMENT")
SECTIONS = ("Bottom line", "The picture", "Connections and systemic risk", "Judgements", "Forward look", "What we could not see")
_ID_LEAK = re.compile(r"\b[A-Z]{1,2}\d{3,4}\b|\bitem_ref\b|\bd\d\b|\b[JWT]-[A-Z]\d+\b")
_PRIOR = re.compile(r"[JWT]-[A-Za-z0-9]+")


@dataclass
class Para:
    section: str
    text: str
    kind: str
    basis: tuple[str, ...]
    flag: str = ""                                   # "", "unverified fact", "no basis", "unknown basis"


@dataclass
class Edition:
    report: Report
    headline: str = ""
    standfirst: str = ""
    paras: list[Para] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    id_leaks: int = 0
    words: int = 0


def validate_edition(result: object, manifest: dict, records: dict[str, Record]) -> Edition:
    rep = validate_result(result, manifest, records)
    ed = Edition(rep)
    rep.unresolved = [u for u in rep.unresolved if not u.startswith(("unrecognised field kept unresolved: briefing", "unrecognised field kept unresolved: edition"))]
    if rep.blocking or not isinstance(result, dict):
        return ed
    b = result.get("briefing")
    if not isinstance(b, dict):
        ed.problems.append("no briefing object in the reply")
        return ed
    ed.headline, ed.standfirst = str(b.get("headline") or ""), str(b.get("standfirst") or "")
    if not ed.headline:
        ed.problems.append("briefing has no headline")
    known = {i["item_ref"] for i in manifest["items"]} | set(rep.discovered) | set(manifest.get("prior_ids") or [])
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
            flag = ""
            if kind not in KINDS:
                ed.problems.append(f"paragraph kind {p.get('kind')!r} not recognised; treated as INTERPRETATION")
                kind = "INTERPRETATION"
            if not basis:
                flag = "no basis"
            elif [x for x in basis if x not in known]:
                flag = "unknown basis"
            own = [x for x in basis if x in {i["item_ref"] for i in manifest["items"]}]
            if kind == "FACT" and not any(x in rep.quoted for x in own):
                flag = flag or "unverified fact"
            ed.paras.append(Para(str(s["heading"]), str(p["text"]).strip(), kind, basis, flag))
    missing = [h for h in SECTIONS if h not in heads]
    if missing:
        ed.problems.append("sections missing: " + ", ".join(missing))
    ed.id_leaks = sum(len(_ID_LEAK.findall(p.text)) for p in ed.paras) + len(_ID_LEAK.findall(ed.headline + " " + ed.standfirst))
    ed.words = sum(len(p.text.split()) for p in ed.paras) + len((ed.headline + " " + ed.standfirst).split())
    return ed


def render_edition(ed: Edition, manifest: dict, items: dict[str, dict], result: dict, links: bool = False, title: str = "TJRHQ Priority Daily Brief") -> str:
    """One reading edition. Generated narrative with small markers; verified evidence, discovered sources and the validation record sit after a rule."""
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
        tag = {"JUDGEMENT": "judgement", "HYPOTHESIS": "possibility"}.get(p.kind, "")
        tag = "; ".join(x for x in (tag, p.flag) if x)
        return (f" [{', '.join(bits)}]" if bits else "") + (f" ({tag})" if tag else "")
    edition = str(result.get("edition") or "").capitalize()
    intro = (f"*Batch {manifest['batch_id']}. Candidate for human review, not the published edition; the deterministic edition remains the fallback. The text is generated "
             "from the evidence listed at the end. Numbers in brackets point to that evidence (a star: no quotation accepted by the evidence gate); d-numbers are sources found by "
             "Claude and not verified by TJRHQ.*")
    out = [f"# {title}{(': ' + edition) if edition else ''}: CANDIDATE (Claude-written)", "", intro, "", f"## {ed.headline}", "", ed.standfirst, ""]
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
        out += [f'  - "{q}"' for q in rep.quoted.get(ref, [])] or ["  - no quotation from this item was accepted"]
    if rep.discovered:
        out += ["", "### Sources found by Claude (outside the batch; not verified by TJRHQ)", ""]
        out += [f"- {k}: {d.get('source')}, {d.get('published') or 'undated'}{(' ' + str(d.get('link'))) if links else ''}: {d.get('statement')}" for k, d in rep.discovered.items()]
    if rep.held:
        out += ["", "### Held or rejected evidence", ""] + [f'- {st.upper()}: "{q}" Reason: {why}' for _, q, st, why in rep.held]
    flagged = [p for p in ed.paras if p.flag]
    c = rep.counts
    out += ["", "### Validation record", "",
            f"Quotations put to the gate: accepted {c['fact_fact']}, held {c['fact_unverified']}, rejected {c['fact_rejected']}. Paragraphs {len(ed.paras)}, words {ed.words}; "
            f"flagged paragraphs {len(flagged)} ({', '.join(sorted({p.flag for p in flagged})) or 'none'}); identifier leaks in prose {ed.id_leaks}; structural problems {len(ed.problems)}"
            + (": " + "; ".join(ed.problems) if ed.problems else "") + f"; intake errors {len(rep.errors)}. Semantic verification (L3) has not been run."]
    out += [f"UNKNOWN PRIOR ID: {e}" for e in rep.errors if "prior_id" in e]
    return "\n".join(out) + "\n"
