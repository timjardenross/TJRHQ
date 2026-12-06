"""Proposal, mandate and outcome records in the investigations register (append-only, beside the accepted assessments).

New record types only: ``proposal``, ``proposal_decision``, ``mandate``, ``mandate_closed``, ``failure_review``, ``mandate_outcome``,
``view``, ``view_argument``, ``view_revision``. Existing readers select by type, so cases, judgements and reviews are untouched. A
mandate is never edited: renewal or expansion is a new proposal and a new approval. No answer is not an approval."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence.commissioning import config, ledger, provenance, tradecraft
from intelligence.commissioning.config import Refused

DECISIONS = {"approve": "approved", "decline": "declined", "defer": "deferred"}
KINDS = ("individual", "standing")
_TERMS = ("question", "kind", "purposes", "depth", "scope", "exclusions", "ceilings", "duration_days", "completion", "value",
          "opportunity_cost", "existing_knowledge_gap", "investigation", "renews")
_STOP = frozenset(re.findall("[a-z]+", "what which that this these those with from into over about have been will would could should does "
                             "their there australia australian whether they when where because"))


def _read() -> list[dict]:
    try:
        return ib.Store().records()
    except Exception as exc:  # noqa: BLE001 - an unreadable register establishes no authority
        raise Refused(f"investigations register cannot be read ({type(exc).__name__})") from None


def _append(records: list[dict]) -> None:
    try:
        ib.Store().assessments.append(records)
    except OSError as exc:
        raise Refused(f"investigations register cannot be written ({type(exc).__name__})") from None


def of_type(kind: str, records: list[dict] | None = None) -> list[dict]:
    return [r for r in (_read() if records is None else records) if r.get("type") == kind]


def _find(kind: str, key: str, records: list[dict]) -> dict:
    for record in of_type(kind, records):
        if record.get("id") == key:
            return record
    raise Refused(f"no {kind.replace('_', ' ')} {key or '(none given)'}")


def _norm(value) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).split())


def _words(value) -> set[str]:
    return {w for w in _norm(value).split() if len(w) >= 4 and w not in _STOP}


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def within(value: str, mandate: dict) -> bool:
    """Whether a question or statement stays inside an approval: it names no exclusion, and it names a scope entry or shares at least
    two significant words with the approved question. A word test: it does not read meaning."""
    if _excluded(value, mandate["exclusions"]):
        return False
    asked = _words(mandate["question"])
    return bool(_excluded(value, mandate["scope"])) or len(asked & _words(value)) >= max(1, min(2, len(asked)))


# ── state ─────────────────────────────────────────────────────────────────────

def decision_of(proposal_id: str, records: list[dict]) -> str:
    """The latest decision, or "" when unanswered."""
    made = [r["decision"] for r in of_type("proposal_decision", records) if r.get("proposal") == proposal_id]
    return made[-1] if made else ""


def closed_why(mandate_id: str, records: list[dict]) -> str:
    for r in records:
        if r.get("mandate") == mandate_id and (r.get("type") == "mandate_closed" or (r.get("type") == "mandate_outcome" and r.get("closes"))):
            return str(r.get("reason") or "completed")
    return ""


def live_mandate(mandate_id: str, *, now: datetime | None = None, records: list[dict] | None = None) -> dict:
    records = _read() if records is None else records
    mandate = _find("mandate", mandate_id, records)
    if why := closed_why(mandate_id, records):
        raise Refused(f"mandate closed: {why}")
    try:
        expires = datetime.fromisoformat(mandate["expires_at"])
        expired = (now or datetime.now(timezone.utc)) >= expires
    except (KeyError, TypeError, ValueError):
        raise Refused("mandate has no readable expiry") from None
    if expired:
        raise Refused(f"mandate expired {mandate['expires_at']}")
    if provenance.required():
        provenance.verify(mandate)
    if config.flag(config.STANDING_FLAG):
        _standing(mandate)
    return mandate


def _standing(mandate: dict) -> None:
    """Approved with its limits recorded, for no longer than is now allowed, and not extended since."""
    try:
        days = mandate["duration_days"]
        stated = datetime.fromisoformat(mandate["approved_at"]) + timedelta(days=days)
        intact = datetime.fromisoformat(mandate["expires_at"]) == stated
        limits = mandate["limits"]
        for kind in config.KINDS:
            config.number(limits["depth"][kind], "approved depth")
        if not isinstance(limits["accounts"], dict):
            raise TypeError("accounts")
    except (KeyError, TypeError, ValueError):
        raise Refused("mandate was approved without recorded limits: it needs a new approval") from None
    if not intact:
        raise Refused("mandate expiry does not match its approved duration")
    if days > config.max_mandate_days():
        raise Refused("mandate runs longer than the longest now allowed")


def terms_digest(proposal: dict) -> str:
    return provenance.terms_digest(proposal, _TERMS)


def pending() -> list[dict]:
    """Proposals still awaiting an answer, deferred ones included. For one batched ask."""
    records = _read()
    return [p for p in of_type("proposal", records) if decision_of(p["id"], records) in ("", "deferred")]


def passive_watch() -> list[dict]:
    records = _read()
    return [p for p in of_type("proposal", records) if decision_of(p["id"], records) in ("declined", "deferred")]


# ── proposals ─────────────────────────────────────────────────────────────────

def existing_knowledge(question: str, records: list[dict] | None = None) -> list[str]:
    """Held records (investigations register and standing judgements) sharing at least two significant words with the question.
    Lexical: paraphrases are missed."""
    wanted = _words(question)
    found = []
    try:
        standing = list(jd.Register().state()[0].values())
    except Exception as exc:  # noqa: BLE001 - what is held cannot be established, so nothing new is commissioned
        raise Refused(f"judgement register cannot be read ({type(exc).__name__})") from None
    for r in [*(_read() if records is None else records), *({**j, "type": "judgement"} for j in standing)]:
        if r.get("type") in ("case", "judgement", "mandate_outcome"):
            held = " ".join(str(r.get(k) or "") for k in ("question", "assessment", "what_changed"))
            held += " " + " ".join(str(f.get("text")) for f in r.get("findings") or [] if isinstance(f, dict))
            if len(wanted & _words(held)) >= 2:
                found.append(str(r.get("id")))
    return list(dict.fromkeys(found))[:10]


def _terms(draft: dict) -> dict:
    """The proposal's terms, complete and well formed, or a refusal."""
    if not isinstance(draft, dict) or set(draft) - set(_TERMS):
        raise Refused(f"a proposal carries only: {', '.join(_TERMS)}")
    out = {key: tradecraft.text(draft.get(key), key) for key in ("question", "completion", "value", "opportunity_cost")}
    if draft.get("kind") not in KINDS:
        raise Refused("kind is individual or standing")
    purposes = draft.get("purposes")
    if not isinstance(purposes, list) or not purposes or set(purposes) - set(tradecraft.PURPOSES):
        raise Refused(f"purposes are drawn from: {', '.join(tradecraft.PURPOSES)}")
    if draft.get("depth") not in config.DEPTHS:
        raise Refused("depth is targeted, standard or deep")
    for key, empty_ok in (("scope", False), ("exclusions", True)):
        items = draft.get(key)
        if not isinstance(items, list) or not (items or empty_ok):
            raise Refused(f"{key} must be a list" + ("" if empty_ok else " with at least one entry"))
        out[key] = [tradecraft.text(x, key, 120) for x in items]
    days = draft.get("duration_days")
    if type(days) is not int or days < 1:
        raise Refused("duration_days is a whole number of days: every mandate expires")
    ceilings = draft.get("ceilings")
    if not isinstance(ceilings, dict) or not ceilings:
        raise Refused("a cumulative ceiling is required for each account")
    out["ceilings"] = {str(k): config.number(v, f"ceiling {k}") for k, v in ceilings.items()}
    out.update(kind=draft["kind"], purposes=list(dict.fromkeys(purposes)), depth=draft["depth"], duration_days=days)
    for key in ("existing_knowledge_gap", "investigation", "renews"):
        if draft.get(key):
            out[key] = tradecraft.text(draft[key], key)
    if barred := _excluded(out["question"], out["exclusions"]):
        raise Refused(f"out of scope: the question names the exclusion {barred!r}")
    return out


def _checks(terms: dict, records: list[dict], now: datetime, own: str = "") -> list[str]:
    """Deterministic checks: duplicate, resources, existing knowledge. Returns the held records found."""
    config.depth(terms["depth"])
    asked = _norm(terms["question"])
    renews = terms.get("renews", "")
    if renews:
        known = [r.get("id") for r in records if r.get("type") in ("mandate", "proposal")]
        if renews not in known:
            raise Refused("renews names no known mandate or proposal")
    for other in of_type("proposal", records):
        if other["id"] not in (own, renews) and _norm(other.get("question")) == asked and decision_of(other["id"], records) != "approved":
            raise Refused(f"duplicate of proposal {other['id']}")
    for other in of_type("mandate", records):
        if other["id"] != renews and other.get("proposal") != renews and _norm(other.get("question")) == asked:
            raise Refused(f"duplicate of mandate {other['id']}: renew or extend it with a new approval")
    data = ledger.load()
    for name, ceiling in terms["ceilings"].items():
        settings = config.account(name, now)
        if ceiling <= 0 or ceiling > settings["max_mandate_units"]:
            raise Refused(f"ceiling for {name} must be above zero and within the configured maximum")
        if terms["kind"] == "individual" and ceiling > settings.get("per_investigation", ceiling) + 1e-9:
            raise Refused(f"ceiling for {name} is above the limit for one investigation")
        if ledger.stopped(data, name, settings):
            raise Refused(f"{name} is stopped after a payment refusal")
        # an individual investigation must fit the balance now; a standing one is held to it at every reservation
        if terms["kind"] == "individual" and ceiling > ledger.available(data, name, settings) + 1e-9:
            raise Refused(f"insufficient balance on {name} above the reserve floor")
    held = existing_knowledge(terms["question"], records)
    if held and not terms.get("existing_knowledge_gap"):
        raise Refused(f"held records may already answer this ({', '.join(held)}): state existing_knowledge_gap")
    return held


def propose(draft: dict, *, by: str, now: datetime | None = None) -> str:
    config.require_on()
    now = now or datetime.now(timezone.utc)
    terms = _terms(draft)
    with ledger.locked():
        held = _checks(terms, _read(), now)
        key = _new_id("PRO")
        _append([{**terms, "type": "proposal", "id": key, "actor": tradecraft.text(by, "actor", 80), "existing_knowledge": held}])
    return key


def decide(proposal_id: str, decision: str, *, by: str, now: datetime | None = None, via: dict | None = None,
           shown: str = "") -> str:
    """Record an answer. Returns the mandate id for an approval, else "". Checks run again at approval: time has passed.
    ``via`` and ``shown`` (the digest of the terms read) are given only by the approval channel; PDB_P3_APPROVAL_PROVENANCE needs both."""
    config.require_on()
    if decision not in DECISIONS:
        raise Refused("decision is approve, decline or defer")
    now = now or datetime.now(timezone.utc)
    with ledger.locked():
        records = _read()
        proposal = _find("proposal", proposal_id, records)
        earlier = decision_of(proposal_id, records)
        if earlier in ("approved", "declined") or earlier == DECISIONS[decision]:
            raise Refused(f"already {earlier}")
        answer = {"type": "proposal_decision", "id": _new_id("DEC"), "proposal": proposal_id, "decision": DECISIONS[decision],
                  "by": tradecraft.text(by, "decider", 80)}
        if decision != "approve":
            _append([answer])
            _watch(proposal, DECISIONS[decision], by)
            return ""
        terms = _terms({k: proposal[k] for k in _TERMS if k in proposal})
        _checks(terms, records, now, own=proposal_id)
        if provenance.required():
            if not via:
                raise Refused("approve through XO: this path cannot show who approved, so it can confer no authority")
            if shown != terms_digest(proposal):
                raise Refused("the terms shown are not the terms held: ask again with /proposals")
        key = _new_id("MAN")
        mandate = {**terms, "type": "mandate", "id": key, "proposal": proposal_id, "approved_by": by,
                   "approved_at": now.isoformat(), "expires_at": (now + timedelta(days=terms["duration_days"])).isoformat()}
        if config.flag(config.STANDING_FLAG):
            if terms["duration_days"] > config.max_mandate_days():
                raise Refused(f"longer than the longest mandate allowed ({config.max_mandate_days()} days)")
            mandate["limits"] = _limits_now(terms, now)
        if provenance.required():
            mandate["via"] = via
            mandate["proof"] = provenance.sign(mandate)
        written = [answer, mandate]
        for old in of_type("mandate", records):                  # a renewal replaces: two ceilings never run side by side
            if terms.get("renews") in (old["id"], old.get("proposal")) and not closed_why(old["id"], records):
                written.append({"type": "mandate_closed", "id": _new_id("CLS"), "mandate": old["id"], "reason": f"superseded by {key}", "by": by})
        _append(written)
    return key


def _limits_now(terms: dict, now: datetime) -> dict:
    accounts = {}
    for name in terms["ceilings"]:
        settings = config.account(name, now)
        accounts[name] = {k: settings[k] for k in ("per_call", "per_investigation", "per_run", "monthly") if k in settings}
    return {"depth": config.depth(terms["depth"]), "accounts": accounts}


def _watch(proposal: dict, decision: str, by: str) -> None:
    """A declined or deferred question stays on passive watch: its investigation, if it has an open one, is marked watching."""
    key = proposal.get("investigation")
    if not key:
        return
    register = ib.Store().register
    history = register.history(key)
    if history and history[-1].state in ("open", "reopened"):
        register.transition(key, "watching", actor=by, reason=f"proposal {proposal['id']} {decision}: passive watch")


def close(mandate_id: str, *, reason: str, by: str) -> None:
    config.require_on()
    with ledger.locked():
        records = _read()
        _find("mandate", mandate_id, records)
        if closed_why(mandate_id, records):
            raise Refused("already closed")
        _append([{"type": "mandate_closed", "id": _new_id("CLS"), "mandate": mandate_id, "reason": tradecraft.text(reason, "reason"),
                  "by": tradecraft.text(by, "by", 80)}])
        if provenance.required() or config.flag(config.STANDING_FLAG):
            data = ledger.load()                     # a second record, so that removing one line does not restore the authority
            data["halted"].setdefault(mandate_id, "revoked")
            ledger.save(data)


def review_failure(mandate_id: str, *, reason: str, by: str, via: dict | None = None) -> None:
    """A person records what is different before a failed investigation may spend again."""
    config.require_on()
    with ledger.locked():
        data = ledger.load()
        if mandate_id not in data["unreviewed"]:
            raise Refused("no unreviewed failure")
        review = {"type": "failure_review", "id": _new_id("FRV"), "mandate": mandate_id, "reason": tradecraft.text(reason, "reason"),
                  "by": tradecraft.text(by, "by", 80), "reservation": data["unreviewed"].get(mandate_id)}
        if provenance.required():                    # unblocking spend is an approval too
            if not via:
                raise Refused("review the failure through XO: this path cannot show who reviewed it")
            review["via"] = via
            review["proof"] = provenance.sign(review)
        data["unreviewed"].pop(mandate_id)
        _append([review])
        ledger.save(data)


def check_text(mandate_id: str, outgoing: str) -> None:
    """Refuses an outgoing question that names something the mandate excludes."""
    if barred := _excluded(outgoing, live_mandate(mandate_id)["exclusions"]):
        raise Refused(f"out of scope: excluded term {barred!r}")


def _excluded(value: str, exclusions: list[str]) -> str:
    held = f" {_norm(value)} "
    return next((x for x in exclusions if _norm(x) and f" {_norm(x)} " in held), "")


# ── outcomes: written before anything is reported ─────────────────────────────

def record_outcome(mandate_id: str, draft: dict, *, by: str, platform: bool = False) -> str:
    """What one run found, its limits and what changed, with its booked use. The only way a commissioned finding enters memory; it
    creates no judgement and changes no accepted assessment. ``platform``: recorded by the run itself, marked unverified, and refused
    when anything about the run's spend is failed, unsettled or halted, so that no block is passed by recording."""
    config.require_on()
    allowed = {"status", "what_changed", "limitations", "findings", "open_questions", "challenge", "completes"}
    if not isinstance(draft, dict) or set(draft) - allowed:
        raise Refused(f"an outcome carries only: {', '.join(sorted(allowed))}")
    status = draft.get("status")
    if status not in ("completed", "nothing_found", "failed"):
        raise Refused("status is completed, nothing_found or failed")
    if not isinstance(draft.get("open_questions") or [], list):
        raise Refused("open_questions is a list")
    found = tradecraft.findings(draft.get("findings"))
    author = tradecraft.text(by, "actor", 80)
    if any(f.get("verified_by", "").casefold() == author.casefold() for f in found):
        raise Refused("an established fact is not verified by the author of the outcome")
    if (status == "completed") != bool(found):
        raise Refused("a completed run has findings; nothing_found and failed have none")
    out = {"type": "mandate_outcome", "id": _new_id("OUT"), "mandate": mandate_id, "status": status,
           "what_changed": tradecraft.text(draft.get("what_changed"), "what_changed"),
           "limitations": tradecraft.text(draft.get("limitations"), "limitations"), "findings": found,
           "open_questions": [tradecraft.text(q, "open question") for q in draft.get("open_questions") or []],
           "actor": author}
    if found:
        challenge = draft.get("challenge") if isinstance(draft.get("challenge"), dict) else {}
        out["challenge"] = {k: tradecraft.text(challenge.get(k), f"challenge {k}") for k in ("by", "result")}
    with ledger.locked():
        records = _read()
        mandate = _find("mandate", mandate_id, records)
        if any(r.get("mandate") == mandate_id and r.get("closes") for r in of_type("mandate_outcome", records)):
            raise Refused("the closing outcome is already recorded")
        data = ledger.load()
        run = int(data["runs"].get(mandate_id, 0))
        if platform:
            sent = [r["state"] for r in data["reservations"].values() if r["mandate"] == mandate_id and r["run"] == run]
            if why := ledger.blocked(data, mandate_id):
                raise Refused(f"not recorded by the platform: {why}")
            if "held" in sent or "settled" not in sent:
                raise Refused("not recorded by the platform: the run has an unsettled call or booked nothing")
            out.update(recorded_by="platform", verified=False)
        out["run"] = run + 1
        out["spend"] = {name: round(ledger.used(data, mandate_id, name, run), 6) for name in mandate["ceilings"]}
        out["unsettled"] = sum(1 for r in data["reservations"].values()
                               if r["mandate"] == mandate_id and r["run"] == run and r["state"] == "held")
        out["closes"] = status != "failed" and (mandate["kind"] == "individual" or draft.get("completes") is True)
        _append([out])
        data["runs"][mandate_id] = run + 1
        ledger.save(data)
    return out["id"]


def report_lines(mandate_id: str) -> list[str]:
    """The latest outcome in the existing wording, "what changed" first. Refused while the current run is unrecorded."""
    records = _read()
    mandate = _find("mandate", mandate_id, records)
    outcomes = [r for r in of_type("mandate_outcome", records) if r.get("mandate") == mandate_id]
    data = ledger.load()
    run = int(data["runs"].get(mandate_id, 0))
    if not outcomes or any(r["mandate"] == mandate_id and r["run"] == run and r["state"] != "released" for r in data["reservations"].values()):
        raise Refused("record what changed before reporting")
    out = outcomes[-1]
    lines = [f"{mandate['question']}", f"- What changed: {out['what_changed']}", f"- Limitations: {out['limitations']}"]
    if out.get("recorded_by") == "platform":
        lines.append("- Recorded by the platform from the run; not verified by a person.")
    for f in out["findings"]:
        refs = ", ".join(e.get("url") or f"report {e['event_id']}" for e in f["evidence"])
        extra = f" (resolves: {f['resolution_criteria']})" if f.get("resolution_criteria") else ""
        lines.append(f"- {tradecraft.LABELS[f['label']]}: {f['text']}{extra} [{refs}]")
    if out.get("challenge"):
        lines.append(f"- AI challenge ({out['challenge']['by']}; not independent assurance): {out['challenge']['result']}")
    lines += [f"- {tradecraft.LABELS['open_question']}: {q}" for q in out["open_questions"]]
    spend = "; ".join(f"{name} {units:g}" for name, units in out["spend"].items())
    lines.append(f"- Booked use: {spend}" + (f"; {out['unsettled']} call(s) unsettled, counted in full" if out["unsettled"] else ""))
    return lines


# ── a stated view: argued first without seeing it ─────────────────────────────

def state_view(question: str, position: str, *, by: str) -> str:
    config.require_on()
    key = _new_id("VIEW")
    _append([{"type": "view", "id": key, "question": tradecraft.text(question, "question"),
              "position": tradecraft.text(position, "position"), "actor": tradecraft.text(by, "actor", 80)}])
    return key


def blind_brief(view_id: str) -> dict:
    """All the first argument is given. The position is not in it."""
    view = _find("view", view_id, _read())
    return {"view": view_id, "question": view["question"]}


def _arguments(view_id: str, records: list[dict]) -> list[dict]:
    return [r for r in records if r.get("type") in ("view_argument", "view_revision") and r.get("view") == view_id]


def argue_view(view_id: str, argument: str, sources: list, *, by: str) -> None:
    config.require_on()
    with ledger.locked():
        records = _read()
        _find("view", view_id, records)
        if _arguments(view_id, records):
            raise Refused("the first argument is already recorded")
        _append([{"type": "view_argument", "id": _new_id("ARG"), "view": view_id, "argument": tradecraft.text(argument, "argument"),
                  "evidence": tradecraft.evidence(sources, "argument"), "actor": tradecraft.text(by, "actor", 80)}])


def reveal_view(view_id: str) -> str:
    records = _read()
    view = _find("view", view_id, records)
    if not _arguments(view_id, records):
        raise Refused("argue the question before seeing the stated position")
    return view["position"]


def revise_view(view_id: str, argument: str, *, reason_kind: str, reason: str, by: str, sources: list | None = None) -> None:
    config.require_on()
    if reason_kind not in tradecraft.CHANGE_REASONS:
        raise Refused(f"an argument changes only for: {', '.join(tradecraft.CHANGE_REASONS)}. Knowing the position is not a reason")
    with ledger.locked():
        records = _read()
        earlier = _arguments(view_id, records)
        if not earlier:
            raise Refused("there is no first argument to change")
        kept = tradecraft.evidence(sources, "revision") if sources else []
        if reason_kind == "new_evidence" and not [e for e in kept if all(e not in a.get("evidence", []) for a in earlier)]:
            raise Refused("new evidence means evidence not already cited")
        _append([{"type": "view_revision", "id": _new_id("REV"), "view": view_id, "argument": tradecraft.text(argument, "argument"),
                  "reason_kind": reason_kind, "reason": tradecraft.text(reason, "reason"), "evidence": kept,
                  "actor": tradecraft.text(by, "actor", 80)}])
