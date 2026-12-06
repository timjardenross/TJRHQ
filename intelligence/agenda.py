"""One intelligence agenda: the standing requirements, the open investigation cases and what the AI proposes (flag ``PDB_P3_AGENDA``).

Agenda and discovery only (decision D10). Nothing here ranks or selects what is delivered, and no entry, approved or not, is research
authority: metered research needs a mandate.

No new store for questions: the agent's existing ``investigations.jsonl`` already holds standing questions and is already shown to the
next run. Hypotheses, discovery opportunities and the principal's decisions go to one append-only file beside it
(``<agent dir>/agenda/register.jsonl``), which a shadow run does not overwrite. No model is called here.

Value is described in words (novelty, connection, challenge, learning), never scored. Novelty and connection are word comparisons and
say so; challenge and learning value are whatever the analyst stated, or "not assessed".

    python -m intelligence.agenda show [--all]
    python -m intelligence.agenda add "Question" --by NAME
    python -m intelligence.agenda decide ID approve|decline|close --by NAME [--reason TEXT]
    python -m intelligence.agenda propose ID TERMS.json --by NAME
    python -m intelligence.agenda discover ITEMS.jsonl [--delivered FILE] [--json]

``discover`` (flag ``PDB_P3_DISCOVERY``) runs directed, adjacent and open discovery over items already held, one JSON object per line
(title, source, url, published_at; summary, suppressed and disposition if held). With the flag on, the AI's strategic questions
(config/discovery_requirements.json) also appear on the agenda as unapproved, and approve, decline or close applies to them.

``propose`` turns an agenda item into a commissioning proposal (needs PDB_P3_COMMISSIONING). The question is the item's own text;
TERMS.json carries every other term. It is answered from XO /proposals. Proposing runs no research and grants no authority.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from core.security import public_agent_route as route
from intelligence import collection_permissions as permissions
from intelligence import discovery_selection as discovery
from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence import requirements as pir

log = logging.getLogger("agenda")

FLAG = "PDB_P3_AGENDA"
DECISIONS = {"approve": "approved", "decline": "declined", "close": "closed"}
ASPECTS = ("novelty", "connection", "challenge", "learning")
MAX_QUESTIONS_PER_CYCLE, MAX_OPEN_QUESTIONS, MAX_OPPORTUNITIES, STALE_DAYS, SHOWN = 3, 12, 5, 30, 3
NOTE = "Agenda and discovery only: it does not rank what is delivered, and no entry authorises research."
CARRIED_NOTE = "Raised by the analyst as unanswered; no research has been run for it."
_NOT_ASSESSED = "not assessed"
_TAG = re.compile(r"<[A-Z_]+>")
_COMMON = frozenset(["about", "after", "against", "australia", "australian", "authority", "before", "being", "between", "could", "critical", "entities", "entity", "evidence", "findings", "from", "government", "have", "infrastructure", "into", "latest", "other", "published", "regulator", "report", "reports", "resilience", "risk", "sector", "service", "services", "since", "should", "system", "systems", "their", "there", "these", "this", "those", "through", "under", "update", "updates", "whether", "which", "while", "with", "within", "would", "operational", "organisation", "organisations", "provider", "providers", "disruption", "impact", "national", "following"])


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def store(directory: Path | None = None) -> jd.Register:
    """The append-only agenda file (the judgement register's writer, its own directory)."""
    return jd.Register(directory or route.agent_dir() / "agenda")


def questions_path() -> Path:
    return route.agent_dir() / "investigations.jsonl"


def _clean(value: object, limit: int = 600) -> str:
    return " ".join(_TAG.sub("[withheld]", str(value or "")).split())[:limit]


def _key(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.casefold()).split())


def _id(kind: str, text: str) -> str:
    return f"A-{kind[0].upper()}-{hashlib.sha256(_key(text).encode()).hexdigest()[:8]}"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in _COMMON}


def describe(text: str, held: list[tuple[str, str]], given: dict | None = None) -> dict:
    """Qualitative notes on one candidate, in words. ``held`` is (id, text) of what is already on the agenda or assessed."""
    words = _words(text)
    shared = [(key, sorted(words & _words(other))) for key, other in held if _key(other) != _key(text)]
    close = next(((k, s) for k, s in shared if len(s) >= 4), None)
    novelty = (f"may not be new: wording overlaps {close[0]} ({', '.join(close[1][:4])})" if close
               else "no close wording match in what is held (word comparison only, not a judgement of novelty)")
    links = [k for k, s in shared if len(s) >= 2][:4]
    try:
        links += [m.pir_id for m in pir.tag_item({"title": text}, pir.load_pirs()).strong_matches]
    except (OSError, ValueError):
        log.warning("requirements unavailable")
    connection = (f"shares terms with {', '.join(dict.fromkeys(links))} (word match; the relationship is not established)" if links
                  else "no connection found by wording")
    out = {"novelty": novelty, "connection": connection}
    for aspect in ASPECTS:
        stated = (given or {}).get(aspect)
        # words only: a bare number or a rating is not a description
        if isinstance(stated, str) and len(re.findall(r"[A-Za-z]{3,}", stated)) >= 3:
            out[aspect] = f"{out[aspect]}; analyst: {_clean(stated, 240)}" if aspect in out else f"analyst: {_clean(stated, 240)}"
        else:
            out.setdefault(aspect, _NOT_ASSESSED)
    return out


# ── reading ───────────────────────────────────────────────────────────────────

def _decisions(records: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in records if r.get("type") == "decision"}


def _entry(key: str, kind: str, text: str, origin: str, status: str, **more) -> dict:
    return {"id": key, "kind": kind, "text": text, "origin": origin, "status": status, **more}


def entries(today: date, *, register: jd.Register | None = None, cases: ib.Store | None = None, path: Path | None = None,
            include_closed: bool = False) -> list[dict]:
    """The one agenda: requirements, then open cases, then questions, hypotheses and opportunities, newest first. An unreadable case
    register is stated as an entry, never silently left out."""
    out: list[dict] = []
    try:
        out += [_entry(p["id"], "requirement", p["question"], "requirement", "approved") for p in pir.load_pirs()]
    except (OSError, ValueError):
        out.append(_entry("REQUIREMENTS", "unavailable", "The requirements could not be read.", "platform", "unavailable"))
    try:
        cases = cases or ib.Store()
        texts = ib._cases(cases.records())
        latest = {v.id: v for v in cases.register.versions()}
        out += [_entry(k, "case", (texts.get(k) or {}).get("question") or "question not recorded", "case", "open case", state=v.state)
                for k, v in sorted(latest.items()) if (v.state != "closed" or include_closed)
                and not permissions.excluded_record(texts.get(k))]
    except Exception as exc:  # noqa: BLE001 - the rest of the agenda still stands
        log.warning("investigation cases unavailable: %s", type(exc).__name__)
        out.append(_entry("CASES", "unavailable", "The investigation cases could not be read.", "platform", "unavailable"))
    records = (register or store()).records()
    decided = _decisions(records)
    if discovery.discovery_enabled():
        try:
            for q in discovery.discovery_config()["strategic_questions"]:
                status = decided.get(q["id"], {}).get("status") or "unapproved"
                if include_closed or status not in ("closed", "declined"):
                    out.append(_entry(q["id"], "strategic", q["question"], "ai", status, domain=q["domain"]))
        except (OSError, ValueError, KeyError) as exc:
            log.warning("strategic questions unavailable: %s", type(exc).__name__)
            out.append(_entry("STRATEGIC", "unavailable", "The strategic questions could not be read.", "platform", "unavailable"))
    mine = {r["id"]: r for r in records if r.get("type") == "origin"}
    proposed = []
    for key, r in route.investigation_history(path or questions_path()).items():
        origin = "principal" if key in mine else "ai"
        status = decided.get(key, {}).get("status") or ("closed" if r.get("status") == "closed" else "unapproved")
        proposed.append(_entry(key, "question", str(r.get("question") or ""), origin, status, updated=str(r.get("updated") or ""),
                               sources=r.get("sources") or [], notes=str(r.get("next_step") or "")))
    for r in records:
        if r.get("type") == "entry":
            proposed.append(_entry(r["id"], r["kind"], r["text"], "ai", decided.get(r["id"], {}).get("status") or "unapproved",
                                   updated=r.get("run_date", ""), sources=r.get("sources") or [], value=r.get("value") or {},
                                   notes=r.get("notes") or ""))
    stale = (today - timedelta(days=STALE_DAYS)).isoformat()
    for item in proposed:
        if item["status"] == "unapproved" and item["updated"] and item["updated"] < stale:
            item["status"] = "stale"                       # an unadopted AI proposal does not stand for ever
    proposed.sort(key=lambda x: x.get("updated", ""), reverse=True)
    # an excluded publisher's material is never shown: in the entry itself, or in a judgement a hypothesis rests on
    barred = {r.get("id") for r in jd.Register().records() if r.get("id") and permissions.excluded_record(r)}
    proposed = [x for x in proposed if not permissions.excluded_record(x) and not barred & set(x.get("sources") or [])]
    return out + [x for x in proposed if include_closed or x["status"] not in ("closed", "declined", "stale")]


def _held(register: jd.Register, cases: ib.Store | None, judgements: jd.Register | None, path: Path) -> list[tuple[str, str]]:
    held = [(k, str(r.get("question") or "")) for k, r in route.investigation_history(path).items()]
    held += [(r["id"], r["text"]) for r in register.records() if r.get("type") == "entry"]
    if judgements is not None:
        held += [(k, str(j.get("assessment") or "")) for k, j in judgements.state()[0].items()]
    try:
        held += [(k, str(c.get("question") or "")) for k, c in ib._cases((cases or ib.Store()).records()).items()]
    except Exception as exc:  # noqa: BLE001
        log.warning("investigation cases unavailable: %s", type(exc).__name__)
    return held


# ── what a cycle leaves behind ────────────────────────────────────────────────

def _same_matter(a: str, b: str) -> bool:
    """Two questions that mostly use the same words are one: the analyst rewords a standing question from run to run."""
    one, two = _words(a), _words(b)
    shared = len(one & two)
    return _key(a) == _key(b) or (shared >= 4 and shared >= 0.6 * min(len(one), len(two)))


def expire_questions(today: date, path: Path, register: jd.Register) -> int:
    """Closes carried questions nobody adopted or touched for STALE_DAYS, so they cannot fill the list for ever. Questions the analyst
    wrote itself, the principal added or approved are left alone. The earlier lines stay."""
    from intelligence import agent

    kept = {r["id"] for r in register.records() if r.get("type") in ("origin", "decision") and r.get("status") != "closed"}
    stale = (today - timedelta(days=STALE_DAYS)).isoformat()
    old = [{**r, "status": "closed", "next_step": f"Expired unadopted after {STALE_DAYS} days.", "refs": []}
           for k, r in route.investigation_history(path).items()
           if r.get("status") != "closed" and k not in kept and r.get("next_step") == CARRIED_NOTE and str(r.get("updated")) < stale]
    for start in range(0, len(old), 8):                    # the writer takes eight at a time
        agent.keep_investigations(old[start:start + 8], {}, today, path)
    return len(old)


def unanswered_questions(draft: dict, path: Path) -> list[dict]:
    """The questions the final draft still asks. The cycle never searches these (only the researcher's and the challenger's questions
    are run), and they were discarded; carried as open questions, capped so the list cannot grow without end."""
    research = draft.get("research") if isinstance(draft.get("research"), dict) else {}
    history = route.investigation_history(path)
    seen = [str(r.get("question") or "") for r in history.values()]            # closed ones too: a closed question stays closed
    room = min(MAX_QUESTIONS_PER_CYCLE, MAX_OPEN_QUESTIONS - sum(r.get("status") != "closed" for r in history.values()))
    wanted = research.get("search")
    out: list[dict] = []
    for raw in wanted if isinstance(wanted, list) else []:
        question = _clean(raw, 300) if isinstance(raw, str) else ""
        if len(out) >= max(room, 0):
            break
        if len(question) >= 20 and not any(_same_matter(question, other) for other in seen):
            seen.append(question)
            out.append({"id": "", "question": question, "findings": "", "next_step": CARRIED_NOTE, "status": "open", "refs": []})
    return out


def discoveries(plan: dict, plan_view: dict, challenge: dict, challenge_view: dict) -> tuple[list[dict], int]:
    """(leads the researcher and challenger noted that cite evidence which states their names and figures, how many were refused).
    A lead needs no consequence to be kept. It stays an unchecked analyst lead: naming is checked, the claim is not."""
    from intelligence import agent  # the same grounding test the judgements must pass

    out, refused = [], 0
    for items, view in ((plan.get("leads"), plan_view), (challenge.get("missed"), challenge_view)):
        for raw in items if isinstance(items, list) else []:
            if not isinstance(raw, dict) or not (text := _clean(raw.get("what"), 300)):
                continue
            refs = raw.get("refs") if isinstance(raw.get("refs"), list) else []
            cited = [view[r] for r in refs if isinstance(r, str) and r in view and view[r].get("text")]
            corpus = " ".join(f"{c.get('publisher') or ''} {c.get('title') or ''} {c['text']} {c.get('published') or ''}" for c in cited)
            corpus += " " + agent._body_names(corpus, [str(c.get("url") or "") for c in cited])
            if not cited or agent._narrow(text, corpus)[1]:
                refused += 1
                continue
            out.append({"text": text, "why": _clean(raw.get("why_it_matters"), 300), "given": raw,
                        "sources": [c.get("url") or c.get("event_id") for c in cited]})
    return out, refused


def capture(*, draft: dict, view: dict, plan: dict, plan_view: dict, challenge: dict, challenge_view: dict, today: date,
            judgements: jd.Register | None = None, register: jd.Register | None = None, cases: ib.Store | None = None,
            path: Path | None = None) -> dict:
    """Keeps what one cycle raised: unanswered questions and discovery leads. Returns counts; zero is a valid result."""
    from intelligence import agent

    register, path = register or store(), path or questions_path()
    expire_questions(today, path, register)
    held = _held(register, cases, judgements, path)
    questions = agent.keep_investigations(unanswered_questions(draft, path), view, today, path)
    found, refused = discoveries(plan, plan_view, challenge, challenge_view)
    known = {r["id"] for r in register.records() if r.get("type") == "entry"}
    records = []
    for lead in found:
        key = _id("opportunity", lead["text"])
        if key in known or len(records) >= MAX_OPPORTUNITIES:
            continue
        known.add(key)
        records.append({"type": "entry", "id": key, "kind": "opportunity", "text": lead["text"], "run_date": today.isoformat(),
                        "sources": lead["sources"], "value": describe(lead["text"], held, lead["given"]),
                        "notes": "Unchecked analyst lead." + (f" Analyst's reason: {lead['why']}" if lead["why"] else "")})
        held.append((key, lead["text"]))
    if records:
        register.append(records)
    return {"questions": questions, "opportunities": len(records), "leads_refused": refused}


def keep_hypothesis(found: dict, judgement_ids: list[str], today: date, *, register: jd.Register | None = None) -> str:
    """Keeps a hypothesis that passed the agent's checks. Returns its id ('' when it is already held)."""
    register = register or store()
    text = _clean(found.get("statement") or found.get("claim"), 700)
    key = _id("hypothesis", text)
    if not text or any(r.get("id") == key and r.get("type") == "entry" for r in register.records()):
        return ""
    held = [(r["id"], r["text"]) for r in register.records() if r.get("type") == "entry"]
    value = describe(text, held)
    if found.get("alternative"):
        value["challenge"] = f"competing explanation stated: {_clean(found['alternative'], 240)}"
    register.append([{"type": "entry", "id": key, "kind": "hypothesis", "text": text, "run_date": today.isoformat(),
                      "sources": list(judgement_ids), "value": value, "indicators": list(found.get("indicators") or []),
                      "notes": "Analytical hypothesis to test; not a verified judgement."}])
    return key


# ── the principal's side ──────────────────────────────────────────────────────

def add(question: str, *, by: str, today: date, register: jd.Register | None = None, path: Path | None = None) -> str:
    """A question the principal puts on the agenda. It joins the agent's standing questions, so the next run sees it."""
    from intelligence import agent

    question, by, path = _clean(question, 300), _clean(by, 80), path or questions_path()
    if len(question) < 10 or not by:
        raise ValueError("a question and who adds it are required")
    register = register or store()
    agent.keep_investigations([{"question": question, "next_step": "Added by the principal.", "status": "open"}], {}, today, path)
    key = [k for k, r in route.investigation_history(path).items() if _key(str(r.get("question"))) == _key(question)
           and r.get("status") != "closed"][-1]
    register.append([{"type": "origin", "id": key, "by": by}, {"type": "decision", "id": key, "status": "approved", "by": by}])
    return key


def decide(key: str, decision: str, *, by: str, today: date, reason: str = "", register: jd.Register | None = None,
           cases: ib.Store | None = None, path: Path | None = None) -> None:
    """Approve, decline or close a question, hypothesis or opportunity. Declining or closing a question also stops the agent carrying
    it. Approval adopts it onto the agenda only."""
    from intelligence import agent

    register, path = register or store(), path or questions_path()
    if decision not in DECISIONS or not _clean(by, 80):
        raise ValueError("decision is approve, decline or close, by a named person")
    item = next((x for x in entries(today, register=register, cases=cases, path=path, include_closed=True) if x["id"] == key), None)
    if not item or item["kind"] not in ("question", "hypothesis", "opportunity", "strategic"):
        raise ValueError("only a question, hypothesis or opportunity on the agenda is decided here")
    register.append([{"type": "decision", "id": key, "status": DECISIONS[decision], "by": _clean(by, 80), "reason": _clean(reason, 300)}])
    if item["kind"] == "question" and decision != "approve":
        current = route.investigation_history(path)[key]
        agent.keep_investigations([{**current, "status": "closed", "refs": []}], {}, today, path)


def propose(key: str, terms: dict, *, by: str, today: date, register: jd.Register | None = None, cases: ib.Store | None = None,
            path: Path | None = None) -> str:
    """A commissioning proposal for one agenda item, through the existing proposal record. Returns its id."""
    from intelligence.commissioning import records as commissioned

    register = register or store()
    item = next((x for x in entries(today, register=register, cases=cases, path=path) if x["id"] == key), None)
    if not item or item["kind"] == "unavailable":
        raise ValueError("no such open item on the agenda")
    if not isinstance(terms, dict) or "question" in terms:
        raise ValueError("terms are an object without 'question': the question is the agenda item's own")
    draft = {**terms, "question": item["text"], **({"investigation": key} if item["kind"] == "case" else {})}
    proposal = commissioned.propose(draft, by=by)
    register.append([{"type": "proposed", "id": key, "proposal": proposal, "by": _clean(by, 80)}])
    return proposal


def question_decisions(register: jd.Register | None = None) -> dict[str, str]:
    """{agenda id: latest decided status}."""
    return {k: r.get("status", "") for k, r in _decisions((register or store()).records()).items()}


def discover_file(path: Path, *, delivered: Path | None = None, register: jd.Register | None = None) -> dict:
    """Discovery over held items in a JSON-lines file, honouring the principal's decisions on the strategic questions."""
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    text = Path(delivered).read_text(encoding="utf-8") if delivered else ""
    return discovery.discover(rows, delivered=text, decided=question_decisions(register))


def lines(today: date, **where) -> list[str] | None:
    """Delivery section for the integrator: None when the flag is off (output then unchanged) or nothing is proposed."""
    if not enabled():
        return None
    try:
        proposed = [x for x in entries(today, **where) if x["kind"] in ("question", "hypothesis", "opportunity")
                    and x["origin"] == "ai" and x["status"] == "unapproved"]
    except Exception as exc:  # noqa: BLE001 - an optional section never stops a brief
        log.warning("agenda unavailable: %s", type(exc).__name__)
        return None
    if not proposed:
        return None
    out = ["Proposed by the AI for the agenda (unapproved; optional to answer)."]
    out += [f"- {x['kind'].capitalize()} {x['id']}: {x['text']}" for x in proposed[:SHOWN]]
    if len(proposed) > SHOWN:
        out.append(f"- {len(proposed) - SHOWN} more on the agenda.")
    return [*out, f"- {NOTE}"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="intelligence.agenda")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").add_argument("--all", action="store_true")
    p = sub.add_parser("add")
    p.add_argument("question")
    p.add_argument("--by", required=True)
    p = sub.add_parser("decide")
    p.add_argument("id")
    p.add_argument("decision", choices=sorted(DECISIONS))
    p.add_argument("--by", required=True)
    p.add_argument("--reason", default="")
    p = sub.add_parser("discover")
    p.add_argument("items")
    p.add_argument("--delivered")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("propose")
    p.add_argument("id")
    p.add_argument("terms")
    p.add_argument("--by", required=True)
    args = ap.parse_args(argv)
    os.umask(0o077)
    today = datetime.now(jd.TZ).date()
    try:
        if args.cmd == "add":
            print(add(args.question, by=args.by, today=today))
        elif args.cmd == "decide":
            decide(args.id, args.decision, by=args.by, today=today, reason=args.reason)
        elif args.cmd == "discover":
            if not discovery.discovery_enabled():
                print(f"discovery is off ({discovery.DISCOVERY_FLAG})", file=sys.stderr)
                return 2
            try:
                result = discover_file(args.items, delivered=args.delivered)
            except OSError as exc:
                print(exc, file=sys.stderr)
                return 2
            print(json.dumps(result, indent=1) if args.json else "\n".join(discovery.discovery_lines(result)))
        elif args.cmd == "propose":
            from intelligence.commissioning import Refused
            try:
                print(propose(args.id, json.loads(Path(args.terms).read_text(encoding="utf-8")), by=args.by, today=today))
            except (Refused, OSError) as exc:
                print(f"refused: {exc}", file=sys.stderr)
                return 2
        else:
            for x in entries(today, include_closed=args.all):
                print(f"{x['id']} [{x['kind']}; {x['origin']}; {x['status']}] {x['text']}")
                for aspect, note in (x.get("value") or {}).items():
                    print(f"    {aspect}: {note}")
            print(NOTE)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
