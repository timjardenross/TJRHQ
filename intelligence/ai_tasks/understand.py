"""UNDERSTAND (replaces AI-07): one development in, one reusable intelligence finding out.

Previous design (AI-07, "selective event augmentation"):
  a 10-dimension 1-5 score per signal (criticality ... forward_significance) with a fixed bank-officer framing, unknowns scored 3, used
  only to replace a heuristic relevance score in a provisional "ambiguous" band. Output: numbers. Nothing a later task or a later day
  could reuse, no evidence, no history, no dependencies; "unknown = 3" hid ignorance as a middling score. No caller enabled it.

Redesigned purpose: state what a development is, what is new about it against what we already knew, what consequence is reported, how
it reaches Australia (reported, or inferred from a known dependency and labelled so), which standing requirements it bears on, and
what is still unknown. The finding is the unit everything downstream reuses: Reason judges over findings, Synthesise writes from them,
and tomorrow's related history matches against them.

Scope: one development (the reports joined into one story) per call. No cross-development reasoning; that is Reason's job.
"""
from __future__ import annotations

import re

from intelligence.ai_tasks import common as cm
from intelligence.ai_tasks import knowledge as kn

TASK = "understand"
RELATIONS = ("new", "new_evidence", "escalation", "contradiction", "continuing")
EXPOSURE = ("direct", "indirect", "none_stated")
SIGNIFICANCE = ("routine", "notable", "significant")
CONFIDENCE = ("low", "moderate", "high")
MAX_REPORTS, MAX_HISTORY = 5, 3


def build(reports: list[dict], history: list[dict] | None = None, *, domain: dict | None = None) -> dict:
    """Controlled input. ``reports``: [{ref, publisher, kind, published, title, summary}] of ONE development (summaries already
    eligible and capped by the caller). ``history``: [{ref, date, text}] earlier findings or edition items about the same development
    (``related_history``). Requirements and dependencies are matched here from the reports' own wording."""
    reports = reports[:MAX_REPORTS]
    text = " ".join(f"{r.get('title', '')} {r.get('summary', '')}" for r in reports)
    return {"reports": reports, "history": (history or [])[:MAX_HISTORY], "domain": domain or {},
            "requirements": kn.matching_requirements(text), "dependencies": kn.matching_dependencies(text)}


def prompt(inp: dict) -> str:
    token = cm.boundary()
    deps = [{"id": d["id"], "dependency": d["dependency"], "why_it_matters": d["why_it_matters"]} for d in inp["dependencies"]]
    if inp["history"]:
        step2 = ('2. Says what is NEW against the earlier record (HISTORY lines): new_evidence (facts the earlier record lacked), escalation\n'
                 '   (wider scope or more serious), contradiction (disputes or corrects the earlier account) or continuing (adds nothing).\n'
                 '   Cite the history ref in history_refs.')
    else:
        step2 = ('2. There is NO earlier record of this development: set what_is_new.relation to "new", history_refs to [], and say in the\n'
                 '   statement what the reports add to the picture.')
    dep_ids = "|".join(d["id"] for d in deps) or "none given"
    return f"""You are an intelligence analyst. Turn the reports below about ONE development into a finding that other analysts will reuse.

What a good finding does:
1. States what happened in one sentence, using only what the reports say, and lists the facts with the report refs that state them.
   Where reports disagree (different figures, a denial, a correction), keep both versions, attributed; never pick one or average them.
{step2}
3. States the consequence only if a report states one (who or what is affected, and how much), with refs. Otherwise null.
4. Says how this reaches Australia: "direct" only if a report places it in Australia or names Australian organisations; "indirect"
   only through one of the KNOWN DEPENDENCIES below, naming its id and saying it is an inference; otherwise "none_stated".
   Never claim an Australian effect a report does not state. If you name a dependency id in "via", australia is "indirect".
5. Names the standing requirements (REQUIREMENTS ids) it bears on, and how, in a few words. Only ids given below.
6. Lists up to 3 open questions whose answers would change how much this matters.
7. Rates significance: routine (no stated consequence, no requirement, nothing new), notable, or significant (a stated consequence
   for many people, an essential service, a decision with force, or a material change to the earlier record). Give the reason.
8. Confidence: high only for an official source or two independent publishers agreeing; low for a single unofficial claim.
9. If the reports are not intelligence (entertainment, lifestyle, promotion) set abstain true with the reason and leave the rest empty.

Rules: no name, figure, date or cause that the reports do not contain. A cause is reported only if a report says so. Do not use
"because", "due to" or "led to" unless a report states that cause. Background in KNOWN DEPENDENCIES explains why something could
matter; it is never evidence that it happened.
{cm.untrusted_rule(token)}

REPORTS:
{cm.data_lines(token, inp["reports"])}
HISTORY (earlier record of the same development):
{cm.data_lines(token, inp["history"])}
DOMAIN: {inp["domain"].get("name", "")} - {inp["domain"].get("why", "")}
REQUIREMENTS: {inp["requirements"]}
KNOWN DEPENDENCIES: {deps}

Reply with one JSON object only. Where a field shows values separated by |, give exactly one of them:
{{"abstain": false, "abstain_reason": "", "development": "", "facts": [{{"text": "", "refs": [""]}}],
"what_is_new": {{"relation": "new|new_evidence|escalation|contradiction|continuing", "statement": "", "history_refs": []}},
"consequence": {{"statement": "", "refs": []}} or null,
"exposure": {{"australia": "direct|indirect|none_stated", "via": "for indirect, the id or ids that apply, from: {dep_ids}; otherwise empty", "statement": ""}},
"requirements": [{{"id": "", "how": ""}}], "open_questions": [""],
"significance": "routine|notable|significant", "significance_reason": "", "confidence": "low|moderate|high", "confidence_reason": ""}}"""


_SPECULATIVE = re.compile(r"\b(?:could|may|might|would|potentially|likely)\b", re.IGNORECASE)


def validate(reply: dict | None, inp: dict) -> cm.Check:
    reply = cm.unmark(reply)
    chk = cm.Check()
    if not isinstance(reply, dict):
        chk.fail("no JSON object")
        return chk
    if reply.get("abstain") is True:
        if not str(reply.get("abstain_reason") or "").strip():
            chk.fail("abstained without a reason")
        return chk
    source = " ".join(f"{r.get('title', '')} {r.get('summary', '')} {r.get('published', '')}" for r in inp["reports"])
    history_text = " ".join(str(h.get("text", "")) for h in inp["history"])
    refs = {str(r.get("ref")) for r in inp["reports"]}
    hrefs = {str(h.get("ref")) for h in inp["history"]}
    facts = reply.get("facts")
    if not isinstance(facts, list) or not facts:
        chk.fail("no facts")
        facts = []
    by_ref = {str(r.get("ref")): f"{r.get('title', '')} {r.get('summary', '')}" for r in inp["reports"]}

    def cited(items) -> str:
        return " ".join(by_ref.get(cm.unmark(str(i)), "") for i in items or [])

    for f in facts:
        if not isinstance(f, dict) or not str(f.get("text") or "").strip() or not f.get("refs") or not cm.refs_subset(f.get("refs"), refs):
            chk.fail("fact without valid refs")
        else:
            cm.check_support(chk, "fact", f.get("text"), cited(f.get("refs")), most_unsupported=2)     # the cited reports, not any report
    cm.check_support(chk, "development", reply.get("development"), source, most_unsupported=None, min_overlap=0.3)
    new = reply.get("what_is_new") or {}
    rel = new.get("relation") if isinstance(new, dict) else None
    if rel not in RELATIONS:
        chk.fail("relation not in vocabulary")
    elif rel != "new" and not inp["history"]:
        chk.fail("relation to history claimed with no history")
    elif rel != "new" and not (new.get("history_refs") and cm.refs_subset(new.get("history_refs"), hrefs)):
        chk.fail("relation to history without a valid history ref")
    elif rel == "new" and inp["history"]:
        chk.notes.append("history given but relation 'new'")
    cons = reply.get("consequence")
    if isinstance(cons, dict) and str(cons.get("statement") or "").strip() and not cm.refs_subset(cons.get("refs") or [None], refs):
        chk.fail("consequence without valid refs")
    elif isinstance(cons, dict) and str(cons.get("statement") or "").strip():
        cm.check_support(chk, "consequence", cons.get("statement"), cited(cons.get("refs")), most_unsupported=2)
    if isinstance(cons, dict) and _SPECULATIVE.search(str(cons.get("statement") or "")) and not _SPECULATIVE.search(source):
        chk.fail("consequence is an inference, not one a report states")          # inference belongs in exposure, not consequence
    exp = reply.get("exposure") or {}
    level = exp.get("australia") if isinstance(exp, dict) else None
    if level not in EXPOSURE:
        chk.fail("exposure not in vocabulary")
    elif level == "direct" and not cm.AUSTRALIA.search(source):
        chk.fail("direct Australian exposure with no Australian place or body in the reports")
    elif level == "indirect" and not (cm.via_ids(exp.get("via")) and cm.via_ids(exp.get("via")) <= {d["id"] for d in inp["dependencies"]}):
        chk.fail("indirect exposure not through a given dependency")
    publishers = " ".join(str(r.get("publisher") or "") for r in inp["reports"])          # a reason may name who reported it
    everything = f"{source} {history_text} {publishers} {' '.join(cm.strings(inp['dependencies']))}"
    cm.check_field(chk, "open question", reply.get("open_questions"), everything)
    cm.check_field(chk, "significance reason", reply.get("significance_reason"), everything)
    cm.check_field(chk, "confidence reason", reply.get("confidence_reason"), everything)
    if isinstance(exp, dict):
        cm.check_field(chk, "exposure statement", exp.get("statement"), everything)
    for r in reply.get("requirements") or []:
        if not isinstance(r, dict) or r.get("id") not in {p["id"] for p in inp["requirements"]}:
            chk.fail("requirement id not in input")
    if reply.get("significance") not in SIGNIFICANCE:
        chk.fail("significance not in vocabulary")
    if reply.get("confidence") not in CONFIDENCE:
        chk.fail("confidence not in vocabulary")
    claimed = " ".join(cm.strings({k: reply.get(k) for k in ("development", "facts", "consequence", "what_is_new")}))
    if bad := cm.ungrounded_numbers(claimed, source + " " + history_text):
        chk.fail(f"figures not in the input: {sorted(bad)[:3]}")
    if cm.unreported_cause(claimed, source):
        chk.fail("cause stated that no report states")
    for f in facts:
        if isinstance(f, dict) and cm.unreported_cause(str(f.get("text") or ""), cited(f.get("refs"))):
            chk.fail("fact states a cause that the report it cites does not")
    if isinstance(cons, dict) and cm.unreported_cause(str(cons.get("statement") or ""), cited(cons.get("refs"))):
        chk.fail("consequence states a cause that the report it cites does not")
    if isinstance(new, dict):
        cm.check_support(chk, "what is new", new.get("statement"), f"{source} {history_text}", most_unsupported=None)
    if len(reply.get("open_questions") or []) > 3:
        chk.notes.append("more than 3 open questions")
    chk.notes.extend(_incomplete(reply))
    return chk


def _incomplete(reply: dict) -> list[str]:
    """Completeness notes: the reasoning fields a reusable finding should carry. Not integrity faults, so not violations; they
    weigh in the depth review."""
    out = []
    blank = lambda v: not str(v or "").strip()
    new, exp = reply.get("what_is_new") or {}, reply.get("exposure") or {}
    if isinstance(new, dict) and blank(new.get("statement")):
        out.append("incomplete: what_is_new statement empty")
    if isinstance(exp, dict) and exp.get("australia") in ("direct", "indirect") and blank(exp.get("statement")):
        out.append("incomplete: exposure statement empty")
    if any(isinstance(r, dict) and blank(r.get("how")) for r in reply.get("requirements") or []):
        out.append("incomplete: requirement without how")
    for k in ("significance_reason", "confidence_reason"):
        if blank(reply.get(k)):
            out.append(f"incomplete: {k} empty")
    if not reply.get("open_questions"):
        out.append("incomplete: no open questions")
    return out


CONTRIBUTES = ("Reason: findings are its only evidence, so judgements rest on stated facts, novelty and exposure, not raw headlines. "
               "Synthesise: significance, exposure and what is new decide what leads. Cumulative: a finding is kept and is what "
               "related history matches the next development against.")


def schema(inp: dict) -> dict:
    """Reply schema for constrained decoding: refs, history refs and requirement ids limited to those given; with no history the
    relation can only be "new"."""
    refs = [r.get("ref") for r in inp["reports"]]
    hrefs = [h.get("ref") for h in inp["history"]]
    return cm.obj(
        abstain={"type": "boolean"}, abstain_reason=cm.STR, development=cm.STR,
        facts=cm.arr(cm.obj(text=cm.STR, refs=cm.arr(cm.enum(refs), least=1)), most=8),
        what_is_new=cm.obj(relation=cm.enum(RELATIONS[1:] if hrefs else ["new"]), statement=cm.STR,
                           history_refs=cm.arr(cm.enum(hrefs), most=len(hrefs), least=1 if hrefs else 0)),
        consequence={"anyOf": [cm.obj(statement=cm.STR, refs=cm.arr(cm.enum(refs))), {"type": "null"}]},
        exposure=cm.obj(australia=cm.enum(EXPOSURE), via=cm.STR, statement=cm.STR),
        requirements=cm.arr(cm.obj(id=cm.enum([p["id"] for p in inp["requirements"]]), how=cm.STR), most=len(inp["requirements"])),
        open_questions=cm.arr(cm.STR, most=3),
        significance=cm.enum(SIGNIFICANCE), significance_reason=cm.STR, confidence=cm.enum(CONFIDENCE), confidence_reason=cm.STR)
