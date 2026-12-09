"""SYNTHESISE (redesigns AI-01): findings and judgements in, the executive assessment out.

Previous design (AI-01, ORI brief): up to four calls a morning over ranked raw events: a "so what" sentence per event in the voice of
a bank's Head of Operational Resilience, a digest narrative of "what happened in the world today", then a quality check and a risk
check of that narrative. Shortcomings:
  * it summarised headlines; it never saw a judgement, a finding, what was new, or what the previous edition said;
  * per-event advice in one fixed role produced generic actions, and the narrative restated the events below it;
  * no connections except by coincidence of wording, and no instruction to separate significance from volume;
  * multi-thousand-token prompts on a CPU model: it timed out on every day from 1 to 8 Dec, and nothing downstream read the result.

Redesigned purpose: tell the Principal, in the order that matters, what has changed in their understanding of the world and of
Australia's position: the bottom line, the developments that matter and why, real connections between them, what is emerging, and
what to watch. It writes only from findings and judgements, so every claim already passed Understand and Reason.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from intelligence.ai_tasks import common as cm

TASK = "synthesise"
CONFIDENCE = ("low", "moderate", "high")
LINKS = ("shared_dependency", "shared_actor", "reported_cause", "same_mechanism")
MAX_BOTTOM_WORDS, MAX_DEVELOPMENTS = 90, 5


def build(findings: list[dict], judgements: list[dict], *, edition: str, due_indicators: list[dict] | None = None,
          previous_bottom_line: str = "", as_of: str = "") -> dict:
    """``findings``: Understand outputs with ids; ``judgements``: Reason outputs (and standing) with ids (J1...). ``edition``: morning
    or evening. ``previous_bottom_line``: what the last edition led with, so the synthesis says what changed instead of repeating it."""
    f_keep = ("id", "development", "what_is_new", "consequence", "exposure", "significance", "open_questions", "confidence")
    j_keep = ("id", "assessment", "confidence", "basis", "challenge", "indicators", "connection", "change")
    return {"edition": edition,
            "findings": [{k: f.get(k) for k in f_keep if f.get(k) not in (None, "", [])} for f in findings if not f.get("abstain")],
            "judgements": [{k: j.get(k) for k in j_keep if j.get(k) not in (None, "", [])} for j in judgements],
            "due": due_indicators or [], "previous": previous_bottom_line, "as_of": as_of}


def prompt(inp: dict) -> str:
    token = cm.boundary()
    when = ("since this morning: what changed, what we learned, and what needs attention tomorrow" if inp["edition"] == "evening"
            else "for the day ahead: what matters most and why")
    return f"""You write the executive assessment of the {inp["edition"]} intelligence edition, {when}. The reader is a senior
decision-maker with 90 seconds. Use only FINDINGS (analysed developments) and JUDGEMENTS (assessed claims). Cite ids for everything.

1. bottom_line: at most 3 sentences, {MAX_BOTTOM_WORDS} words in all. Lead with the most significant change to understanding, not the
   most reported event. If PREVIOUS says the same, say what changed or that it stands; do not repeat it. Each sentence cites ids.
2. developments: at most {MAX_DEVELOPMENTS}, most significant first, routine findings excluded. For each: the finding id and why it
   matters, in one sentence, drawing on the finding's exposure and any judgement that rests on it. No restating the headline.
3. connections: only where two or more findings share a dependency, an actor or a mechanism, or a finding reports one caused
   another. Name the link type and say what connects them. Topics that merely sound related are not connections. None is fine.
4. emerging: developments that may be becoming something larger, each grounded in a judgement or a finding marked escalation or
   new_evidence, worded as inference with its confidence.
5. watch: up to 3 indicators from the judgements (or due indicators) with why each matters and the date.
6. gaps: at most 2 unknowns that would change the assessment (from open questions or judgement uncertainty). Not collection
   statistics, not method.
Rules: no name, figure or date absent from the inputs. Keep each finding's attribution and uncertainty: a claimed figure stays
claimed. Inference is worded as inference. Do not describe how the edition was produced.
{cm.untrusted_rule(token)}

FINDINGS:
{cm.data_lines(token, inp["findings"])}
JUDGEMENTS:
{cm.data_lines(token, inp["judgements"])}
DUE INDICATORS:
{cm.data_lines(token, inp["due"])}
PREVIOUS BOTTOM LINE: {inp["previous"] or "(none)"}

Reply with one JSON object only. Where a field shows values separated by |, give exactly one of them:
{{"bottom_line": [{{"text": "", "basis": [""]}}], "developments": [{{"finding": "one finding id, e.g. F2", "why_it_matters": "", "basis": ["finding or judgement ids"]}}],
"connections": [{{"findings": ["finding id", "finding id"], "link": "shared_dependency|shared_actor|reported_cause|same_mechanism", "statement": ""}}],
"emerging": [{{"statement": "", "basis": [""], "confidence": "low|moderate|high"}}],
"watch": [{{"indicator": "", "why": "", "by": "YYYY-MM-DD", "basis": [""]}}], "gaps": [""]}}"""


def _within(value, as_of: str, days: int = 30) -> bool:
    try:
        lo = date.fromisoformat(as_of)
        return lo <= date.fromisoformat(str(value)[:10]) <= lo + timedelta(days=days)
    except ValueError:
        return False


def _deps(f: dict) -> set[str]:
    exp = f.get("exposure") or {}
    return cm.via_ids(exp.get("via")) if isinstance(exp, dict) else set()


def validate(reply: dict | None, inp: dict) -> cm.Check:
    reply = cm.unmark(reply)
    chk = cm.Check()
    if not isinstance(reply, dict):
        chk.fail("no JSON object")
        return chk
    findings = {str(f.get("id")): f for f in inp["findings"]}
    ids = set(findings) | {str(j.get("id")) for j in inp["judgements"]} | {str(d.get("key")) for d in inp["due"]}
    source = " ".join(cm.grounding_strings([inp["findings"], inp["judgements"], inp["due"]]))
    texts = {str(x.get("id") or x.get("key")): cm.grounding_strings(x) for x in [*inp["findings"], *inp["judgements"], *inp["due"]]}

    def cited(item) -> str:
        names = item.get("basis") or [item.get("finding")] if isinstance(item, dict) else []
        return " ".join(" ".join(texts.get(cm.unmark(str(n)), [])) for n in names)
    bottom = reply.get("bottom_line") or []
    if not bottom:
        chk.fail("no bottom line")
    if len(bottom) > 3 or sum(len(str(b.get("text") if isinstance(b, dict) else b).split()) for b in bottom) > MAX_BOTTOM_WORDS:
        chk.fail("bottom line too long")
    for part in ("bottom_line", "developments", "emerging", "watch"):
        for item in reply.get(part) or []:
            if not isinstance(item, dict) or not cm.refs_subset(item.get("basis") or [item.get("finding")], ids):
                chk.fail(f"{part}: basis not in input")
    devs = reply.get("developments") or []
    if len(devs) > MAX_DEVELOPMENTS:
        chk.fail("too many developments")
    for d in devs:
        f = findings.get(str(d.get("finding"))) if isinstance(d, dict) else None
        if f is None:
            chk.fail("development is not a finding")
        elif f.get("significance") == "routine":
            chk.fail("routine finding listed as a development")
    for c in reply.get("connections") or []:
        linked = [findings.get(str(x)) for x in (c.get("findings") or [])] if isinstance(c, dict) else []
        if len(linked) < 2 or None in linked or c.get("link") not in LINKS:
            chk.fail("connection without two known findings and a link type")
        elif c.get("link") == "shared_dependency" and not set.intersection(*[_deps(f) for f in linked]):
            chk.fail("shared dependency not shared in the findings")
    for part, field in (("bottom_line", "text"), ("developments", "why_it_matters"), ("emerging", "statement"), ("watch", "why")):
        for item in reply.get(part) or []:
            if isinstance(item, dict):
                evidence = cited(item)
                cm.check_support(chk, part, item.get(field), evidence, most_unsupported=None, min_overlap=0.15)
                if part in ("bottom_line", "emerging") and cm.unreported_cause(str(item.get(field) or ""), evidence):
                    chk.fail(f"{part}: cause stated that the cited records do not state")
    for c in reply.get("connections") or []:
        if isinstance(c, dict):
            linked_text = " ".join(" ".join(texts.get(str(x), [])) for x in c.get("findings") or [])
            cm.check_field(chk, "connection", c.get("statement"), linked_text)
            if c.get("link") == "reported_cause" and not cm._CAUSAL.search(linked_text) and not cm._ATTRIBUTED.search(linked_text):
                chk.fail("reported_cause link where the linked findings report no cause")
    cm.check_field(chk, "gap", reply.get("gaps"), source, hedged_ok=True, absence_ok=True)
    for w in reply.get("watch") or []:
        if isinstance(w, dict):
            cm.check_field(chk, "watch indicator", w.get("indicator"), source)
            if inp.get("as_of") and not _within(w.get("by"), inp["as_of"]):
                chk.fail("watch date outside the window")
    if bad := cm.ungrounded_numbers(" ".join(cm.strings({k: reply.get(k) for k in ("bottom_line", "developments", "emerging")})), source):
        chk.fail(f"figures not in the input: {sorted(bad)[:3]}")
    if cm.unreported_cause(" ".join(cm.strings(reply.get("bottom_line"))), source):
        chk.fail("cause stated as fact in the bottom line")
    if re.search(r"\b(?:selected|criteria|collection|sources collected|this edition (?:lists|includes))\b",
                 " ".join(cm.strings(reply.get("bottom_line"))), re.IGNORECASE):
        chk.notes.append("method wording in the bottom line")
    return chk


CONTRIBUTES = ("The reader-facing assessment: leads the edition above the deterministic sections, which stay as the evidence. "
               "Cumulative: the bottom line is kept and passed as PREVIOUS next time, so the edition says what changed.")


def schema(inp: dict) -> dict:
    """Reply schema: developments and connections name finding ids from the input; bases name finding or judgement ids."""
    fids = [f.get("id") for f in inp["findings"]]
    ids = fids + [j.get("id") for j in inp["judgements"]]
    basis = cm.arr(cm.enum(ids), least=1)
    return cm.obj(
        bottom_line=cm.arr(cm.obj(text=cm.STR, basis=basis), most=3, least=1),
        developments=cm.arr(cm.obj(finding=cm.enum(fids), why_it_matters=cm.STR, basis=basis), most=MAX_DEVELOPMENTS),
        connections=cm.arr(cm.obj(findings=cm.arr(cm.enum(fids), least=2, most=4), link=cm.enum(LINKS), statement=cm.STR), most=4),
        emerging=cm.arr(cm.obj(statement=cm.STR, basis=basis, confidence=cm.enum(CONFIDENCE)), most=3),
        watch=cm.arr(cm.obj(indicator=cm.STR, why=cm.STR, by=cm.STR, basis=basis), most=4),
        gaps=cm.arr(cm.STR, most=4))
