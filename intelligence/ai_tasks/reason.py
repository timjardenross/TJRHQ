"""REASON (redesigns AI-11): findings and the standing record in, defensible and challenged judgements out.

Previous design (AI-11, router route "intelligence-judgement"): one hosted call over raw event records (publisher, date, title,
summary) and the standing judgements, with strong evidence discipline (facts restated with refs, inference worded as inference,
competing explanation, indicator with threshold and date). Shortcomings:
  * it reasoned from raw headlines, so every judgement had to rediscover what each report meant, what was new and how it reached
    Australia, inside the same call;
  * no history, no known dependencies, no indicator outcomes and no omission challenge: it could not see what was already told, what
    earlier judgements predicted, or what the edition left out;
  * the challenge was a field to fill (competing_explanation), not a step: nothing required the strongest argument against;
  * scope fixed to operational resilience areas, against the doctrine's world, strategic and intellectual breadth.

Redesigned purpose: judge what the findings mean, test each judgement against the strongest case against it, review standing
judgements and their due indicators, and say what to watch. Scope: one edition's findings plus the standing record; no new evidence
is gathered here.

The judgement fields match the register's (``intelligence.judgements``) so the existing validators and outcome model still apply;
``challenge`` and ``what_would_change`` are new and are what makes a judgement defensible rather than merely sourced.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from intelligence.ai_tasks import common as cm

TASK = "reason"
AREAS = ("national_systemic", "sector", "emerging_cascading", "world", "strategic")
CHANGES = ("new", "unchanged", "strengthened", "weakened")
STANDING_REVIEW = ("confirmed", "strengthened", "weakened", "retire_proposed", "no_new_evidence")
OUTCOMES = ("occurred", "did_not_occur", "unclear")
CONFIDENCE = ("low", "moderate", "high")
INDICATOR_DAYS, REVIEW_DAYS, MAX_JUDGEMENTS = 30, 30, 3


def build(findings: list[dict], standing: list[dict], *, as_of: date, due_indicators: list[dict] | None = None,
          challenge: list[dict] | None = None) -> dict:
    """``findings``: validated Understand outputs, each with an ``id`` (F1...). ``standing``: reviewed judgements (id, area,
    assessment, confidence, indicators). ``due_indicators``: indicator-ledger entries due or overdue (key, judgement_id, indicator,
    threshold, check_by). ``challenge``: findings about items the edition suppressed although they qualified (omission assurance)."""
    keep = ("id", "development", "facts", "what_is_new", "consequence", "exposure", "requirements", "open_questions", "significance",
            "confidence")
    slim = lambda f: {k: f.get(k) for k in keep if f.get(k) not in (None, "", [])}
    return {"as_of": as_of.isoformat(), "findings": [slim(f) for f in findings if not f.get("abstain")],
            "challenge": [slim(f) for f in challenge or [] if not f.get("abstain")], "standing": standing,
            "due": due_indicators or []}


def prompt(inp: dict) -> str:
    token = cm.boundary()
    day = date.fromisoformat(inp["as_of"])
    check, review = day + timedelta(days=INDICATOR_DAYS), day + timedelta(days=REVIEW_DAYS)
    outcomes = ", ".join(json.dumps({"key": d.get("key"), "outcome": "occurred|did_not_occur|unclear", "basis": [], "note": ""})
                         for d in inp["due"])
    reviews = ", ".join(json.dumps({"id": j.get("id"), "review": "|".join(STANDING_REVIEW), "basis": [], "why": ""}) for j in inp["standing"])
    return f"""You are the senior analyst. Date {inp["as_of"]}. Reason over FINDINGS (already analysed developments) and the STANDING
record. Produce at most {MAX_JUDGEMENTS} judgements that matter for Australia's strategic position, resilience or understanding of
the world. Fewer, or none, is right when the findings do not support more. A judgement is a claim that could turn out wrong;
a restated finding is not a judgement.

Work in this order.
A. Due indicators: for each DUE entry, say whether the findings show it occurred, did not occur, or are unclear, citing finding ids.
B. Standing judgements: for each, say confirmed, strengthened, weakened, retire_proposed or no_new_evidence, with the finding ids
   that bear on it and one sentence why. Do not restate it.
C. New judgements, only on findings that no STANDING judgement already covers. A standing judgement is reviewed in B only;
   never repeat it in judgements. Start from the significant findings. A finding whose Australian exposure is indirect, through a
   named dependency, can carry a conditional judgement ("if X persists, Australian Y could ...") at low or moderate confidence;
   if you decline it, say why in abstentions. For each:
   - assessment: the claim, worded with "may", "could" or "likely" unless a finding states it as fact.
   - basis: finding ids it rests on; reasoning: the step from those findings to the claim.
   - key_assumption: what must hold for that step.
   - challenge: the strongest case AGAINST the assessment, from the findings, from what they do not show, or from a CHALLENGE
     item the edition left out. Then say whether the assessment survives it and how it changed your confidence.
   - competing_explanation: a different account of the same findings that would lead elsewhere.
   - what_would_change: the evidence that would make you drop or reverse it.
   - uncertainty: the main unknown, using the findings' open questions where they apply.
   - confidence (low, moderate, high) with the reason; high needs two independent findings or an official one.
   - indicators: 1-2 observable signs with a threshold and a check_by date between {inp["as_of"]} and {check}.
   - review_by no later than {review}.
   - connection only when findings report a shared dependency, actor or mechanism; several things at once are not a connection.
   - change: "new".
D. Abstentions: topics you considered and did not judge, with the reason.

Discipline: no name, figure or date absent from the findings and standing record. A cause is stated as fact only if a finding states
it; your own causal reasoning is a conditional ("if X, Y could follow"), never "because" or "due to". A trend needs a finding that
reports the change. Indirect Australian exposure is an inference from a named dependency and must be worded as one.
{cm.untrusted_rule(token)}

FINDINGS:
{cm.data_lines(token, inp["findings"])}
CHALLENGE (left out of the edition although they qualified):
{cm.data_lines(token, inp["challenge"])}
STANDING:
{cm.data_lines(token, inp["standing"])}
DUE:
{cm.data_lines(token, inp["due"])}

Reply with one JSON object only. Where a field shows values separated by |, give exactly one of them:
{{"indicator_outcomes": [{outcomes}],
"standing_reviews": [{reviews}],
"judgements": [{{"id": null, "area": "national_systemic|sector|emerging_cascading|world|strategic", "assessment": "", "basis": [""],
"reasoning": "", "key_assumption": "", "challenge": "", "competing_explanation": "", "what_would_change": "", "uncertainty": "",
"confidence": "low|moderate|high", "confidence_reason": "", "connection": "", "change": "new",
"indicators": [{{"indicator": "", "threshold": "", "check_by": "YYYY-MM-DD"}}], "review_by": "YYYY-MM-DD"}}],
"abstentions": [{{"topic": "", "reason": ""}}]}}"""


def _date(value, lo: date, hi: date) -> bool:
    try:
        return lo <= date.fromisoformat(str(value)[:10]) <= hi
    except ValueError:
        return False


def validate(reply: dict | None, inp: dict) -> cm.Check:
    reply = cm.unmark(reply)
    chk = cm.Check()
    if not isinstance(reply, dict):
        chk.fail("no JSON object")
        return chk
    day = date.fromisoformat(inp["as_of"])
    fids = {str(f.get("id")) for f in inp["findings"]} | {str(f.get("id")) for f in inp["challenge"]}
    sids = {str(s.get("id")) for s in inp["standing"]}
    keys = {str(d.get("key")) for d in inp["due"]}
    source = " ".join(cm.grounding_strings([inp["findings"], inp["challenge"], inp["standing"], inp["due"]]))
    by_id = {str(f.get("id")): cm.grounding_strings(f) for f in [*inp["findings"], *inp["challenge"]]}

    def cited(basis) -> str:
        return " ".join(" ".join(by_id.get(cm.unmark(str(b)), [])) for b in basis or [])
    for o in reply.get("indicator_outcomes") or []:
        if not isinstance(o, dict) or o.get("key") not in keys or o.get("outcome") not in OUTCOMES:
            chk.fail("indicator outcome for an unknown key or outcome")
        elif o.get("outcome") == "occurred" and not cm.refs_subset(o.get("basis") or [None], fids):
            chk.fail("'occurred' without finding basis")
    for s in reply.get("standing_reviews") or []:
        if not isinstance(s, dict) or s.get("id") not in sids or s.get("review") not in STANDING_REVIEW:
            chk.fail("standing review for an unknown id or review")
        elif s.get("review") not in ("no_new_evidence", "confirmed") and not cm.refs_subset(s.get("basis") or [None], fids):
            chk.fail("standing judgement moved without finding basis")
    cm.check_field(chk, "standing review", [s.get("why") for s in reply.get("standing_reviews") or [] if isinstance(s, dict)], source)
    cm.check_field(chk, "abstention", [a.get("reason") for a in reply.get("abstentions") or [] if isinstance(a, dict)],
                   source, hedged_ok=True, absence_ok=True)
    judgements = reply.get("judgements") or []
    standing_ids = {str(j.get("id")) for j in inp["standing"]}
    standing_text = {" ".join(str(j.get("assessment") or "").lower().split()) for j in inp["standing"]}
    for j in judgements:
        if isinstance(j, dict) and (str(j.get("id")) in standing_ids
                                    or " ".join(str(j.get("assessment") or "").lower().split()) in standing_text):
            chk.fail("judgement restates a standing judgement")
    if len(judgements) > MAX_JUDGEMENTS:
        chk.fail("too many judgements")
    for j in judgements:
        if not isinstance(j, dict):
            chk.fail("judgement not an object")
            continue
        if not cm.refs_subset(j.get("basis") or [None], fids):
            chk.fail("judgement basis not in findings")
        for f in ("assessment", "reasoning", "key_assumption", "challenge", "competing_explanation", "what_would_change", "uncertainty"):
            if len(str(j.get(f) or "").split()) < 4:
                chk.fail(f"{f} missing or empty")
        if str(j.get("competing_explanation") or "").strip().lower() == str(j.get("assessment") or "").strip().lower():
            chk.fail("competing explanation repeats the assessment")
        if j.get("confidence") not in CONFIDENCE:
            chk.fail("confidence not in vocabulary")
        if j.get("area") not in AREAS:
            chk.fail("area not in vocabulary")
        inds = j.get("indicators") or []
        if not inds:
            chk.fail("no indicator")
        for i in inds:
            if not isinstance(i, dict) or not str(i.get("threshold") or "").strip() or \
                    not _date(i.get("check_by"), day, day + timedelta(days=INDICATOR_DAYS)):
                chk.fail("indicator without threshold or with check_by outside the window")
        if not _date(j.get("review_by"), day, day + timedelta(days=REVIEW_DAYS)):
            chk.fail("review_by outside the window")
        if j.get("id") not in (None, "", *sids):
            chk.fail("update of an unknown standing judgement")
        claimed = " ".join(str(j.get(f) or "") for f in ("assessment", "reasoning", "implications", "connection"))
        if bad := cm.ungrounded_numbers(claimed, source):
            chk.fail(f"figures not in the input: {sorted(bad)[:3]}")
        if cm.unreported_cause(str(j.get("assessment") or "") + " " + str(j.get("reasoning") or ""), source):
            chk.fail("cause stated as fact without a finding stating it")
        # claim-specific: the findings the judgement cites, not any finding. Reasoning may analyse, so it has more latitude than the
        # assessment, but an actor, act or cause that no cited finding contains is not analysis.
        evidence = cited(j.get("basis"))
        cm.check_support(chk, "assessment", j.get("assessment"), evidence, most_unsupported=None, min_overlap=0.2)
        cm.check_support(chk, "reasoning", j.get("reasoning"), evidence, most_unsupported=None, min_overlap=0.1)
        if cm.unreported_cause(str(j.get("assessment") or "") + " " + str(j.get("reasoning") or ""), evidence):
            chk.fail("cause stated that the cited findings do not state")
        for name in ("challenge", "connection", "confidence_reason"):
            cm.check_field(chk, name, j.get(name), source)
        for name in ("competing_explanation", "what_would_change", "key_assumption", "uncertainty"):
            # an alternative explanation, an assumption or an uncertainty is meant to name something the findings do not: no shared-word floor
            cm.check_field(chk, name, j.get(name), source, hedged_ok=True, floor=name == "what_would_change")
        for i in inds:
            if isinstance(i, dict):
                cm.check_field(chk, "indicator", [i.get("indicator"), i.get("threshold")], source)
        if j.get("confidence") == "high" and len(j.get("basis") or []) < 2 and not any(
                f.get("confidence") == "high" for f in inp["findings"] if f.get("id") in (j.get("basis") or [])):
            chk.notes.append("high confidence on a single non-official finding")
    if not judgements and not reply.get("abstentions"):
        chk.notes.append("incomplete: no judgements and no abstentions (new findings neither judged nor declined)")
    return chk


CONTRIBUTES = ("Synthesise: judgements are the only analytical claims it may make beyond the findings. Cumulative: judgements and "
               "their indicators go to the register (append-only); the indicator ledger scores them later; standing reviews keep "
               "the record current rather than restated.")


def schema(inp: dict) -> dict:
    """Reply schema: indicator keys, standing ids and finding ids limited to the input; judgements need a basis and 1-2 indicators."""
    fids = [f.get("id") for f in inp["findings"]] + [f.get("id") for f in inp["challenge"]]
    keys, sids = [d.get("key") for d in inp["due"]], [j.get("id") for j in inp["standing"]]
    basis = cm.arr(cm.enum(fids))
    return cm.obj(
        indicator_outcomes=cm.arr(cm.obj(key=cm.enum(keys), outcome=cm.enum(OUTCOMES), basis=basis, note=cm.STR), most=len(keys)),
        standing_reviews=cm.arr(cm.obj(id=cm.enum(sids), review=cm.enum(STANDING_REVIEW), basis=basis, why=cm.STR), most=len(sids)),
        judgements=cm.arr(cm.obj(
            id={"type": "null"}, area=cm.enum(AREAS), assessment=cm.STR, basis=cm.arr(cm.enum(fids), least=1), reasoning=cm.STR,
            key_assumption=cm.STR, challenge=cm.STR, competing_explanation=cm.STR, what_would_change=cm.STR, uncertainty=cm.STR,
            confidence=cm.enum(CONFIDENCE), confidence_reason=cm.STR, connection=cm.STR, change=cm.enum(["new"]),
            indicators=cm.arr(cm.obj(indicator=cm.STR, threshold=cm.STR, check_by=cm.STR), most=2, least=1), review_by=cm.STR),
            most=MAX_JUDGEMENTS),
        abstentions=cm.arr(cm.obj(topic=cm.STR, reason=cm.STR), most=5))
