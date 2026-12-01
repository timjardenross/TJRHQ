"""The autonomous intelligence agent: collect, analyse, research, verify, keep, hand to the brief.

Flags (all default OFF): ``PDB_AGENT_V1`` runs it on the scheduler; ``PDB_AGENT_PUBLISH`` lets it write the live judgement register,
which the morning and evening briefs already deliver. Without it everything goes to a shadow register and nothing the principal
receives changes.

The model is reached only through the router's ``pdb-agent`` route, which reads the evidence itself. Verification is a second model
pass told to disprove the draft. Code protects the evidence and nothing more: every fact cites something that was actually read, a
figure that is not in its sources is not carried, and confidence cannot exceed what the independent origins support.

    python -m intelligence.agent run
    python -m intelligence.agent feedback "Lead with what changed"
"""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from core.security import public_agent_route as route
from intelligence import judgement_brief
from intelligence import judgement_checks as checks
from intelligence import judgements as jd
from intelligence.weekly_evidence import PRIMARY, publisher_family, source_kind

log = logging.getLogger("pdb_agent")

FLAG, PUBLISH_FLAG = "PDB_AGENT_V1", "PDB_AGENT_PUBLISH"
WINDOW_HOURS, MAX_PER_SOURCE, MAX_NEW, MAX_OPEN, REVIEW_DAYS = 72, 6, 3, 9, 14
_LEVELS = ("limited", "moderate", "high")
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_TAG = re.compile(r"<[A-Z_]+>")
_SEED_PREFERENCES = """# What the principal wants from the product. One preference per line. No personal, medical or employer information.
- Executive assessment first, then concise key judgements with implications.
- Report material developments and changes, then what to watch; standing matters only by exception.
- Analysis over aggregation: significance, context, history, shared dependencies, cross-sector effects and forward risk.
- Keep material uncertainty and implications, written concisely rather than cut.
- One consolidated coverage and confidence statement; do not repeat caveats item by item beyond what each judgement needs.
- Broad resilience coverage, not only finance: essential services, telecommunications, energy, cyber, supply chains, government.
- Never let rule-based sections and analytical judgements contradict each other.
"""


def enabled(env: dict | None = None, flag: str = FLAG) -> bool:
    return str((env if env is not None else os.environ).get(flag, "")).strip().lower() in ("1", "true", "yes", "on")


class Unavailable(RuntimeError):
    """No usable reply. Standing judgements stay as they are."""


# ── the model, through the router only ────────────────────────────────────────

def call_router(stage: str, today: date, event_ids: list[str], urls: list[str], draft: str = "") -> dict:
    base = os.environ.get("MODEL_ROUTER_URL", "http://127.0.0.1:8891").rstrip("/")
    if urllib.parse.urlsplit(base).hostname not in ("127.0.0.1", "localhost"):
        raise Unavailable("router is not local; not sent")
    headers = {"Content-Type": "application/json"}
    if os.environ.get("MODEL_ROUTER_AUTH_TOKEN", "").strip():
        headers["Authorization"] = "Bearer " + os.environ["MODEL_ROUTER_AUTH_TOKEN"].strip()
    body = {"stage": stage, "as_of": today.isoformat(), "event_ids": event_ids, "urls": urls, "draft": draft}
    request = urllib.request.Request(f"{base}/api/model/{route.TASK}", data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=1500) as resp:  # nosec B310 - local router only, checked above
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        try:
            why = str(json.loads(exc.read()).get("error"))[:200]
        except Exception:  # noqa: BLE001 - an unreadable error body adds nothing
            why = ""
        raise Unavailable(f"{stage}: HTTP {exc.code} {why}") from exc
    except Exception as exc:
        raise Unavailable(f"{stage}: {type(exc).__name__}") from exc
    if not data.get("response") or not isinstance(data.get("evidence"), dict):
        raise Unavailable(f"{stage}: empty reply")
    return data


def parse(text: str) -> dict:
    body = text.strip()
    start, end = body.find("{"), body.rfind("}")
    try:
        out = json.loads(body[start:end + 1])
    except ValueError as exc:
        raise Unavailable("reply was not JSON") from exc
    if not isinstance(out, dict):
        raise Unavailable("reply was not an object")
    return out


def _ask(call, stage: str, *args) -> tuple[dict, str, dict]:
    """(parsed reply, exact reply text, evidence view). One retry: rails and provider fail now and then."""
    for attempt in (1, 2):
        try:
            data = call(stage, *args)
            return parse(str(data["response"])), str(data["response"]), data["evidence"]
        except Unavailable as exc:
            if attempt == 2:
                raise
            log.warning("retrying after: %s", exc)
    raise Unavailable(stage)


# ── what to look at ───────────────────────────────────────────────────────────

def select_events(evidence_set) -> list[str]:
    """Public-source report ids, most consequential incidents first, no publisher crowding out the rest."""
    chosen: list[str] = []
    per_source: dict[str, int] = {}
    for inc in evidence_set.incidents:                    # already ordered by priority, urgency and recency
        if not all(jd.public_source(r)[0] for r in inc.reports):
            continue
        for r in inc.reports[:3]:
            source = str(r.get("source_name") or "")
            if per_source.get(source, 0) >= MAX_PER_SOURCE:
                continue
            per_source[source] = per_source.get(source, 0) + 1
            chosen.append(str(r.get("report_id")))
            if len(chosen) >= route.MAX_RECORDS - 10:     # room left for history the agent asks for
                return chosen
    return chosen


def history_ids(terms: list, sb_request, limit: int = 10) -> list[str]:
    """Earlier reporting held in the store that mentions a phrase the agent asked about. Nothing leaves the platform here."""
    allowed = set(route.base.allowlist())
    found: list[str] = []
    for term in terms[:5]:
        words = " ".join(re.findall(r"[A-Za-z0-9]{2,}", str(term))[:4])
        if len(words) < 4:
            continue
        try:
            rows = sb_request("intelligence_events", "raw_title=ilike." + urllib.parse.quote(f"*{words.replace(' ', '*')}*")
                              + "&select=event_id,source_id,suppressed&order=collected_at.desc&limit=8")
        except Exception as exc:  # noqa: BLE001 - history is additive
            log.warning("history unavailable: %s", type(exc).__name__)
            return found[:limit]
        found += [str(r["event_id"]) for r in rows if str(r.get("source_id")) in allowed and not r.get("suppressed")]
    return list(dict.fromkeys(found))[:limit]


def research_urls(wanted: list, view: dict, events: dict[str, dict]) -> list[str]:
    urls = []
    for ref in wanted:
        item = view.get(str(ref)) or {}
        url = item.get("url") or (events.get(item.get("event_id")) or {}).get("url") or ""
        if route.permitted(url):
            urls.append(url)
    return list(dict.fromkeys(urls))[:route.MAX_PAGES]


# ── evidence protection ───────────────────────────────────────────────────────

def _figures(text: str) -> set[str]:
    return {f.replace(",", "").rstrip(".") for f in _FIGURE.findall(text)}


def _source(ref: str, item: dict, events: dict[str, dict]) -> dict:
    event = events.get(item.get("event_id")) or {}
    name = str(item.get("publisher") or "")
    official = item["kind"] == "page" or source_kind(name) == PRIMARY
    return {"ref": ref, "source": name, "url": item.get("url") or event.get("url") or "", "event_id": item.get("event_id"),
            "publication_date": str(item.get("published") or "")[:10], "title": str(item.get("title") or "")[:300],
            "summary": str(item.get("text") or "")[:600], "official": official,
            "publisher": publisher_family(name, str(item.get("title") or "")) if item["kind"] == "report" else name}


def _cap(sources: list[dict]) -> tuple[str, str]:
    origins, official = checks.independent_origins(sources)
    level = "high" if official and origins >= 2 else "moderate" if official or origins >= 2 else "limited"
    return level, f"{origins} independent origin(s), {'official source present' if official else 'no official source'}"


def protect(raw: dict, view: dict, events: dict[str, dict], today: date) -> tuple[dict | None, str]:
    """(register fields, "") or (None, reason)."""
    texts = ("assessment", "reasoning", "key_assumption", "uncertainty", "competing_explanation", "australian_relevance",
             "implications", "change_reason")
    out = {k: " ".join(_TAG.sub("[withheld]", str(raw.get(k) or "")).split()) for k in texts}
    if raw.get("area") not in jd.AREAS:
        return None, "no valid area"
    if any(len(out[k]) < 15 for k in ("assessment", "reasoning", "key_assumption", "uncertainty", "implications")):
        return None, "incomplete"
    usable = {ref: item for ref, item in view.items() if item.get("kind") in ("report", "page")}
    facts, cited = [], {}
    for fact in raw.get("facts") or []:
        refs = [r for r in (fact.get("refs") or []) if r in usable] if isinstance(fact, dict) else []
        text = " ".join(_TAG.sub("[withheld]", str(fact.get("text") or "") if isinstance(fact, dict) else "").split())
        if not refs or not text:
            continue
        held = _figures(" ".join(f"{usable[r]['text']} {usable[r].get('published', '')}" for r in refs))
        if _figures(text) - held:
            continue                                                  # a figure its sources do not contain is not carried
        facts.append({"text": text, "refs": refs})
        cited.update({r: usable[r] for r in refs})
    if not facts:
        return None, "no fact survives against what was read"
    held = _figures(" ".join(f"{i['text']} {i.get('published', '')}" for i in cited.values())) | {str(today.year), str(today.year + 1)}
    if stray := _figures(out["assessment"]) - held:
        return None, f"assessment states a figure not in its sources: {sorted(stray)[:3]}"
    short = {ref: f"E{n}" for n, ref in enumerate(cited, 1)}
    sources = [_source(short[ref], item, events) for ref, item in cited.items()]
    cap, basis = _cap(sources)
    asked = raw.get("confidence") if raw.get("confidence") in _LEVELS else "limited"
    indicators = []
    for i in raw.get("indicators") or []:
        try:
            by = date.fromisoformat(str(i["check_by"]))
        except (KeyError, TypeError, ValueError):
            continue
        if today <= by <= today + timedelta(days=90):
            indicators.append({"indicator": str(i.get("indicator"))[:200], "threshold": str(i.get("threshold"))[:200],
                               "check_by": by.isoformat()})
    return {**out, "area": raw["area"], "facts": [{"text": f["text"], "refs": [short[r] for r in f["refs"]]} for f in facts],
            "evidence": sources, "indicators": indicators[:3], "connection": None,
            "confidence": _LEVELS[min(_LEVELS.index(asked), _LEVELS.index(cap))],
            "confidence_basis": f"{basis}; checked by a second model pass, not human verified"}, ""


def apply(draft: dict, draft_view: dict, verdicts: dict, verify_view: dict, events: dict[str, dict], open_: dict[str, dict],
          today: date) -> tuple[list[dict], list[str], list[str]]:
    """(register records, issued ids, why anything was not carried). A judgement with no verdict is not carried."""
    by_index = {r.get("index"): r for r in verdicts.get("results") or [] if isinstance(r, dict)}
    records, issued, notes = [], [], []
    new = 0
    for n, raw in enumerate([j for j in draft.get("judgements") or [] if isinstance(j, dict)]):
        prior = open_.get(str(raw.get("id") or ""))
        expiring = prior and str(prior.get("review_by")) <= (today + timedelta(days=3)).isoformat()
        if prior and raw.get("change") == "unchanged" and not expiring:
            continue                                                  # nothing new: the standing version is not rewritten
        verdict = by_index.get(n) or {}
        if verdict.get("verdict") == "pass":
            fields, why = protect(raw, draft_view, events, today)
        elif verdict.get("verdict") == "revise" and isinstance(verdict.get("judgement"), dict):
            fields, why = protect({**raw, **verdict["judgement"]}, verify_view, events, today)
        else:
            fields, why = None, f"verification: {str(verdict.get('problems') or 'no verdict')[:200]}"
        if fields is None:
            notes.append(f"{str(raw.get('assessment'))[:80]}: {why}")
            continue
        if prior:
            jid = prior["id"]
        else:
            if new >= MAX_NEW or len(open_) + new >= MAX_OPEN:
                notes.append("open-judgement limit reached")
                continue
            new += 1
            slug = re.sub(r"[^A-Z0-9]", "", str(raw.get("slug") or "").upper())[:12] or "ITEM"
            jid = f"J-{today:%Y%m%d}-{slug}"
            while jid in open_ or jid in issued:
                jid += "X"
        change = raw.get("change") if prior and raw.get("change") in jd.CHANGES else "new" if not prior else "unchanged"
        records.append({"type": "judgement", "id": jid, "run_date": today.isoformat(),
                        "first_issued": (prior or {}).get("first_issued", today.isoformat()), "change": change,
                        "review_by": (today + timedelta(days=REVIEW_DAYS)).isoformat(), "author": "pdb-agent", **fields})
        records.append({"type": "review", "id": jid, "facts": "pass", "reasoning": "pass",
                        "by": "second model pass (not human)", "note": str(verdict.get("problems") or "")[:300]})
        issued.append(jid)
    for item in draft.get("retire") or []:
        if isinstance(item, dict) and item.get("id") in open_ and item.get("id") not in issued:
            records.append({"type": "retire", "id": item["id"], "run_date": today.isoformat(), "by": "agent",
                            "reason": str(item.get("reason") or "")[:300]})
    return records, issued, notes


def keep_investigations(items: list, view: dict, today: date, path: Path) -> int:
    held = {r["id"] for r in route.investigations(path)}
    lines, n = [], 0
    for item in [i for i in items or [] if isinstance(i, dict) and str(i.get("question") or "").strip()][:8]:
        key = str(item.get("id") or "")
        if key not in held:
            n += 1
            key = f"I-{today:%Y%m%d}-{n}-{os.urandom(2).hex()}"
        lines.append(json.dumps({"id": key, "updated": today.isoformat(), "status": "closed" if item.get("status") == "closed" else "open",
                                 **{k: _TAG.sub("[withheld]", str(item.get(k) or ""))[:600] for k in ("question", "findings", "next_step")},
                                 "sources": [view[r].get("url") or view[r].get("event_id") for r in item.get("refs") or [] if r in view]}))
    if lines:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    return len(lines)


# ── one cycle ─────────────────────────────────────────────────────────────────

def cycle(events_list: list[dict], evidence_set, *, register: jd.Register, today: date, sb_request, call=call_router) -> dict:
    """One full pass. Writes to ``register`` and the investigations file. Raises Unavailable if the model could not be used."""
    events = {str(e["id"]): e for e in events_list}
    ids = select_events(evidence_set)
    draft, text, view = _ask(call, "assess", today, ids, [], "")
    urls: list[str] = []
    wanted = draft.get("research") if isinstance(draft.get("research"), dict) else {}
    more = history_ids(wanted.get("history") or [], sb_request)
    urls = research_urls(wanted.get("read") or [], view, events)
    researched = {"pages": len(urls), "history": len(more)}
    if urls or more:
        wider = list(dict.fromkeys(ids + more))[:route.MAX_RECORDS]
        try:
            draft, text, view = _ask(call, "assess", today, wider, urls, "")
            ids = wider
        except Unavailable as exc:
            log.warning("research round failed, first draft kept: %s", exc)
            urls = []
    open_, _ = register.state()
    records, issued, notes = [], [], []
    if draft.get("judgements"):
        verdicts, _, verify_view = _ask(call, "verify", today, ids, urls, text)
        records, issued, notes = apply(draft, view, verdicts, verify_view, events, open_, today)
    else:
        records, issued, notes = apply(draft, view, {}, {}, events, open_, today)
    touched = {r["id"] for r in records}
    records += jd.expire(open_, touched, today)
    status = "ok" if issued else "abstained"
    records.append({"type": "run", "run_date": today.isoformat(), "status": status,
                    "outcome": "completed" if issued else "drafts_rejected" if notes else "model_abstention",
                    "detail": "autonomous agent", "issued": issued, "abstentions": []})
    register.append(records)
    kept = keep_investigations(draft.get("investigations"), view, today, route.agent_dir() / "investigations.jsonl")
    return {"status": status, "issued": issued, "not_carried": notes, "researched": researched, "investigations": kept,
            "evidence_sent": len(ids)}


def _target(publish: bool) -> jd.Register:
    live = jd.Register()
    if publish:
        return live
    shadow = route.agent_dir() / "shadow"
    shadow.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not (shadow / "register.jsonl").exists() and live.path.exists():
        shutil.copy(live.path, shadow / "register.jsonl")
    return jd.Register(shadow)


def run_live(*, publish: bool | None = None) -> dict:
    """Scheduler entry point. Reads the same evidence as the morning brief. Never raises."""
    from intelligence import brief_evidence as be
    from intelligence import captains_brief as cb

    publish = enabled(flag=PUBLISH_FLAG) if publish is None else publish
    home = route.private(route.agent_dir())
    if not (home / "preferences.txt").exists():
        (home / "preferences.txt").write_text(_SEED_PREFERENCES, encoding="utf-8")
    now = datetime.now(timezone.utc)
    today = now.astimezone(jd.TZ).date()
    result: dict = {"status": "unavailable", "published": publish, "at": now.isoformat(timespec="seconds")}
    with (home / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {**result, "status": "already running"}
        try:
            read = be.load_events(cb._sb_request, hours=WINDOW_HOURS)
            events = jd.current_events(read, now)
            if not events:
                raise Unavailable("no events could be read")
            evidence_set = be.build_evidence(events, window_hours=WINDOW_HOURS)
            register = _target(publish)
            result.update(cycle(events, evidence_set, register=register, today=today, sb_request=cb._sb_request))
            result["section"] = judgement_brief.section_lines(today, register)
        except Exception as exc:  # noqa: BLE001 - a failed run leaves the standing judgements and the briefs as they are
            log.error("agent run failed: %s: %s", type(exc).__name__, exc)
            result["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        record = route.private(home / "runs") / f"{now:%Y%m%dT%H%M%S}.json"
        record.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        record.chmod(0o600)
    log.info("agent run: %s issued=%s published=%s", result["status"], result.get("issued"), publish)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="intelligence.agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run")
    sub.add_parser("feedback").add_argument("preference")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if args.command == "feedback":
        home = route.agent_dir()
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = home / "preferences.txt"
        text = path.read_text(encoding="utf-8") if path.exists() else _SEED_PREFERENCES
        path.write_text(f"{text.rstrip()}\n- {' '.join(args.preference.split())[:300]}\n", encoding="utf-8")
        print(f"{len(route.preferences(path))} preference(s) will be applied")
        return 0
    os.umask(0o077)                                          # a hand run keeps everything it writes private
    result = run_live()
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if result["status"] in ("ok", "abstained") else 1


if __name__ == "__main__":
    sys.exit(main())
