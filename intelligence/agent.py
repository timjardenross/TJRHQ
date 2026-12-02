"""The autonomous intelligence agent: collect, analyse, research, verify, keep, hand to the brief.

Flags (all default OFF): ``PDB_AGENT_V1`` runs it on the scheduler; ``PDB_AGENT_PUBLISH`` lets it write the live judgement register,
which the morning and evening briefs already deliver. Without it everything goes to a shadow register and nothing the principal
receives changes.

It also searches the open web for what the stored evidence cannot answer, keeps the principal's accepted investigations current
with new append-only versions, and learns from captures the principal marks ``brief:`` or ``feedback:`` (those two designations only).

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
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from core.security import public_agent_route as route
from intelligence import investigation_brief as ib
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

# USD per million tokens (input, output including thinking), official pricing page 1 December 2026, matched against the model the
# provider says it served; first match wins. Flash 3.8 doubles on 1 January 2027. An unrecognised model is priced as the dearest.
_PRICES = (("carbon", (4.00, 20.00)), ("hydrogen", (1.50, 7.50)), ("pro", (2.00, 12.00)), ("flash", (0.75, 3.75)))


def cost(usage: list[dict]) -> dict:
    """Token counts as the provider reported them, priced at list. An estimate, not an invoice; search queries are counted apart."""
    total = {"calls": len(usage), "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "search_queries": 0, "models": {}}
    for u in usage:
        tokens = u.get("tokens") or {}
        read = int(tokens.get("prompt_eval_count") or 0)
        written = int(tokens.get("eval_count") or 0) + int(tokens.get("thoughts_token_count") or 0)
        model = str(tokens.get("model_version") or u.get("model") or "")
        price = next((p for name, p in _PRICES if name in model), (4.00, 20.00))
        total["input_tokens"] += read
        total["output_tokens"] += written
        total["usd"] += (read * price[0] + written * price[1]) / 1_000_000
        total["search_queries"] += int(u.get("searches") or 0)
        if u.get("searches_estimated"):
            total["search_queries_estimated"] = True               # at least one count is the reservation, not a reported figure
        if model:
            total["models"][model] = total["models"].get(model, 0) + 1
    total["usd"] = round(total["usd"], 4)
    return total


def recording(usage: list, profile: str):
    """The router call with a model profile, noting what each stage used."""
    def call(stage, today, ids, urls, draft=""):
        data = call_router(stage, today, ids, urls, draft, profile)
        usage.append({"stage": stage, "model": data.get("model"), "tokens": data.get("token_info"), "seconds":
                      round((data.get("duration_ms") or 0) / 1000), "searches": data.get("searches") if stage == "search" else 0,
                      **({"searches_estimated": True} if data.get("searches_estimated") else {})})
        return data
    return call


def call_router(stage: str, today: date, event_ids: list[str], urls: list[str], draft: str = "", profile: str = "flash") -> dict:
    base = os.environ.get("MODEL_ROUTER_URL", "http://127.0.0.1:8891").rstrip("/")
    if urllib.parse.urlsplit(base).hostname not in ("127.0.0.1", "localhost"):
        raise Unavailable("router is not local; not sent")
    headers = {"Content-Type": "application/json"}
    if os.environ.get("MODEL_ROUTER_AUTH_TOKEN", "").strip():
        headers["Authorization"] = "Bearer " + os.environ["MODEL_ROUTER_AUTH_TOKEN"].strip()
    body = {"stage": stage, "as_of": today.isoformat(), "event_ids": event_ids, "urls": urls, "draft": draft, "profile": profile}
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
    needs_evidence = stage in ("research", "assess", "challenge", "revise", "verify")
    if not data.get("response") or (needs_evidence and not isinstance(data.get("evidence"), dict)):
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
            return parse(str(data["response"])), str(data["response"]), data.get("evidence") or {}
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


def search_web(call, today: date, reply: str) -> list[str]:
    """Addresses found for the search questions in ``reply``. The router runs the searches and will only read what it found."""
    try:
        return [str(u) for u in call("search", today, [], [], reply).get("found") or []]
    except Unavailable as exc:
        log.warning("web search unavailable: %s", exc)
        return []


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


def _organisation(url: str) -> str:
    """The organisation an address belongs to: "apra" for www.apra.gov.au, "itnews" for www.itnews.com.au."""
    parts = [x for x in (urllib.parse.urlsplit(url).hostname or "").lower().split(".") if x != "www"]
    for n, part in enumerate(parts):
        if n and part in ("gov", "govt", "com", "org", "net", "co", "edu", "asn"):
            return parts[n - 1]
    return parts[-2] if len(parts) > 1 else "".join(parts)


def _government(url: str) -> bool:
    return (urllib.parse.urlsplit(url).hostname or "").lower().endswith((".gov.au", ".gov", ".govt.nz"))


def _source(ref: str, item: dict, events: dict[str, dict]) -> dict:
    event = events.get(item.get("event_id")) or {}
    name = str(item.get("publisher") or "")
    url = item.get("url") or event.get("url") or ""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    official = host in route.RESEARCH_HOSTS or _government(url) if item["kind"] == "page" else source_kind(name) == PRIMARY
    # one organisation is one origin however it was reached: a stored report and a web page of the same agency or outlet agree
    if item["kind"] == "page" or _government(url):
        publisher = publisher_family(_organisation(url))
    else:
        publisher = publisher_family(name, str(item.get("title") or ""))
    return {"ref": ref, "source": name, "url": url, "event_id": item.get("event_id"),
            "publication_date": str(item.get("published") or "")[:10], "title": str(item.get("title") or "")[:300],
            "summary": str(item.get("text") or "")[:600], "official": official, "publisher": publisher}


_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTH_NAMES) + r")\b", re.IGNORECASE)


def _dates_in(text: str) -> set[tuple[int, int]]:
    """Calendar days a text states, as (day, month): "6 November" is (6, 11). ISO dates are read as well."""
    found = {(int(d), _MONTH_NAMES.index(m.lower()) + 1) for d, m in _DAY_MONTH.findall(text)}
    return found | {(int(d), int(m)) for _y, m, d in re.findall(r"\b(20\d\d)-(\d{2})-(\d{2})\b", text)}


def _distinctive(sentence: str) -> set[str]:
    """Names, acronyms and figures in a sentence: what it asserts that a reader would check. The first word of a sentence is not one."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9+&'-]*|\d[\d,.]*", sentence)
    out = set()
    for n, w in enumerate(words):
        if w[0].isdigit() or (len(w) > 1 and w.isupper()) or (n and w[0].isupper() and w.lower() not in _STOPWORDS):
            out.add(re.sub(r"['’]s$", "", w.lower().rstrip(".,")))
    return out


def _ungrounded(text: str, corpus: str) -> list[str]:
    """The names, acronyms and figures in ``text`` that the corpus does not contain."""
    held = corpus.lower()
    return sorted(w for w in _distinctive(text) if w not in held)


_CONTENT = re.compile(r"[a-z]{5,}")


def _coverage(text: str, corpus: str) -> float:
    """The share of a sentence's substantive words (five letters or more, by their first five letters) that the corpus uses. A sentence that
    brings in verbs and objects its sources never used ("will prevent outages") scores low however well its names match."""
    held = {w[:5] for w in _CONTENT.findall(corpus.lower())}
    words = [w[:5] for w in _CONTENT.findall(text.lower()) if w not in _STOPWORDS]
    return sum(w in held for w in words) / len(words) if words else 1.0


def _relay_refs(facts: list[dict], usable: dict[str, dict], official: dict[str, bool]) -> set[str]:
    """Unofficial sources that add no independent support. Independence is a question about what a source adds, not about what it is
    called: an unofficial page cited for a fact whose every name and figure is already in an official source cited for the same fact only
    repeats that source. It counts separately when the fact carries something the official source does not, or when no official source
    is cited for the fact."""
    relays, independent = set(), set()
    for fact in facts:
        held = " ".join(usable[r]["text"] for r in fact["refs"] if official.get(r)).lower()
        wanted = _distinctive(fact["text"])
        for ref in fact["refs"]:
            if official.get(ref):
                continue
            (relays if held and all(w in held for w in wanted) else independent).add(ref)
    return relays - independent


def _cap(sources: list[dict], relayed: frozenset[str] | set[str] = frozenset()) -> tuple[str, str]:
    origins, official = checks.independent_origins([x for x in sources if x["ref"] not in relayed])
    level = "high" if official and origins >= 2 else "moderate" if official or origins >= 2 else "limited"
    return level, f"{origins} independent origin(s), {'official source present' if official else 'no official source'}"


# A negative claim about an agency whose material the agent could not read (barred or unavailable) is not an established absence.
_UNREADABLE_BODY = r"(?:ASD|ACSC|Australian Signals Directorate|Australian Cyber Security Centre|cyber\.gov\.au|OAIC)"
_NEGATIVE_ABOUT_BODY = re.compile(rf"(?:\b(?:no|not|none|nothing|neither|without)\b[^.;]{{0,120}}\b{_UNREADABLE_BODY}\b|"
                                  rf"\b{_UNREADABLE_BODY}\b[^.;]{{0,80}}\b(?:has|have|had|did|does)\s+not\b)", re.IGNORECASE)
_BODY_HOSTS = ("cyber.gov.au", "asd.gov.au", "oaic.gov.au")


def _clause_without_negative(text: str) -> str:
    """The text without a clause that denies something about an agency whose material was not read."""
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if _NEGATIVE_ABOUT_BODY.search(sentence):
            sentence = re.sub(r"(?:[,;]\s*)?(?:though|but|while|and|although)?\s*" + _NEGATIVE_ABOUT_BODY.pattern, "", sentence, flags=re.IGNORECASE).strip(" ,;")
            sentence = (sentence.rstrip(".") + ".") if sentence else ""
        if sentence:
            kept.append(sentence)
    return " ".join(kept)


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
        cited_text = " ".join(f"{usable[r]['text']} {usable[r].get('published', '')}" for r in refs)
        if _dates_in(text) - _dates_in(cited_text):
            continue                                                  # nor a calendar day (6 November) that none of them states
        facts.append({"text": text, "refs": refs})
        cited.update({r: usable[r] for r in refs})
    if not facts:
        return None, "no fact survives against what was read"
    held = _figures(" ".join(f"{i['text']} {i.get('published', '')}" for i in cited.values())) | {str(today.year), str(today.year + 1)}
    if stray := _figures(out["assessment"]) - held:
        return None, f"assessment states a figure not in its sources: {sorted(stray)[:3]}"
    # the assessment may name only what its evidence names: a name, acronym or figure that no cited source or carried fact contains is
    # ungrounded, however plausible. One missing item of a few is a slip the verifier narrows; a third or more is not carried.
    grounded = " ".join([*(f"{i.get('title') or ''} {i['text']}" for i in cited.values()), *(f["text"] for f in facts)])
    missing = _ungrounded(out["assessment"], grounded)
    if missing and len(missing) * 3 >= max(3, len(_distinctive(out["assessment"]))):
        return None, f"assessment names what its evidence does not: {missing[:4]}"
    read_bodies = any(h in str(i.get("url") or "") for i in cited.values() for h in _BODY_HOSTS)
    if not read_bodies:
        if _NEGATIVE_ABOUT_BODY.search(f"{out['assessment']} {out['reasoning']}"):
            return None, "assessment denies something about an agency whose material was not read"
        for k in ("uncertainty", "competing_explanation", "implications", "key_assumption"):
            if _NEGATIVE_ABOUT_BODY.search(out[k]):
                out[k] = _clause_without_negative(out[k])
        if "ASD" not in out["uncertainty"] and _NEGATIVE_ABOUT_BODY.search(str(raw.get("uncertainty") or "")):
            out["uncertainty"] = (out["uncertainty"] + " Australian Signals Directorate and Cyber Security Centre material was not available to the agent, so the absence of an Australian attribution is not established.").strip()
    short = {ref: f"E{n}" for n, ref in enumerate(cited, 1)}
    sources = [_source(short[ref], item, events) for ref, item in cited.items()]
    by_ref = {ref: src["official"] for ref, src in zip(cited, sources, strict=True)}
    relays = {short[r] for r in _relay_refs(facts, usable, by_ref) if r in short}
    cap, basis = _cap(sources, relays)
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
            "confidence_basis": basis}, ""


def _theme(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())[:12]


def _identify(raw: dict, open_: dict[str, dict]) -> tuple[dict | None, str]:
    """(the open judgement this draft updates, or None for a new one; a reason when the draft cannot be placed). A judgement is the same
    theme when its id's name part equals the draft's slug exactly. A supplied id that is open stands only if the slug, when given, agrees
    with it, and a slug that names a different open judgement is a conflict the code does not guess at. A supplied id that is not open is
    an invention: the slug decides, and with no slug the id's own name part does."""
    supplied, slug = str(raw.get("id") or ""), _theme(raw.get("slug"))
    def name_of(jid: object) -> str:
        return _theme(str(jid).split("-", 2)[-1])
    by_slug = next((j for j in open_.values() if slug and name_of(j["id"]) == slug), None)
    if supplied in open_:
        if slug and name_of(supplied) != slug:
            return None, "the draft's id and slug name different judgements; not placed"
        return open_[supplied], ""
    if by_slug:
        return by_slug, ""
    if supplied and not slug:
        return next((j for j in open_.values() if name_of(j["id"]) == name_of(supplied) and name_of(supplied)), None), ""
    return None, ""


def apply(draft: dict, draft_view: dict, verdicts: dict, verify_view: dict, events: dict[str, dict], open_: dict[str, dict],
          today: date, placed: dict[int, str] | None = None) -> tuple[list[dict], list[str], list[str]]:
    """(register records, issued ids, why anything was not carried). A judgement with no verdict is not carried."""
    by_index = {r.get("index"): r for r in verdicts.get("results") or [] if isinstance(r, dict)}
    records, issued, notes = [], [], []
    new = 0
    for n, raw in enumerate([j for j in draft.get("judgements") or [] if isinstance(j, dict)]):
        prior, conflict = _identify(raw, open_)
        if conflict:
            notes.append(f"{str(raw.get('assessment'))[:60]}: {conflict}")
            continue
        expiring = prior and str(prior.get("review_by")) <= (today + timedelta(days=3)).isoformat()
        if prior and raw.get("change") == "unchanged" and not expiring:
            continue                                                  # nothing new: the standing version is not rewritten
        verdict = by_index.get(n) or {}
        if verdict.get("verdict") == "pass" and verdict.get("unsupported"):
            fields, why = None, f"verification passed it while naming unsupported claims: {str(verdict.get('unsupported'))[:200]}"
        elif verdict.get("verdict") == "pass":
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
        if placed is not None:
            placed[n] = jid
    retire_ok = {r.get("index") for r in verdicts.get("retire_results") or [] if isinstance(r, dict) and r.get("verdict") == "pass"}
    for n, item in enumerate(draft.get("retire") or []):
        if n not in retire_ok:
            if isinstance(item, dict) and item.get("id"):
                notes.append(f"{item.get('id')}: retirement not verified")
            continue
        if isinstance(item, dict) and item.get("id") in open_ and item.get("id") not in issued:
            records.append({"type": "retire", "id": item["id"], "run_date": today.isoformat(), "by": "agent",
                            "reason": str(item.get("reason") or "")[:300]})
    return records, issued, notes


_AGENT_NOTE = re.compile(r" (?:Revised|Facts added) \d{4}-\d{2}-\d{2} by the agent;[^.]*\.$")


def maintain_accepted(draft: dict, draft_view: dict, verdicts: dict, events: dict, today: date, store: ib.Store) -> tuple[list, list]:
    """New append-only versions of accepted investigations, only where verified new facts exist. Returns (updated ids, why not).
    The earlier versions stay; a version the agent wrote says the principal has not reviewed it."""
    passed = {r.get("index") for r in verdicts.get("update_results") or [] if isinstance(r, dict) and r.get("verdict") == "pass"}
    current = {i["id"] for i in route.accepted_investigations(store.assessments.path)}
    updated, notes = [], []
    for n, raw in enumerate([u for u in draft.get("accepted_updates") or [] if isinstance(u, dict)]):
        key = str(raw.get("id") or "")
        if key not in current or key in updated:
            continue
        if n not in passed:
            notes.append(f"{key}: update did not pass verification")
            continue
        prior = ib._versions(store.records(), key)[-1]
        held = {" ".join(str(f.get("text")).split()).casefold() for f in prior.get("facts") or []}
        evidence = [dict(e) for e in prior.get("evidence") or []]
        facts, used = [], {e.get("ref") for e in evidence}
        refs: dict[str, str] = {}
        for fact in raw.get("facts") or []:
            text = " ".join(_TAG.sub("[withheld]", str(fact.get("text") or "")).split())
            cited = [r for r in fact.get("refs") or [] if draft_view.get(r, {}).get("kind") in ("report", "page")]
            sources = [_source(r, draft_view[r], events) for r in cited]
            sources = [s for s in sources if s["url"]]
            if not text or text.casefold() in held or not sources:
                continue
            if _figures(text) - _figures(" ".join(f"{draft_view[r]['text']} {draft_view[r].get('published', '')}" for r in cited)):
                continue
            for s in sources:
                if s["url"] not in refs:
                    refs[s["url"]] = next(f"G{i}" for i in range(1, 999) if f"G{i}" not in used)
                    used.add(refs[s["url"]])
                    evidence.append({"ref": refs[s["url"]], "source": s["source"], "url": s["url"],
                                     "publication_date": s["publication_date"], "check": f"read by the agent {today}"})
            facts.append({"text": text, "refs": [refs[s["url"]] for s in sources], "verified_by": "second model pass",
                          "check": "against the cited source, not human"})
        if not facts:
            notes.append(f"{key}: no new verified fact")
            continue
        effect = raw.get("effect") if raw.get("effect") in ("unchanged", "strengthened", "weakened") else "unchanged"
        wording = " ".join(_TAG.sub("[withheld]", str(raw.get("assessment") or "")).split())
        revised = effect != "unchanged" and len(wording) > 40 and not (
            _figures(wording) - _figures(" ".join([prior["assessment"], *[f["text"] for f in [*prior["facts"], *facts]]])))
        doubt = " ".join(str(raw.get("uncertainty") or "").split()) if revised else ""
        note = f" {'Revised' if revised else 'Facts added'} {today} by the agent; you have not reviewed this version."
        version = {**prior, "assessment": wording if revised else prior["assessment"], "change": effect,
                   "change_reason": " ".join(str(raw.get("development") or "new reporting").split())[:300],
                   "uncertainty": (doubt or _AGENT_NOTE.sub("", prior["uncertainty"])) + note,
                   "facts": [*prior["facts"], *facts], "evidence": evidence,
                   "review_by": max(str(prior.get("review_by") or ""), (today + timedelta(days=REVIEW_DAYS)).isoformat())}
        try:
            number = ib.assess(store, version, actor="pdb-agent", today=today)
            ib.review(store, key, number, facts="pass", reasoning="pass", by="second model pass")
        except ValueError as exc:
            notes.append(f"{key}: {exc}")
            continue
        updated.append(key)
    return updated, notes


def learn(call, today: date, sb_request) -> int:
    """Turns newly marked feedback captures into lasting preferences. Returns how many preferences changed."""
    home = route.private(route.agent_dir())
    seen_path, path = home / "feedback.seen", home / "preferences.txt"
    seen = set(seen_path.read_text(encoding="utf-8").split()) if seen_path.exists() else set()
    try:
        rows = sb_request("captured_items", "or=(raw_text.ilike.brief*,raw_text.ilike.feedback*)"
                          f"&captured_at=gte.{today - timedelta(days=30)}&select=id,raw_text&order=captured_at.asc&limit=100")
    except Exception as exc:  # noqa: BLE001 - learning must not stop the cycle
        log.warning("feedback unavailable: %s", type(exc).__name__)
        return 0
    new = [str(r["id"]) for r in rows if str(r["id"]) not in seen and route.FEEDBACK_MARK.match(str(r.get("raw_text") or ""))]
    new = new[:route.MAX_FEEDBACK]
    if not new:
        return 0
    try:
        reply, _, _ = _ask(call, "learn", today, new, [], "")
    except Unavailable as exc:
        log.warning("feedback not learned this run: %s", exc)
        return 0
    text = path.read_text(encoding="utf-8") if path.exists() else _SEED_PREFERENCES
    remove = {str(x).strip("- ").strip() for x in reply.get("remove") or []}
    lines = [x for x in text.splitlines() if x.strip("- ").strip() not in remove]
    added = [" ".join(_TAG.sub("", str(x)).split())[:300] for x in reply.get("add") or []][:8]
    added = [x for x in added if x and f"- {x}" not in lines]
    path.write_text("\n".join([*lines, *(f"- {x}" for x in added)]) + "\n", encoding="utf-8")
    path.chmod(0o600)
    seen_path.write_text("\n".join(sorted(seen | set(new))) + "\n", encoding="utf-8")
    return len(added) + (len(text.splitlines()) - len(lines))


def _norm_question(text: object) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).split())


def keep_investigations(items: list, view: dict, today: date, path: Path) -> int:
    """Records the analyst's standing questions. Identity comes from the whole history, not the window the prompt shows: a supplied id that
    exists keeps it, the same question (however worded or repeated in one reply) is the same investigation, and only a new question gets a
    new id. A line is written when anything about it changed, including its sources."""
    history = route.investigation_history(path)
    same = {_norm_question(r.get("question")): key for key, r in history.items() if r.get("status") != "closed"}
    pending: dict[str, dict] = {}
    n = 0
    for item in [i for i in items or [] if isinstance(i, dict) and str(i.get("question") or "").strip()][:8]:
        key = str(item.get("id") or "")
        if key not in history and key not in pending:
            key = same.get(_norm_question(item.get("question")), "")
        if not key:
            n += 1
            key = f"I-{today:%Y%m%d}-{n}-{os.urandom(2).hex()}"
        record = {"id": key, "updated": today.isoformat(), "status": "closed" if item.get("status") == "closed" else "open",
                  **{k: _TAG.sub("[withheld]", str(item.get(k) or ""))[:600] for k in ("question", "findings", "next_step")},
                  "sources": [view[r].get("url") or view[r].get("event_id") for r in item.get("refs") or [] if r in view]}
        before = pending.get(key) or history.get(key)
        if before and all(before.get(k) == record[k] for k in ("status", "question", "findings", "next_step", "sources")):
            continue                                       # nothing about it changed: the standing line is not rewritten
        pending[key] = record
        if record["status"] == "open":
            same[_norm_question(record["question"])] = key
    if pending:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        data = "\n".join(json.dumps(r) for r in pending.values()) + "\n"
        with path.open("a+b") as handle:
            handle.seek(0, os.SEEK_END)
            torn = handle.tell() > 0 and (handle.seek(-1, os.SEEK_END), handle.read(1))[1] != b"\n"
            handle.seek(0, os.SEEK_END)
            handle.write((("\n" if torn else "") + data).encode("utf-8"))
    return len(pending)


# ── one cycle ─────────────────────────────────────────────────────────────────

def _wanted(reply: dict) -> dict:
    return reply.get("research") if isinstance(reply.get("research"), dict) else {}


def gather(events: dict, evidence_set, *, today: date, sb_request, call) -> dict:
    """The researcher's pass: what to look at, and the reading and searching it asks for."""
    ids = select_events(evidence_set)
    plan, plan_text, plan_view = _ask(call, "research", today, ids, [], "")
    wanted = _wanted(plan)
    ids = list(dict.fromkeys(ids + (more := history_ids(wanted.get("history") or [], sb_request))))[:route.MAX_RECORDS]
    found = search_web(call, today, plan_text) if wanted.get("search") else []
    asked = research_urls(wanted.get("read") or [], plan_view, events)
    # candidates, best first: what was asked for, then the search results by authority and readability. The route reads down the list until
    # route.MAX_PAGES pages are in hand, so a page that cannot be read gives its place to the next
    urls = list(dict.fromkeys([*asked[:route.MAX_PAGES // 2], *route.rank_candidates(found)]))[:route.MAX_CANDIDATES]
    gaps = [" ".join(_TAG.sub("[withheld]", str(g)).split())[:120] for g in plan.get("gaps") or [] if str(g).strip()][:5]
    researched = {"gaps": gaps, "asked_to_read": len(asked), "history": len(more), "questions": [str(q)[:200] for q in wanted.get("search") or []][:8],
                  "found": list(found)}
    return {"ids": ids, "urls": urls, "plan": plan, "researched": researched}


class PartialCommit(RuntimeError):
    """The register was not written after investigation versions already were. Nothing is deleted to undo that: the versions are
    append-only evidence, and operations roll back or keep them knowingly."""


_STOPWORDS = frozenset({"this", "that", "these", "those", "with", "from", "into", "over", "under", "about", "after", "before", "while", "which",
                        "their", "there", "where", "other", "than", "have", "been", "will", "would", "could", "should", "must", "also", "more",
                        "most", "such", "only", "both", "each", "within", "across", "through"})


_TODAY_WORD = re.compile(r"\b(?:today|this (?:morning|afternoon|evening)|overnight|just now)\b,?\s*", re.IGNORECASE)


def _claims(raw: object, placed: dict[int, str]) -> list[tuple[str, list[str]]]:
    """(claim, judgement ids it rests on). The editor returns claims, each naming the judgements (by their index) it summarises. Plain text
    names none and is not used: a claim that cannot say what it rests on cannot be checked against it. An index that is not an issued
    judgement cites nothing."""
    out: list[tuple[str, list[str]]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and str(item.get("claim") or "").strip():
                ids = [placed[i] for i in item.get("judgements") or [] if isinstance(i, int) and i in placed]
                out.append((" ".join(_TAG.sub("[withheld]", str(item["claim"])).split()), ids))
    return out


def _build_executive(raw: object, placed: dict[int, str], records: list[dict], standing: int, limit: int = 1400) -> tuple[str, list[str]]:
    """(the executive, why any claim was dropped). Every claim must cite judgements issued in this run and may contain only names, acronyms,
    figures and calendar days that those judgements (their text, facts, watch dates and evidence) contain: the executive summarises verified
    analysis and adds nothing. "Today" is not used for an event: the date comes from the cited evidence and is attached to the claim, and a
    denial about an agency whose material was not read is removed. Claims are kept in order up to the length limit, whole."""
    by_id = {r["id"]: r for r in records if r.get("type") == "judgement"}
    kept, dropped, used = [], [], 0
    for claim, ids in _claims(raw, placed):
        cited = [by_id[i] for i in ids if i in by_id]
        if not cited:
            dropped.append(f"no cited judgement: {claim[:60]}")
            continue
        fields = ("assessment", "reasoning", "key_assumption", "uncertainty", "competing_explanation", "australian_relevance", "implications",
                  "facts", "evidence", "indicators")
        corpus = " ".join(json.dumps({k: r.get(k) for k in fields}, ensure_ascii=False) for r in cited)
        claim = _TODAY_WORD.sub("", claim).strip()
        claim = claim[:1].upper() + claim[1:]
        if _NEGATIVE_ABOUT_BODY.search(claim):
            claim = _clause_without_negative(claim)
        missing = _ungrounded(claim, corpus)
        if missing and (len(missing) * 3 >= max(3, len(_distinctive(claim))) or any(m[0].isdigit() or m.isupper() for m in missing)):
            dropped.append(f"not in the cited judgements ({missing[:3]}): {claim[:60]}")
            continue
        if _dates_in(claim) - _dates_in(corpus):
            dropped.append(f"date not in the cited judgements: {claim[:60]}")
            continue
        if (share := _coverage(claim, corpus)) < 0.7:
            dropped.append(f"wording not found in the cited judgements ({share:.0%}): {claim[:60]}")
            continue
        dates = sorted({str(e.get("publication_date") or "")[:10] for r in cited for e in r.get("evidence") or [] if e.get("publication_date")})
        if claim and dates and not _dates_in(claim):
            claim = f"{claim.rstrip('.')} (source dated {', '.join(dates[:2])})."
        if claim and used + len(claim) + 1 <= limit:
            kept.append(claim)
            used += len(claim) + 1
    if kept and standing:
        kept.append(f"{standing} earlier judgement(s) stand unchanged below.")
    return " ".join(kept), dropped



def _whole_sentences(text: str, limit: int) -> str:
    """The text, cut at a sentence end when it is too long: never mid-sentence."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    if end > 0:
        return cut[:end + 1]
    return text if len(text) <= 2 * limit else ""      # one long sentence: kept whole or left out, never cut (a cut could drop its caveat)


def cycle(events_list: list[dict], evidence_set, *, register: jd.Register, today: date, sb_request, call=call_router,
          store: ib.Store | None = None, gathered: dict | None = None, keep: bool = True) -> dict:
    """One full pass: research -> analysis -> challenge -> revision -> verification -> executive synthesis. Writes to ``register``
    and the investigations. A failed challenge or revision keeps the analyst's draft; nothing is carried without verification."""
    events = {str(e["id"]): e for e in events_list}
    learned = learn(call, today, sb_request) if keep else 0
    if gathered is None:
        gathered = gather(events, evidence_set, today=today, sb_request=sb_request, call=call)
    ids, urls, plan = list(gathered["ids"]), list(gathered["urls"]), gathered["plan"]
    researched = {**gathered["researched"], "found": list(gathered["researched"]["found"])}

    draft, text, view = _ask(call, "assess", today, ids, urls, "")
    challenge: dict = {}
    if draft.get("judgements"):
        try:
            challenge, challenge_text, _ = _ask(call, "challenge", today, ids, urls, text)
            tests = search_web(call, today, challenge_text) if _wanted(challenge).get("search") else []
            researched["found"] = list(dict.fromkeys([*researched["found"], *tests]))
            wider = list(dict.fromkeys([*tests[:5], *urls]))[:route.MAX_PAGES]
            draft, text, view = _ask(call, "revise", today, ids, wider, challenge_text)
            urls = wider
        except Unavailable as exc:
            log.warning("challenge round incomplete, analyst draft kept: %s", exc)
            challenge = {**challenge, "incomplete": str(exc)[:200]}
    researched["read"] = sorted({i.get("url") for i in view.values() if i.get("kind") == "page"})

    open_, _ = register.state()
    verdicts, verdict_text, verify_view = {}, "", {}
    if draft.get("judgements") or draft.get("accepted_updates") or draft.get("retire"):
        verdicts, verdict_text, verify_view = _ask(call, "verify", today, ids, urls, text)
    placed: dict[int, str] = {}
    records, issued, notes = apply(draft, view, verdicts, verify_view, events, open_, today, placed)
    executive = ""
    if issued:
        try:
            summary, _, _ = _ask(call, "synthesise", today, [], [], verdict_text)
            executive, unsupported = _build_executive(summary.get("executive"), placed, records, len([j for j in open_ if j not in issued]))
            if unsupported:
                notes.append(f"executive: {len(unsupported)} claim(s) removed: {unsupported[0]}")
        except Unavailable as exc:
            log.warning("no executive synthesis: %s", exc)
        carried = " ".join(json.dumps(r, ensure_ascii=False) for r in records if r["type"] == "judgement")
        if _figures(executive) - _figures(carried) - {str(today.year), str(today.day)}:  # today's date is not a figure
            notes.append("executive synthesis withheld: it states a figure the judgements do not")
            executive = ""
    records += jd.expire(open_, {r["id"] for r in records}, today)
    status = "ok" if issued else "abstained"
    records.append({"type": "run", "run_date": today.isoformat(), "status": status,
                    "outcome": "completed" if issued else "drafts_rejected" if notes else "model_abstention",
                    "detail": "autonomous agent", "issued": issued, "abstentions": [], "gaps": researched.get("gaps") or [], **({"executive": executive} if executive else {})})
    # the investigations first, then the register last: a failure before the register is written leaves the register as it was
    mine = route.agent_dir() / "investigations.jsonl"
    kept, updated, held_back = 0, [], []
    try:
        kept = keep_investigations(draft.get("investigations"), view, today, mine) if keep else 0
        updated, held_back = maintain_accepted(draft, view, verdicts, events, today, store) if store else ([], [])
        register.append(records)
    except Exception as exc:
        if kept or updated:
            raise PartialCommit(f"register not written; already appended: {kept} agent investigation line(s), accepted-investigation "
                                f"versions for {updated}: {type(exc).__name__}") from exc
        raise
    return {"gathered": gathered, "status": status, "issued": issued, "executive": executive, "accepted_updated": updated, "not_carried": [*notes, *held_back],
            "researched": researched, "leads": plan.get("leads"), "challenge": challenge, "investigations": kept,
            "preferences_learned": learned, "evidence_sent": len(ids),
            "verification": [{"index": r.get("index"), "verdict": r.get("verdict"), "problems": str(r.get("problems") or "")[:200]}
                             for r in (verdicts.get("results") or []) if isinstance(r, dict)]}


def _target(publish: bool) -> jd.Register:
    live = jd.Register()
    if publish:
        return live
    shadow = route.agent_dir() / "shadow"
    shadow.mkdir(parents=True, exist_ok=True, mode=0o700)
    # every shadow run starts from the live register, as the real run will: earlier shadow output must not pile up as twins
    if live.path.exists():
        shutil.copy(live.path, shadow / "register.jsonl")
    else:
        (shadow / "register.jsonl").unlink(missing_ok=True)
    return jd.Register(shadow)


def _investigation_store(publish: bool) -> ib.Store:
    live = ib.directory()
    if publish:
        return ib.Store(live)
    shadow = route.private(route.agent_dir() / "shadow" / "investigations")
    for old in shadow.glob("*"):                                   # a fresh copy of the live files, never the last shadow run's
        if old.is_file():
            old.unlink()
    for path in live.glob("*"):
        if path.is_file() and path.name != ib.DETAIL_FILE:
            shutil.copy(path, shadow / path.name)
    return ib.Store(shadow)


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
        usage: list[dict] = []
        profile = os.environ.get("PDB_AGENT_PROFILE", "")
        profile = profile if profile in ("mixed", "challenge") else "flash"
        started = time.monotonic()
        try:
            read = be.load_events(cb._sb_request, hours=WINDOW_HOURS)
            events = jd.current_events(read, now)
            if not events:
                raise Unavailable("no events could be read")
            evidence_set = be.build_evidence(events, window_hours=WINDOW_HOURS)
            register, store = _target(publish), _investigation_store(publish)
            result.update(cycle(events, evidence_set, register=register, today=today, sb_request=cb._sb_request, store=store,
                                call=recording(usage, profile)))
            result.pop("gathered", None)
            result["section"] = judgement_brief.section_lines(today, register)
            result["investigation_section"] = ib.section_lines(today, cb._sb_request, store)
        except Exception as exc:  # noqa: BLE001 - a failed run leaves the standing judgements and the briefs as they are
            log.error("agent run failed: %s: %s", type(exc).__name__, exc)
            result["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        # recorded for failed runs too: what was spent was spent
        result.update(profile=profile, usage=usage, cost=cost(usage), seconds=round(time.monotonic() - started))
        record = route.private(home / "runs") / f"{now:%Y%m%dT%H%M%S}.json"
        record.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        record.chmod(0o600)
    log.info("agent run: %s issued=%s published=%s", result["status"], result.get("issued"), publish)
    return result


def compare_profiles(events: list[dict], evidence_set, *, today: date, sb_request, make_call=recording) -> dict:
    """Six roles with the stronger model where judgement forms, against the faster model throughout, on the SAME gathered
    evidence. Writes only scratch copies under the agent directory: nothing it produces is carried, published or remembered."""
    results: dict = {}
    gathered, research_usage = None, []
    by_id = {str(e["id"]): e for e in events}
    for profile in route.COMPARE_PROFILES:
        scratch = route.private(route.agent_dir() / "compare" / profile)
        shutil.rmtree(scratch)
        route.private(scratch / "investigations")
        live = jd.Register()
        if live.path.exists():
            shutil.copy(live.path, scratch / "register.jsonl")
        for path in ib.directory().glob("*"):
            if path.is_file() and path.name != ib.DETAIL_FILE:
                shutil.copy(path, scratch / "investigations" / path.name)
        usage: list[dict] = []
        call, started = make_call(usage, profile), time.monotonic()
        if gathered is None:
            gathered = gather(by_id, evidence_set, today=today, sb_request=sb_request, call=make_call(research_usage, "flash"))
        register, store = jd.Register(scratch), ib.Store(scratch / "investigations")
        try:
            result = cycle(events, evidence_set, register=register, today=today, sb_request=sb_request, call=call, store=store,
                           gathered=gathered, keep=False)
            result.pop("gathered", None)
            result["section"] = judgement_brief.section_lines(today, register)
            result["investigation_section"] = ib.section_lines(today, sb_request, store)
        except Exception as exc:  # noqa: BLE001 - one profile failing must not lose the other
            result = {"status": "unavailable", "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        results[profile] = {**result, "usage": usage, "cost": cost(usage), "seconds": round(time.monotonic() - started)}
    results["research"] = {"usage": research_usage, "cost": cost(research_usage), "found": gathered["researched"]["found"],
                           "questions": gathered["researched"]["questions"]}
    return results


def run_compare() -> dict:
    from intelligence import brief_evidence as be
    from intelligence import captains_brief as cb

    now = datetime.now(timezone.utc)
    events = jd.current_events(be.load_events(cb._sb_request, hours=WINDOW_HOURS), now)
    results = compare_profiles(events, be.build_evidence(events, window_hours=WINDOW_HOURS), today=now.astimezone(jd.TZ).date(),
                               sb_request=cb._sb_request)
    record = route.private(route.agent_dir() / "runs") / f"compare-{now:%Y%m%dT%H%M%S}.json"
    record.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    record.chmod(0o600)
    return {"written": str(record), **{p: {k: results[p].get(k) for k in ("status", "issued", "cost", "error")} for p in route.COMPARE_PROFILES}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="intelligence.agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run")
    sub.add_parser("compare")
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
    if args.command == "compare":
        print(json.dumps(run_compare(), indent=1, ensure_ascii=False))
        return 0
    result = run_live()
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if result["status"] in ("ok", "abstained") else 1


if __name__ == "__main__":
    sys.exit(main())
