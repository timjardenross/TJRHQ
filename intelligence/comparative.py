"""Comparative and developmental intelligence from held knowledge (flag ``PDB_P3_DEVELOPMENTAL``). No model, no research.

* ``candidates``: pairs of held assessments from different areas that share wording. A prompt to look, never a lesson.
* Transferability record: what must be written down before a lesson is treated as transferable, each lesson marked established,
  plausible or speculative; append-only, with a check by someone other than its author.
* Stated interests: only what the principal typed, with source, date and expiry, visible, editable and really deletable. Kept on this
  host; nothing here sends them anywhere. Nothing is inferred.
* One optional developmental item a week. Skipping or ignoring it changes nothing: selection reads what was offered, never what was
  done with it.

    python -m intelligence.comparative candidates
    python -m intelligence.comparative record FILE.json --author NAME
    python -m intelligence.comparative check ID pass|fail --by NAME [--note TEXT]
    python -m intelligence.comparative interests list
    python -m intelligence.comparative interests add "TEXT" --source TEXT [--exclude] [--days N]
    python -m intelligence.comparative interests edit ID [--text TEXT] [--days N]
    python -m intelligence.comparative interests remove ID
    python -m intelligence.comparative skip ITEM
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from core.security import public_agent_route as route
from intelligence import investigation_brief as ib
from intelligence import judgement_brief
from intelligence import judgements as jd

log = logging.getLogger("comparative")

FLAG = "PDB_P3_DEVELOPMENTAL"
DIR_ENV = "PDB_P3_COMPARATIVE_DIR"
STRENGTHS = ("established", "plausible", "speculative")
TEXT_FIELDS = ("question", "purpose", "existing_knowledge", "context", "conditions", "limits", "uncertainty")
LIST_FIELDS = ("similarities", "differences", "contrary_evidence", "failures", "successes")
EXPIRY_DAYS, SHARED_WORDS, MAX_CANDIDATES = 90, 3, 10
OPTIONAL = "Optional. Skip it or ignore it: nothing follows from that."
_COMMON = frozenset(["about", "after", "against", "assessment", "australia", "australian", "authority", "before", "being", "between", "could", "critical", "entities", "entity", "evidence", "from", "government", "have", "infrastructure", "into", "judgement", "more", "national", "other", "plausible", "recovery", "remains", "report", "resilience", "risk", "sector", "service", "services", "should", "system", "systems", "their", "there", "these", "this", "those", "through", "under", "whether", "which", "while", "within", "would", "operational", "organisation", "organisations", "provider", "providers", "disruption", "impact", "across", "because", "where"])


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def directory() -> Path:
    return Path(os.environ.get(DIR_ENV) or route.agent_dir() / "comparative")


def store() -> jd.Register:
    return jd.Register(directory())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in _COMMON}


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return " ".join(value.split())


# ── candidates from held knowledge ────────────────────────────────────────────

def held_knowledge(judgements: jd.Register | None = None, cases: ib.Store | None = None) -> list[dict]:
    """Reviewed judgements in force and the latest case assessments: what a comparison may start from."""
    judgements = judgements or jd.Register()
    passed = judgement_brief._failed_reviews(judgements.records())[1]
    out = [{**j, "origin": "judgement"} for k, j in judgements.state()[0].items() if k in passed]
    try:
        records = (cases or ib.Store()).records()
        for key in ib._cases(records):
            versions = ib._versions(records, key)
            if versions and (ib._review(records, key) or {}).get("facts") == "pass":
                out.append({**versions[-1], "origin": "case"})
    except Exception as exc:  # noqa: BLE001 - judgements alone still compare
        log.warning("cases unavailable: %s", type(exc).__name__)
    return out


def candidates(held: list[dict]) -> list[dict]:
    """Pairs from different areas (or a case and a judgement) sharing words that few other held items use. Crude by design: it only
    says where to look, and most pairs will not be worth comparing. Unscored."""
    items = sorted(held, key=lambda x: str(x.get("id")))
    words = {id(x): _words(f"{x.get('assessment') or ''} {x.get('key_assumption') or ''}") for x in items}
    used = Counter(w for found in words.values() for w in found)
    out = []
    for n, a in enumerate(items):
        for b in items[n + 1:]:
            if a["id"] == b["id"] or (a.get("area") == b.get("area") and a.get("origin") == b.get("origin")):
                continue
            shared = sorted(w for w in words[id(a)] & words[id(b)] if used[w] <= 2)
            if len(shared) >= SHARED_WORDS:
                out.append({"pair": [a["id"], b["id"]], "shared_terms": shared[:6], "strength": "speculative",
                            "basis": "shared wording only: something to examine, not a finding or a transferable lesson"})
    return out[:MAX_CANDIDATES]


# ── the transferability record ────────────────────────────────────────────────

def validate(draft: dict) -> dict:
    """The record, complete, or ValueError saying what is missing. A field with nothing to report says so and where it was looked for."""
    out = {key: _text(draft.get(key), key) for key in TEXT_FIELDS}
    for key in LIST_FIELDS:
        value = draft.get(key)
        if not isinstance(value, list) or not value:
            raise ValueError(f"{key} is required (if nothing was found, say so and where you looked)")
        out[key] = [_text(x, key) for x in value]
    evidence = draft.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("evidence is required")
    out["evidence"] = []
    for item in evidence:
        entry = {k: _text(item.get(k), f"evidence {k}") for k in ("ref", "source")}
        where = {k: str(item[k]) for k in ("url", "event_id", "record_id") if item.get(k)}
        if not where:
            raise ValueError("evidence needs a url, a stored report or a held record")
        out["evidence"].append({**entry, **where})
    sources = {e["ref"]: e["source"].casefold() for e in out["evidence"]}
    lessons = draft.get("lessons")
    if not isinstance(lessons, list) or not lessons:
        raise ValueError("at least one lesson is required")
    out["lessons"] = []
    for lesson in lessons:
        text, strength, refs = _text(lesson.get("text"), "lesson"), lesson.get("strength"), lesson.get("refs") or []
        if strength not in STRENGTHS:
            raise ValueError("each lesson is established, plausible or speculative")
        if not set(refs) <= set(sources):
            raise ValueError("a lesson cites this record's evidence")
        if strength == "established" and len({sources[r] for r in refs}) < 2:
            raise ValueError("an established lesson cites at least two different sources")
        if strength == "plausible" and not refs:
            raise ValueError("a plausible lesson cites evidence; without any it is speculative")
        out["lessons"].append({"text": text, "strength": strength, "refs": list(refs)})
    return out


def record(draft: dict, *, author: str, today: date, register: jd.Register | None = None) -> str:
    fields = validate(draft)
    key = f"T-{today:%Y%m%d}-{uuid.uuid4().hex[:6]}"
    (register or store()).append([{**fields, "type": "transferability", "id": key, "author": _text(author, "author"),
                                   "run_date": today.isoformat()}])
    return key


def records(register: jd.Register | None = None) -> list[dict]:
    """Every transferability record with its latest check ('' until one is made)."""
    rows = (register or store()).records()
    checks = {r["id"]: r for r in rows if r.get("type") == "check"}
    return [{**r, "check": (checks.get(r["id"]) or {}).get("result", ""), "checked_by": (checks.get(r["id"]) or {}).get("by", "")}
            for r in rows if r.get("type") == "transferability"]


def check(key: str, result: str, *, by: str, note: str = "", register: jd.Register | None = None) -> None:
    register = register or store()
    item = next((r for r in records(register) if r["id"] == key), None)
    if not item or result not in ("pass", "fail"):
        raise ValueError("check an existing record: pass or fail")
    if _text(by, "checker").casefold() == item["author"].casefold():
        raise ValueError("a record is not checked by its author")
    register.append([{"type": "check", "id": key, "result": result, "by": by.strip(), "note": note[:300]}])


# ── stated interests ──────────────────────────────────────────────────────────

def _interests_path() -> Path:
    return directory() / "interests.json"


def _load() -> list[dict]:
    try:
        return json.loads(_interests_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []                      # an unreadable or damaged file raises: it is never silently replaced by an empty list


def _save(items: list[dict]) -> None:
    path = _interests_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(items, handle, ensure_ascii=False, indent=1)
    os.replace(temporary, path)


def interests(today: date) -> list[dict]:
    return [{**i, "expired": i["expires"] < today.isoformat()} for i in _load()]


def add_interest(text: str, *, source: str, today: date, exclude: bool = False, days: int = EXPIRY_DAYS) -> str:
    if days < 1:
        raise ValueError("expiry is at least one day ahead")
    key = f"N-{uuid.uuid4().hex[:6]}"
    _save([*_load(), {"id": key, "text": _text(text, "text"), "kind": "exclusion" if exclude else "interest",
                      "source": _text(source, "source"), "added": today.isoformat(),
                      "expires": (today + timedelta(days=days)).isoformat()}])
    return key


def edit_interest(key: str, *, today: date, text: str | None = None, days: int | None = None) -> None:
    items = _load()
    item = next((i for i in items if i["id"] == key), None)
    if not item or (days is not None and days < 1):
        raise ValueError("edit an existing entry; expiry is at least one day ahead")
    if text is not None:
        item["text"] = _text(text, "text")
    if days is not None:
        item["expires"] = (today + timedelta(days=days)).isoformat()
    item["edited"] = today.isoformat()
    _save(items)


def remove_interest(key: str) -> None:
    items = _load()
    if not any(i["id"] == key for i in items):
        raise ValueError("no such entry")
    _save([i for i in items if i["id"] != key])


# ── one optional developmental item a week ────────────────────────────────────

def _week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def _pool(judgements: jd.Register | None, cases: ib.Store | None, register: jd.Register) -> list[dict]:
    """Independently checked comparisons first, then a competing explanation of a reviewed judgement. Nothing is invented to fill a week."""
    pool = []
    for r in records(register):
        if r["check"] == "pass":
            lines = [f"Comparison to consider: {r['question']}",
                     *(f"{x['strength'].capitalize()} lesson: {x['text']}" for x in r["lessons"]),
                     f"Important differences: {'; '.join(r['differences'])}", f"Contrary evidence: {'; '.join(r['contrary_evidence'])}",
                     f"Limits: {r['limits']} Uncertainty: {r['uncertainty']}",
                     f"Record {r['id']}, checked by {r['checked_by']}."]
            pool.append({"item": r["id"], "kind": "comparison", "lines": lines, "text": " ".join(lines)})
    for j in held_knowledge(judgements, cases):
        if j.get("competing_explanation") and j.get("assessment"):
            lines = [f"A view to test: {j['assessment']}", f"The competing explanation: {j['competing_explanation']}"]
            if j.get("key_assumption"):
                lines.append(f"It rests on: {j['key_assumption']}")
            lines.append(f"From {j['id']} (AI assessment).")
            pool.append({"item": f"C-{j['id']}", "kind": "challenge", "lines": lines, "text": " ".join(lines)})
    return pool


def weekly_item(today: date, *, judgements: jd.Register | None = None, cases: ib.Store | None = None,
                register: jd.Register | None = None) -> dict | None:
    """This week's offer, made once and then fixed. None when there is nothing warranted or it was skipped."""
    register = register or store()
    rows = register.records()
    offers = [r for r in rows if r.get("type") == "offer"]
    this = next((r for r in offers if r["week"] == _week(today)), None)
    if this:
        return None if any(r.get("type") == "skip" and r.get("item") == this["item"] for r in rows) else this
    live = [i for i in interests(today) if not i["expired"]]
    excluded = [w for i in live if i["kind"] == "exclusion" if (w := _words(i["text"]))]
    offered = {r["item"] for r in offers}
    pool = [p for p in _pool(judgements, cases, register) if p["item"] not in offered
            and not any(w <= _words(p["text"]) for w in excluded)]
    if not pool:
        return None

    def matching(item: dict) -> str:
        return next((i["text"] for i in live if i["kind"] == "interest" and _words(i["text"]) & _words(item["text"])), "")
    # comparisons before challenges; within a kind, one that touches a stated interest first. Nothing about past behaviour is read.
    chosen = min(pool, key=lambda p: (p["kind"] != "comparison", not matching(p), p["item"]))
    interest = matching(chosen)
    why = (f"Why this: it touches your stated interest '{interest}'." if interest
           else "Why this: from held assessments; not linked to any stated interest.")
    offer = {"type": "offer", "week": _week(today), "item": chosen["item"], "kind": chosen["kind"], "run_date": today.isoformat(),
             "lines": [*chosen["lines"], why]}
    register.append([offer])
    return offer


def weekly_lines(today: date, **where) -> list[str] | None:
    """Delivery section for the integrator (morning brief only): the week's item on the day it is offered, otherwise None. Off: None."""
    if not enabled():
        return None
    try:
        offer = weekly_item(today, **where)
    except Exception as exc:  # noqa: BLE001 - an optional section never stops a brief
        log.warning("developmental item unavailable: %s", type(exc).__name__)
        return None
    if not offer or offer["run_date"] != today.isoformat():
        return None
    return [f"- {x}" for x in [*offer["lines"], f"{OPTIONAL} To dismiss: skip {offer['item']}"]]


def skip(item: str, register: jd.Register | None = None) -> None:
    (register or store()).append([{"type": "skip", "item": _text(item, "item")}])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="intelligence.comparative")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates")
    p = sub.add_parser("record")
    p.add_argument("file")
    p.add_argument("--author", required=True)
    p = sub.add_parser("check")
    p.add_argument("id")
    p.add_argument("result", choices=["pass", "fail"])
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    sub.add_parser("skip").add_argument("item")
    p = sub.add_parser("interests").add_subparsers(dest="action", required=True)
    p.add_parser("list")
    a = p.add_parser("add")
    a.add_argument("text")
    a.add_argument("--source", required=True)
    a.add_argument("--exclude", action="store_true")
    a.add_argument("--days", type=int, default=EXPIRY_DAYS)
    a = p.add_parser("edit")
    a.add_argument("id")
    a.add_argument("--text")
    a.add_argument("--days", type=int)
    p.add_parser("remove").add_argument("id")
    args = ap.parse_args(argv)
    os.umask(0o077)
    today = datetime.now(jd.TZ).date()
    try:
        if args.cmd == "candidates":
            print(json.dumps(candidates(held_knowledge()), indent=1))
        elif args.cmd == "record":
            print(record(json.loads(Path(args.file).read_text(encoding="utf-8")), author=args.author, today=today))
        elif args.cmd == "check":
            check(args.id, args.result, by=args.by, note=args.note)
        elif args.cmd == "skip":
            skip(args.item)
        elif args.action == "add":
            print(add_interest(args.text, source=args.source, today=today, exclude=args.exclude, days=args.days))
        elif args.action == "edit":
            edit_interest(args.id, today=today, text=args.text, days=args.days)
        elif args.action == "remove":
            remove_interest(args.id)
        else:
            for i in interests(today):
                print(f"{i['id']} {i['kind']}{' (expired)' if i['expired'] else ''}: {i['text']} "
                      f"[source: {i['source']}; added {i['added']}; expires {i['expires']}]")
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
