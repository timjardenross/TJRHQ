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

Flags ``PDB_P3_AGENDA`` (keep questions, hypotheses and leads between runs; see ``intelligence.agenda``) and
``PDB_P3_REQUIRE_MANDATE`` are default OFF. With either on, no model or search call is sent without a live mandate
(``PDB_P3_MANDATE_ID`` and ``PDB_P3_MANDATE_PURPOSE``) and the router's ``PDB_P3_ROUTER_REQUIRE_MANDATE`` declared on. The router alone
reserves and books each metered call; the agent only checks.

A mandated run investigates the approved question only. The agent sends the mandate id; the router reads the question, scope and
exclusions from the approved record. It is never published (decision D2), keeps its judgements in the mandate's own register, and a run
that completes cleanly records its own outcome, marked as recorded by the platform and not verified.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from core.security import public_agent_route as route
from intelligence import agenda, judgement_brief
from intelligence import investigation_brief as ib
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
    if os.environ.get("PDB_P3_MANDATE_ID", "").strip():            # set together with the router's PDB_P3_ROUTER_REQUIRE_MANDATE
        body.update(mandate_id=os.environ["PDB_P3_MANDATE_ID"].strip(), purpose=os.environ.get("PDB_P3_MANDATE_PURPOSE", "").strip())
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


_PAYMENT_STOP = re.compile(r"\b402\b|payment required|monthly ceiling|mandate ceiling|paid authority", re.IGNORECASE)


def payment_stopped(exc: Exception) -> bool:
    """A billing stop (402) or the delegated spend ceiling: a retry cannot help and must not be made."""
    return bool(_PAYMENT_STOP.search(str(exc)))


def _ask(call, stage: str, *args) -> tuple[dict, str, dict]:
    """(parsed reply, exact reply text, evidence view). One retry: rails and provider fail now and then."""
    for attempt in (1, 2):
        try:
            data = call(stage, *args)
            return parse(str(data["response"])), str(data["response"]), data.get("evidence") or {}
        except Unavailable as exc:
            if attempt == 2 or payment_stopped(exc):
                raise
            log.warning("retrying after: %s", exc)
    raise Unavailable(stage)


# ── authority to spend ────────────────────────────────────────────────────────

MANDATE_FLAG = "PDB_P3_REQUIRE_MANDATE"
ROUTER_MANDATE_FLAG = "PDB_P3_ROUTER_REQUIRE_MANDATE"       # the router's own switch: it reserves and books every call it sends
_ACCOUNTS = {"model": ("gemini", "paid"), "search": ("tavily", "primary")}      # the accounts the router books to; it has no other


class MandateRefused(RuntimeError):
    """No authority to spend: nothing is sent."""


def mandate_required() -> bool:
    # a mandate named to a router that enforces one makes the run an investigation, whatever else is set
    named = enabled(flag=ROUTER_MANDATE_FLAG) and bool(os.environ.get("PDB_P3_MANDATE_ID", "").strip())
    return enabled(flag=MANDATE_FLAG) or agenda.enabled() or named


def _commissioning():
    try:
        from intelligence import commissioning
    except Exception as exc:  # no commissioning, no research
        raise MandateRefused(f"commissioning is not available ({type(exc).__name__})") from exc
    return commissioning


class Mandate:
    """The agent's authority check for one run. It NEVER reserves or settles: the router does that, once per metered call. Before each
    call the mandate, purpose, account, limits and ledger are checked again; after a call that gave no usable reply nothing more is sent."""

    def __init__(self):
        if not enabled(flag=ROUTER_MANDATE_FLAG):
            raise MandateRefused(f"router enforcement is not declared on ({ROUTER_MANDATE_FLAG}): calls would not be booked")
        self.api = _commissioning()
        # the same two values call_router sends, so what is checked here is what the router enforces
        self.id = os.environ.get("PDB_P3_MANDATE_ID", "").strip()
        self.purpose = os.environ.get("PDB_P3_MANDATE_PURPOSE", "").strip()
        if not self.id or not self.purpose:
            raise MandateRefused("no mandate named" if not self.id else "no purpose named")
        self.stopped = ""
        self.check("research")
        try:
            self.api.check_new_run(self.id)
            from intelligence.commissioning import records
            approved = records.live_mandate(self.id)             # to read the result against; never sent: the router reads its own
            self.terms = {k: approved[k] for k in ("question", "scope", "exclusions")}
        except Exception as exc:
            raise MandateRefused(str(exc)[:200]) from exc

    def check(self, stage: str) -> None:
        search = stage == "search"
        provider, account = _ACCOUNTS["search" if search else "model"]
        try:
            self.api.check(self.id, purpose=self.purpose, provider=provider, account=account,
                           units=route.TAVILY_MAX_CREDITS if search else 0)
        except Exception as exc:  # authority that cannot be established is no authority
            raise MandateRefused(f"not authorised for {provider}: {type(exc).__name__}: {str(exc)[:160]}") from exc

    def guard(self, call):
        def guarded(stage, *args):
            if self.stopped:
                raise Unavailable(f"{stage}: not sent after {self.stopped}")
            try:
                self.check(stage)
            except MandateRefused as exc:
                raise Unavailable(f"{stage}: mandate refused, not sent: {exc}") from exc
            try:
                return call(stage, *args)
            except BaseException as exc:
                # HTTP 400: the router rejected the request before sending anything. Anything else may have been charged: no retry
                if not str(exc).startswith(f"{stage}: HTTP 400"):
                    self.stopped = f"a failed call ({str(exc)[:200]})"
                raise
        return guarded

    def report(self) -> dict:
        return {"id": self.id, "purpose": self.purpose, "booked_by": "router", "stopped": self.stopped}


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


def search_web(call, today: date, reply: str, ran: list | None = None) -> list[str]:
    """Addresses found for the search questions in ``reply``. The router runs the searches and will only read what it found.
    ``ran`` collects the number of searches the router says it made."""
    try:
        data = call("search", today, [], [], reply)
        if ran is not None:
            ran.append(int(data.get("searches") or 0))
        return [str(u) for u in data.get("found") or []]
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
_MONTH_ABBREV = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTH_WORD = "|".join([*_MONTH_NAMES, *_MONTH_ABBREV])
_DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + _MONTH_WORD + r")\b", re.IGNORECASE)
_MONTH_DAY = re.compile(r"\b(" + _MONTH_WORD + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?!\d)", re.IGNORECASE)
_NUMERIC_DATE = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](?:\d{2}|\d{4})\b")


def _month_number(name: str) -> int:
    name = name.lower()
    return _MONTH_NAMES.index(name) + 1 if name in _MONTH_NAMES else _MONTH_ABBREV[name]


def _dates_in(text: str) -> set[tuple[int, int]]:
    """Calendar days a text states, as (day, month): "6 November", "November 6", "6 Nov", "6/11/2026" and ISO dates are all read."""
    found = {(int(d), _month_number(m)) for d, m in _DAY_MONTH.findall(text)}
    found |= {(int(d), _month_number(m)) for m, d in _MONTH_DAY.findall(text)}
    found |= {(int(d), int(m)) for d, m in _NUMERIC_DATE.findall(text) if 1 <= int(m) <= 12}
    return found | {(int(d), int(m)) for _y, m, d in re.findall(r"\b(20\d\d)-(\d{2})-(\d{2})\b", text)}


_LOWER_NAMES = frozenset({"nbn", "iinet", "ebay", "tpg", "aapt", "asx", "apra", "asic", "accc", "acma", "ato", "aemo", "aemc", "rba", "acsc",
                          "asd", "oaic", "nab", "anz", "cba", "wbc", "bom", "csiro", "abs", "ndis", "cisa", "nist", "enisa", "imf", "oecd"})


def _distinctive(sentence: str) -> set[str]:
    """Names, acronyms and figures in a sentence: what it asserts that a reader would check. The first word of a sentence is not one
    (see ``_opens_with_unheld_name``). A capital in any script counts, dotted acronyms ("U.S.") are read whole, and so are well-known
    Australian bodies written in lower case."""
    out = {re.sub(r"\.", "", m).lower() for m in re.findall(r"\b(?:[^\W\d_a-z]\.){2,}", sentence)}
    sentence = _UNIT_SPACED.sub(lambda m: m.group(1) + "%", _clean(sentence))
    words = re.findall(r"[^\W\d_][\w+&'-]*|\$?\d[\d,.]*" + _UNITS + r"(?![\w])", sentence)
    for n, w in enumerate(words):
        if (w.lstrip("$")[:1].isdigit() or (len(w) > 1 and w.isupper()) or (n and w[0].isupper() and w.lower() not in _STOPWORDS)
                or (w.islower() and (w in _LOWER_NAMES or w in _NUMBER_WORDS or (len(w) > 4 and w.endswith("fold")))) or any(c.isupper() for c in w[1:]) or (len(w) > 1 and not w.isascii() and w[0].isupper())):
            out.add(re.sub(r"['’]s$", "", (w.replace(",", "") if w.lstrip("$")[:1].isdigit() else w).lower().rstrip(".,")))
    return out


_GENERIC = frozenset({"act", "acts", "board", "bank", "council", "government", "minister", "department", "authority", "commission", "committee",
                      "framework", "standard", "rules", "australian", "australia", "commonwealth", "federal", "state", "national"})
_UNITS = r"(?:bn|mn|bp|m|k|b|%|x|-?fold|st|nd|rd|th|am|pm)?"
_UNIT_SPACED = re.compile(r"(\d)\s*(?:per\s?cent|percent)\b", re.IGNORECASE)
_TOKEN = re.compile(r"\$?\d[\d,]*(?:\.\d+)?" + _UNITS + r"(?![\w])|[^\W\d_][\w+&'-]*")


def _tokens(corpus: str) -> set[str]:
    """The corpus as whole lower-case tokens, with the possessive stripped and each part of a hyphenated word added. A name is held only
    as a token: "asic" is not held by "basic", nor "origin" by "original"."""
    out = set()
    corpus = _UNIT_SPACED.sub(lambda m: m.group(1) + "%", _clean(corpus))
    for raw in _TOKEN.findall(corpus.lower()):
        word = re.sub(r"['’]s$", "", raw.replace(",", "") if raw.lstrip("$")[:1].isdigit() else raw).rstrip(".")
        out.add(word)
        out.update(part for part in re.split(r"[-/]", word) if part)
    out.update(re.sub(r"\.", "", m).lower() for m in re.findall(r"\b(?:[^\W\d_a-z]\.){2,}", corpus))
    return out


def _held(word: str, tokens: set[str]) -> bool:
    """The word, or its plain inflection (plural, -ed, -ing) with a stem of four or more letters, is a token of the corpus. A short stem is
    not enough: "iss" is not "is" nor "ford" "for"."""
    stems = {word, *(word.removesuffix(x) for x in ("s", "es", "ed", "d", "ing"))}
    return any(stem in tokens for stem in stems if stem == word or len(stem) >= 4)


def _ungrounded(text: str, corpus: str) -> list[str]:
    """The names, acronyms and figures in ``text`` that the corpus does not contain as whole tokens (a generic institutional noun is
    not a name)."""
    tokens = _tokens(corpus)
    return sorted(w for w in _distinctive(text) if w not in _GENERIC and not _held(w, tokens))


_CONTRAST = re.compile(
    r"\b(?:however|but|although|though|yet|unless|despite|except|whereas|nevertheless|nonetheless|conversely|otherwise|rather|instead|"
    r"not|no|never|cannot|nothing|none|neither|nor|hardly|unlikely|unclear|uncertain|unknown|may|might|only|solely|confined|limited|without|lack|"
    r"fail\w*|ineffective|revoked|paused|suspended|delayed|withdrawn|cancel\w*|reversed?|declin\w*|disput\w*|disagree\w*|depends?|risk|"
    r"opposite|contrary|suggests?\s+otherwise|other\s+way|remains?\s+to\s+be\s+seen)\b|n't", re.IGNORECASE)
_LEANS = re.compile(r"(?:^|[,;:]\s*|[\"'(\[\u201c]\s*)(?:however|but|although|though|yet|nevertheless|nonetheless|conversely|instead|still|also|and|or|so|"
                    r"thus|therefore|hence|meanwhile|otherwise|this|that|these|those|it|they|such)\b", re.IGNORECASE)
_ANAPHOR = re.compile(r"\b(?:this|these|those|such|thus|therefore|hence|consequently|otherwise|even so|as a result|in response|nonetheless|still|"
                      r"which|same|above|below|he|she|his|her)\b", re.IGNORECASE)
_BACK_REFERENCE = re.compile(r"\b(?:it|its|this|these|those|they|them|their|such|he|she|same|above|below)\b", re.IGNORECASE)
_NUMBER_WORDS = frozenset({"quadrupled", "quadruple", "quintupled", "quintuple", "tenfold", "twofold", "threefold", "two", "three", "twos", "threes", "twice", "thrice", "dozens", "doubling", "halved", "trebled", "quartered", "sixties",
                           "eleventh", "twelfth", "thirteenth", "fifteenth", "twentieth", "thirtieth", "hundredth", "four", "five", "six", "seven", "eight", "nine", "ten", "fours", "fives", "sixes", "sevens", "eights", "nines", "tens",
                           "third", "thirds", "fourth", "fifth", "fifths", "sixth", "seventh", "eighth", "ninth", "tenth", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
                           "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "hundreds", "thousand", "thousands", "million",
                           "millions", "billion", "billions", "half", "quarter", "dozen", "double", "doubled", "triple", "tripled"})
_OPENERS = frozenset({"the", "this", "that", "these", "those", "its", "their", "there", "then", "when", "where", "which", "while", "with",
                      "without", "within", "from", "after", "before", "during", "since", "because", "under", "over", "between", "across",
                      "through", "until", "once", "now", "today", "overall", "further", "currently", "recently", "such", "some", "many",
                      "most", "all", "any", "each", "both", "other", "another", "one", "two", "three", "for", "in", "on", "at", "by", "as",
                      "if", "it", "they", "he", "she", "we", "an", "are", "is", "was", "were", "has", "have", "had", "will", "would",
                      "could", "should", "can", "do", "does", "did", "what", "how", "why", "who", "more", "less", "no", "not",
                      "however", "but", "although", "though", "yet", "nevertheless", "nonetheless", "conversely", "instead", "still", "also",
                      "and", "or", "so", "thus", "therefore", "hence", "meanwhile", "otherwise", "even", "given", "following", "absent",
                      "higher", "lower", "ongoing", "continued", "continuing", "additional", "early", "late", "new", "recent",
                      # imperatives and plain subjects that open analytic sentences; names are what is left to check
                      "plan", "watch", "monitor", "expect", "treat", "confirm", "check", "ask", "review", "prepare", "consider", "assume",
                      "note", "anyone", "operators", "regulators", "regulator", "firms", "entities", "institutions", "organisations",
                      "agencies", "australian", "australia", "government", "dependants", "customers", "providers", "banks", "businesses",
                      "households", "consumers", "investors", "suppliers", "owners", "users", "services", "systems", "networks", "payments"})
_STOP_SHARED = frozenset({"that", "this", "with", "from", "have", "been", "will", "would", "could", "should", "their", "there", "which", "about",
                          "also", "more", "most", "such", "than", "then", "them", "they", "were", "what", "when", "where", "into", "over"})


# a capitalised opening word with an ordinary-word ending (Participants, Disruption, Concentration, Operators) is a word, not a name
_COMMON_ENDING = re.compile(r"(?<=.{3})(?:tions?|ments?|ness|ities|ity|ings?|ers|ors|ants|ents|ies|ances?|ences?|ives?|ous|ally|ful|less|ship|ures?)$")


def _opens_with_unheld_name(sentence: str, tokens: set[str]) -> bool:
    """A sentence's first word is ignored by ``_distinctive`` (any sentence starts with a capital), which let a fabricated one-word name
    open a sentence unchecked. A capitalised opening word that is not a plain function word must be a token of the evidence."""
    match = re.match(r"[\W_]*([^\W\d_][\w+&'-]*)", unicodedata.normalize("NFKC", sentence))
    if not match or not match.group(1)[0].isupper():
        return False
    word = re.sub(r"['\u2019]s$", "", match.group(1)).lower()
    return len(word) > 1 and word not in _OPENERS and not _COMMON_ENDING.search(word) and not _held(word, tokens)


def _why_dropped(dropped: list[str], corpus: str) -> str:
    names = _ungrounded(" ".join(dropped), corpus)
    return str(names[:4]) if names else f"a figure, date or opening name in: {dropped[0][:60]}"


def _content(sentence: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{5,}", sentence.lower()) if w not in _STOP_SHARED}


def _narrow(text: str, corpus: str, figures_held: set[str] | None = None) -> tuple[str, list[str], bool]:
    """(the sentences of ``text`` whose every name, acronym, figure and calendar day the corpus holds as whole tokens, the sentences taken
    out, whether taking them out could change what the rest means). A sentence is judged on its own, so a connective that opens it
    ("However") is not a name, but an opening name is checked. Removal is treated as meaning-neutral only if every removed sentence is a
    plain addition: it carries no contrast, hedge, denial or limit; it shares no content word with what is kept (it may be that text's
    caveat or counter-evidence); and no kept sentence leans on it with a connective or a pronoun."""
    kept, dropped = [], []
    held_dates, tokens = _dates_in(corpus), _tokens(corpus)
    sentences = [x for x in re.split(r"(?<!\b[A-Z]\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\betc\.)(?<!\bvs\.)(?<=[.!?])\s+", text) if x]
    for sentence in sentences:
        stray = figures_held is not None and _figures(sentence) - figures_held
        if _ungrounded(sentence, corpus) or _dates_in(sentence) - held_dates or stray or _opens_with_unheld_name(sentence, tokens):
            dropped.append(sentence)
        else:
            kept.append(sentence)
    altered = False
    if dropped:
        kept_words = set().union(*(_content(k) for k in kept)) if kept else set()
        altered = any(_CONTRAST.search(d) or _BACK_REFERENCE.search(d) or _content(d) & kept_words for d in dropped)
        first_dropped = sentences.index(dropped[0])
        altered = altered or any(_LEANS.search(k) or _ANAPHOR.search(k) for k in kept if sentences.index(k) > first_dropped)
    return " ".join(kept), dropped, altered


_CURLY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u00a0": " "})


def _clean(text: object) -> str:
    """Compatibility-normalised text without invisible format characters (zero-width, soft hyphen, BOM): a name cannot hide inside them."""
    return "".join(c for c in unicodedata.normalize("NFKC", str(text or "")) if unicodedata.category(c) != "Cf")


def _norm_text(text: object) -> str:
    return " ".join(_clean(text).translate(_CURLY).split())


def _is_whole_sentence_of(source: str, quote: str) -> bool:
    """The quote is contiguous text of the source, starts like a sentence and ends where one ends (or where the source does): a caveat that
    follows in the same sentence cannot be cut away."""
    held, q = _norm_text(source), _norm_text(quote)
    if len(q) < 20 or not (q[0].isupper() or q[0].isdigit() or q[0] in "\"'(") or q not in held:
        return False
    return q[-1] in ".!?\"')" or held.endswith(q)


def _bound_facts(raw_facts: object, usable: dict[str, dict]) -> list[dict]:
    """Facts as the sources' own words. A fact is carried only through a verbatim, whole-sentence ``quote``, shown as the fact, and it is
    bound to the cited sources that actually contain it (a second citation does not imply the quote is in that source too). Paraphrase,
    a changed relation or a truncated qualifier cannot enter as 'Reported'."""
    out = []
    for fact in raw_facts if isinstance(raw_facts, list) else []:
        if not isinstance(fact, dict):
            continue
        quote = _norm_text(_TAG.sub("[withheld]", str(fact.get("quote") or "")))
        refs = fact.get("refs")
        holders = [r for r in refs if isinstance(r, str) and r in usable and _is_whole_sentence_of(usable[r]["text"], quote)] if isinstance(refs, list) else []
        if quote and holders:
            out.append({"text": quote, "refs": holders})
    return out


# How an official body is named in words, beyond its host name, when another official source attributes a matter to it.
_BODY_NAMES = {"rba": "reserve bank", "apra": "prudential regulation", "acma": "communications and media", "cisa": "cybersecurity and infrastructure security",
               "asic": "securities and investments commission", "accc": "competition and consumer commission", "aemo": "energy market operator",
               "aemc": "energy market commission", "aer": "energy regulator", "cfr": "council of financial regulators", "ato": "tax office",
               "cisc": "infrastructure security centre", "ncsc": "national cyber security centre", "asd": "signals directorate",
               "oaic": "information commissioner", "artc": "australian rail track", "homeaffairs": "home affairs", "treasury": "treasury",
               "enisa": "european union agency for cybersecurity", "bis": "bank for international settlements", "fsb": "financial stability board",
               "imf": "international monetary fund", "oecd": "economic co-operation and development", "nist": "national institute of standards"}
def _body_names(text: str, urls: list[str]) -> str:
    """How the bodies the evidence names (by acronym or by the address it was read from) are called in words: a draft that says "Reserve
    Bank" for the RBA states nothing the evidence does not."""
    bodies = {_organisation(u) for u in urls} | {w for w in re.findall(r"[a-z]{2,}", text.lower()) if w in _BODY_NAMES}
    return " ".join(_BODY_NAMES[b] for b in bodies if b in _BODY_NAMES)


_ATTRIBUTION = r"(?:according to|reported by|data from|figures from|statistics from|sources?:|published by|based on|citing|cited by|drawing on|using data from|as reported by)"


_ATTRIBUTED_TO = re.compile(rf"(?i:{_ATTRIBUTION})\s+(?:(?i:the)\s+)?((?:[A-Z][\w&'.-]*)(?:\s+(?:(?i:of|and|for|the)\s+)?[A-Z][\w&'.-]*){{0,7}})")


def _attributes_elsewhere(source: dict, text: str) -> bool:
    """True when the source's own text attributes its matter to a named body other than itself, cited or not. Whatever a third party
    originated is that party's evidence: two sources deriving from one uncited origin are one origin, so neither is established as its own."""
    own = {_organisation(str(source.get("url") or "")), str(source.get("publisher") or "").lower()}
    own |= {_BODY_NAMES[o] for o in list(own) if o in _BODY_NAMES}
    own.discard("")
    for match in _ATTRIBUTED_TO.finditer(text):
        named = match.group(1).lower()
        if not any(o in named or named in o for o in own):
            return True
    return False


def _established(sources: list[dict], texts: dict[str, str]) -> list[dict]:
    """Sources established as their own origin. An unofficial page is never one: that it words things differently, adds names or figures,
    or is a different publisher does not show it saw anything first-hand, so its independence stays unconfirmed. An official source is one
    unless its own text attributes the matter to another cited body (then it is that body's evidence, not a second origin). The existing
    grouping of bodies that share underlying data (the Council of Financial Regulators and its members) is applied to what remains."""
    official = [x for x in sources if x.get("official")]
    derived = {a["ref"] for a in official if _attributes_elsewhere(a, texts.get(a["ref"], ""))}
    for a in official:
        for b in official:
            if a is b or a.get("publisher") == b.get("publisher") or not b.get("url"):
                continue
            body = _organisation(str(b["url"]))
            names = {body} | ({_BODY_NAMES[body]} if body in _BODY_NAMES else set())
            if any(re.search(rf"{_ATTRIBUTION}[^.]{{0,80}}\b{re.escape(n)}", texts.get(a["ref"], ""), re.IGNORECASE) for n in names):
                derived.add(a["ref"])
    return [x for x in official if x["ref"] not in derived]


def _cap(sources: list[dict], texts: dict[str, str] | None = None) -> tuple[str, str]:
    kept = _established(sources, texts or {})
    origins, _ = checks.independent_origins(kept) if kept else (0, False)
    unconfirmed = len(sources) - len(kept)
    level = "high" if origins >= 2 else "moderate" if origins == 1 else "limited"
    basis = f"{origins} established origin(s)" + (f"; independence of {unconfirmed} other source(s) not established" if unconfirmed else "")
    return level, basis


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


def protect(raw: dict, view: dict, events: dict[str, dict], today: date, context: str = "") -> tuple[dict | None, str]:
    """(register fields, "") or (None, reason)."""
    texts = ("assessment", "reasoning", "key_assumption", "uncertainty", "competing_explanation", "australian_relevance",
             "implications", "change_reason")
    out = {k: " ".join(_TAG.sub("[withheld]", _clean(raw.get(k))).split()) for k in texts}
    if raw.get("area") not in jd.AREAS:
        return None, "no valid area"
    if any(len(out[k]) < 15 for k in ("assessment", "reasoning", "key_assumption", "uncertainty", "implications")):
        return None, "incomplete"
    usable = {ref: item for ref, item in view.items() if item.get("kind") in ("report", "page")}
    facts, cited = [], {}
    for fact in _bound_facts(raw.get("facts"), usable):
        cited_text = " ".join(f"{usable[r]['text']} {usable[r].get('published', '')}" for r in fact["refs"])
        if _figures(fact["text"]) - _figures(cited_text) or _dates_in(fact["text"]) - _dates_in(cited_text):
            continue                                                  # belt and braces: a quote carries only what its source states
        facts.append(fact)
        cited.update({r: usable[r] for r in fact["refs"]})
    if not facts:
        return None, "no fact survives against what was read"
    held = _figures(" ".join(f"{i['text']} {i.get('published', '')}" for i in cited.values())) | {str(today.year), str(today.year + 1)}
    # analysis may name only what its evidence (or the standing judgements the analyst was shown) names: every name, acronym, figure and
    # calendar day in it, not a fraction of them. A sentence that does not meet that is taken out and the rest kept (narrowed, not
    # discarded); the judgement is refused only when too little of a required field survives. Grounding of names does not establish a
    # relation or a cause: those rest on the verifier, which must leave nothing unsupported (see apply).
    grounded = _clean(" ".join([*(f"{i.get('title') or ''} {i['text']}" for i in cited.values()), *(f["text"] for f in facts), context]))
    grounded += " " + _body_names(grounded, [str(i.get("url") or "") for i in cited.values()])
    held |= _figures(grounded)
    removed: list[str] = []
    for field, least in (("assessment", 40), ("reasoning", 15), ("implications", 15)):
        out[field], dropped, altered = _narrow(out[field], grounded, held)
        if dropped and field != "reasoning":
            # the claim itself (what is assessed, what is forecast) is never rewritten by taking sentences out: a removal leaves text
            # stronger or different from what the analyst and the verifier saw, and no word list can show it did not
            return None, f"{field} states what its evidence does not: {_why_dropped(dropped, grounded)}"
        if altered:
            return None, f"{field}: removing what its evidence does not support would change its qualification or conclusion"
        removed += dropped
        if len(out[field]) < least:
            if field == "assessment" and (stray := _figures(" ".join(dropped)) - held):
                return None, f"assessment states a figure not in its sources: {sorted(stray)[:3]}"
            if missing := _ungrounded(" ".join(dropped), grounded):
                return None, f"{field} names what its evidence does not: {missing[:4]}"
            return None, f"{field} states a date its evidence does not" if dropped else "incomplete"
    if removed:
        out["uncertainty"] = f"{out['uncertainty']} {len(removed)} statement(s) the evidence did not support were removed on checking."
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
    cap, basis = _cap(sources, {short[r]: i["text"] for r, i in cited.items()})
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
    taken: set[str] = set()                                  # themes already placed in this draft: a second item on one is held, never suffixed
    context = " ".join(f"{j.get('assessment') or ''} {j.get('reasoning') or ''}" for j in open_.values())
    for n, raw in enumerate([j for j in draft.get("judgements") or [] if isinstance(j, dict)]):
        prior, conflict = _identify(raw, open_)
        if conflict:
            notes.append(f"{str(raw.get('assessment'))[:60]}: {conflict}")
            continue
        theme = _theme(raw.get("slug") or str(raw.get("id") or "").split("-", 2)[-1])
        if theme and theme in taken:
            notes.append(f"{str(raw.get('assessment'))[:60]}: another judgement in this draft already covers theme {theme}; held")
            continue
        expiring = prior and str(prior.get("review_by")) <= (today + timedelta(days=3)).isoformat()
        if prior and raw.get("change") == "unchanged" and not expiring:
            continue                                                  # nothing new: the standing version is not rewritten
        verdict = by_index.get(n) or {}
        if verdict.get("verdict") in ("pass", "revise") and verdict.get("unsupported"):
            # "unsupported" lists what the final judgement still claims beyond its evidence, after any correction: code cannot tell that a
            # paraphrase removed a relation, and a revision has no second verification, so any remainder holds the judgement back
            fields, why = None, f"verification left unsupported claims: {str(verdict.get('unsupported'))[:200]}"
        elif verdict.get("verdict") == "pass":
            fields, why = protect(raw, draft_view, events, today, context)
        elif verdict.get("verdict") == "revise" and isinstance(verdict.get("judgement"), dict):
            fields, why = protect({**raw, **verdict["judgement"]}, verify_view, events, today, context)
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
            if jid in open_ or jid in issued:                  # a name already in use is a conflict to hold, not a reason to invent another
                notes.append(f"{str(raw.get('assessment'))[:60]}: id {jid} is already in use; held")
                new -= 1
                continue
        change = raw.get("change") if prior and raw.get("change") in jd.CHANGES else "new" if not prior else "unchanged"
        records.append({"type": "judgement", "id": jid, "run_date": today.isoformat(),
                        "first_issued": (prior or {}).get("first_issued", today.isoformat()), "change": change,
                        "review_by": (today + timedelta(days=REVIEW_DAYS)).isoformat(), "author": "pdb-agent", **fields})
        records.append({"type": "review", "id": jid, "facts": "pass", "reasoning": "pass",
                        "by": "second model pass (not human)", "note": str(verdict.get("problems") or "")[:300]})
        issued.append(jid)
        taken.add(_theme(jid.split("-", 2)[-1]))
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
        usable = {r: v for r, v in draft_view.items() if v.get("kind") in ("report", "page")}
        for fact in _bound_facts(raw.get("facts"), usable):
            text, cited = fact["text"], fact["refs"]
            sources = [_source(r, draft_view[r], events) for r in cited]
            sources = [s for s in sources if s["url"]]
            if not text or text.casefold() in held or not sources:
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


def gather(events: dict, evidence_set, *, today: date, sb_request, call, mandated: bool = False) -> dict:
    """The researcher's pass: what to look at, and the reading and searching it asks for."""
    ids = select_events(evidence_set)
    plan, plan_text, plan_view = _ask(call, "research", today, ids, [], "")
    wanted = _wanted(plan)
    ids = list(dict.fromkeys(ids + (more := history_ids(wanted.get("history") or [], sb_request))))[:route.MAX_RECORDS]
    ran: list[int] = []
    # a mandated run always searches: the router leads with the approved question whatever the researcher asked for
    found = search_web(call, today, plan_text, ran) if mandated or wanted.get("search") else []
    asked = research_urls(wanted.get("read") or [], plan_view, events)
    # candidates, best first: what was asked for, then the search results by authority and readability. The route reads down the list until
    # route.MAX_PAGES pages are in hand, so a page that cannot be read gives its place to the next
    urls = list(dict.fromkeys([*asked[:route.MAX_PAGES // 2], *route.rank_candidates(found)]))[:route.MAX_CANDIDATES]
    gaps = [" ".join(_TAG.sub("[withheld]", str(g)).split())[:120] for g in plan.get("gaps") or [] if str(g).strip()][:5]
    researched = {"gaps": gaps, "asked_to_read": len(asked), "history": len(more), "questions": [str(q)[:200] for q in wanted.get("search") or []][:8],
                  "found": list(found)}
    return {"ids": ids, "urls": urls, "plan": plan, "view": plan_view, "researched": researched, "searched": sum(ran)}


class PartialCommit(RuntimeError):
    """The register was not written after investigation versions already were. Nothing is deleted to undo that: the versions are
    append-only evidence, and operations roll back or keep them knowingly."""


_STOPWORDS = frozenset({"this", "that", "these", "those", "with", "from", "into", "over", "under", "about", "after", "before", "while", "which",
                        "their", "there", "where", "other", "than", "have", "been", "will", "would", "could", "should", "must", "also", "more",
                        "most", "such", "only", "both", "each", "within", "across", "through"})


_TODAY_WORD = re.compile(r"\b(?:today|this (?:morning|afternoon|evening)|overnight|just now)\b,?\s*", re.IGNORECASE)


_SELECTABLE = ("assessment", "implications")


def _sentences(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?])\s+", _norm_text(text)) if x]


def _build_executive(raw: object, placed: dict[int, str], records: list[dict], standing: int, limit: int = 1400) -> tuple[str, list[str]]:
    """(the executive, why any selection was dropped). The editor chooses and orders sentences of the carried judgements: each item names a
    judgement (by index) and gives a sentence of its assessment, implications or Reported facts, which must be that sentence word for
    word. The report prints the judgement's own sentence, so no paraphrase can change who did what or what causes what. A date is added
    only for a Reported fact, from the sources that fact cites; a sentence from the analysis carries none, and a sentence that says "today"
    is not selectable. Plain text, or a selection that names no carried judgement, is not used."""
    by_id = {r["id"]: r for r in records if r.get("type") == "judgement"}
    kept, dropped, used, seen = [], [], 0, set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        record = by_id.get(placed.get(item.get("judgement"))) if isinstance(item.get("judgement"), int) else None
        wanted = _norm_text(item.get("sentence"))
        if not record or not wanted:
            dropped.append(f"names no carried judgement: {wanted[:60]}")
            continue
        pool = {sentence: None for field in _SELECTABLE for sentence in _sentences(record.get(field) or "")}
        for fact in record.get("facts") or []:
            for sentence in _sentences(fact["text"]):
                pool[sentence] = fact
        if wanted not in pool:
            dropped.append(f"not a sentence of the judgement: {wanted[:60]}")
            continue
        if _TODAY_WORD.search(wanted) or _NEGATIVE_ABOUT_BODY.search(wanted) or wanted in seen:
            dropped.append(f"not selectable: {wanted[:60]}")
            continue
        sentence = wanted
        if (fact := pool[wanted]) is not None:
            dates = sorted({str(e.get("publication_date") or "")[:10] for e in record.get("evidence") or []
                            if e.get("ref") in fact["refs"] and e.get("publication_date")})
            if dates and not _dates_in(sentence):
                sentence = f"{sentence.rstrip('.')} (source dated {', '.join(dates[:2])})."
        if used + len(sentence) + 1 <= limit:
            kept.append(sentence)
            seen.add(wanted)
            used += len(sentence) + 1
    if kept and standing:
        kept.append(f"{standing} earlier judgement(s) stand unchanged below.")
    return " ".join(kept), dropped


_MODAL = re.compile(r"\b(?:may|might|could|would|suggests?)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:no|not|never|cannot|neither|nor|none|nothing|without|fails?\s+to)\b|n't", re.IGNORECASE)
_CONTENT = re.compile(r"[a-z]{6,}")
_HYPOTHESIS_GENERIC = frozenset({"regulated", "entities", "financial", "organisations", "technical", "systemic", "resilience", "operational", "critical",
                                 "infrastructure", "services", "service", "providers", "provider", "sector", "sectors", "disruption", "across",
                                 "between", "through", "because", "within", "should", "ability", "capacity", "continue", "continuing", "existing"})
# bounded fields instead of a sentence count: each has a length bound, and the whole is still grounded and verified below
_HYPOTHESIS_BOUNDS = {"claim": (20, 320), "mechanism": (20, 360), "alternative": (15, 260)}
_INDICATOR_MAX, _INDICATOR_CHARS = 3, 140


def _hypothesis(raw: object, sources: list[str]) -> tuple[dict | None, str]:
    """(the strategic hypothesis, why it was refused). A connecting hypothesis arrives as bounded fields (claim, mechanism, alternative and up to
    three indicators that would strengthen or weaken it). It is accepted only when each field is within its bound, the claim is framed as a
    possibility (may / could) and nothing states a negation, every name, figure and date is stated by the judgements it draws on, every sentence
    opens with a plain word or a word of the evidence, and the claim and mechanism rest on at least two different judgements through shared
    specific words. None or an empty value is simply no hypothesis. It is shown as an analytical hypothesis to test, never as a verified
    judgement: words are checked one at a time, so a relation between grounded words is not proved."""
    if not isinstance(raw, dict):
        return None, ""
    fields = {k: _norm_text(raw.get(k)) for k in _HYPOTHESIS_BOUNDS}
    if not any(fields.values()):
        return None, ""
    for name, (low, high) in _HYPOTHESIS_BOUNDS.items():
        if not low <= len(fields[name]) <= high:
            return None, f"hypothesis: {name} is outside its bounds ({low}-{high} characters)"

    def listed(key: str) -> list[str]:
        value = raw.get(key)
        return [_norm_text(x)[:_INDICATOR_CHARS] for x in value if isinstance(x, str) and _norm_text(x)][:_INDICATOR_MAX] if isinstance(value, list) else []
    strengthen, weaken = listed("strengthen"), listed("weaken")
    if not (strengthen or weaken):
        return None, "hypothesis: no observable indicator"
    for name in ("claim", "mechanism"):
        if not all(_MODAL.search(x) for x in _sentences(fields[name])):
            return None, f"hypothesis: every sentence of the {name} must be framed as a possibility (may, could, would)"
    if _NEGATION.search(fields["claim"] + " " + fields["mechanism"]):
        return None, "hypothesis: states a negation, which word-level checks cannot verify"
    corpus = " ".join(sources)
    tokens = _tokens(corpus)
    pieces = [*fields.values(), *strengthen, *weaken]
    unheld = sorted({w for piece in pieces for sentence in _sentences(piece)
                     for w in _ungrounded(sentence, corpus) + ([sentence.split()[0]] if _opens_with_unheld_name(sentence, tokens) else [])})
    if unheld:
        return None, f"hypothesis: names or figures the judgements do not state: {', '.join(unheld[:4])}"
    if _dates_in(" ".join(pieces)) - _dates_in(corpus):
        return None, "hypothesis: a date the judgements do not state"
    words = set(_CONTENT.findall((fields["claim"] + " " + fields["mechanism"]).lower())) - _STOPWORDS - _HYPOTHESIS_GENERIC
    if sum(1 for text in sources if len(words & set(_CONTENT.findall(text.lower()))) >= 3) < 2:
        return None, "hypothesis: does not rest on at least two different judgements"
    shown = " ".join([fields["claim"], fields["mechanism"]])
    return {"statement": shown, **fields, "strengthen": strengthen, "weaken": weaken,
            "indicators": [*(f"strengthen: {x}" for x in strengthen), *(f"weaken: {x}" for x in weaken)]}, ""


def hypothesise(call, today: date, register: jd.Register) -> tuple[dict | None, str, list[str]]:
    """The connecting-hypothesis step, run AFTER the cycle's product is complete and written, so it can never delay or prevent delivery.
    (hypothesis or None, why not, the texts it was grounded in). Needs at least two reviewed judgements in force; the model may decline."""
    open_, _ = register.state()
    passed = judgement_brief._failed_reviews(register.records())[1]
    # exactly the fields the stage's prompt shows the model (the route's _STANDING_FIELDS), so what it may cite is what it saw
    sources = [" ".join(json.dumps(j.get(k), ensure_ascii=False) if isinstance(j.get(k), (list, dict)) else str(j.get(k) or "")
                        for k in ("assessment", "uncertainty", "key_assumption", "indicators")) for jid, j in open_.items() if jid in passed]
    if len(sources) < 2:
        return None, "fewer than two reviewed judgements in force", sources
    try:                                                    # tell the route which register the prompt must show
        route.agent_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
        (route.agent_dir() / "hypothesis-source.txt").write_text("shadow" if register.path.parent == route.agent_dir() / "shadow" else "live", encoding="utf-8")
    except OSError:
        return None, "could not record which register the hypothesis stage should read", sources
    reply, _text, _ = _ask(call, "hypothesise", today, [], [], "")
    found, why = _hypothesis(reply.get("hypothesis"), sources)
    return found, why or ("" if found else "the model gave none"), sources


def _whole_sentences(text: str, limit: int) -> str:
    """The text, cut at a sentence end when it is too long: never mid-sentence."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    if end > 0:
        return cut[:end + 1]
    return text if len(text) <= 2 * limit else ""      # one long sentence: kept whole or left out, never cut (a cut could drop its caveat)


UNCHANGED_HOURS = 12


def evidence_fingerprint(evidence_set) -> str:
    """A hash of the report ids this cycle would put in front of the model: the same set means the same evidence."""
    return hashlib.sha256("\n".join(sorted(select_events(evidence_set))).encode()).hexdigest()


def unchanged_since_last_cycle(runs_dir: Path, fingerprint: str, now: datetime) -> str:
    """The earlier run's file name when a completed run within UNCHANGED_HOURS saw exactly this evidence, else ''. Change-driven execution: with no new
    evidence a full cycle (about 8 model calls and several minutes) would re-derive what is already in the register. PDB_AGENT_FORCE=1 overrides."""
    if os.environ.get("PDB_AGENT_FORCE", "").strip().lower() in ("1", "true", "yes", "on"):
        return ""
    for path in sorted(runs_dir.glob("2*.json"), reverse=True)[:12]:
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
            when = datetime.fromisoformat(str(run.get("at")))
        except (OSError, ValueError):
            continue
        if run.get("error") or run.get("status") not in ("ok", "abstained"):
            continue
        if (now - when).total_seconds() > UNCHANGED_HOURS * 3600:
            break
        if run.get("evidence_fp") == fingerprint:
            return path.name
    return ""


def cycle(events_list: list[dict], evidence_set, *, register: jd.Register, today: date, sb_request, call=call_router,
          store: ib.Store | None = None, gathered: dict | None = None, keep: bool = True, mandate: dict | None = None) -> dict:
    """One full pass: research -> analysis -> challenge -> revision -> verification -> executive synthesis. Writes to ``register``
    and the investigations. A failed challenge or revision keeps the analyst's draft; nothing is carried without verification.
    ``mandate`` (the approved question, scope and exclusions): no feedback learning, no standing investigations, and a judgement
    outside the approval is not carried."""
    events = {str(e["id"]): e for e in events_list}
    learned = learn(call, today, sb_request) if keep and not mandate else 0
    if gathered is None:
        gathered = gather(events, evidence_set, today=today, sb_request=sb_request, call=call, mandated=bool(mandate))
    ids, urls, plan = list(gathered["ids"]), list(gathered["urls"]), gathered["plan"]
    researched = {**gathered["researched"], "found": list(gathered["researched"]["found"])}

    draft, text, view = _ask(call, "assess", today, ids, urls, "")
    challenge: dict = {}
    challenge_view: dict = {}
    if draft.get("judgements"):
        try:
            challenge, challenge_text, challenge_view = _ask(call, "challenge", today, ids, urls, text)
            tests = search_web(call, today, challenge_text) if _wanted(challenge).get("search") else []
            researched["found"] = list(dict.fromkeys([*researched["found"], *tests]))
            wider = list(dict.fromkeys([*tests[:5], *urls]))[:route.MAX_PAGES]
            draft, text, view = _ask(call, "revise", today, ids, wider, challenge_text)
            urls = wider
        except Unavailable as exc:
            if payment_stopped(exc):                                  # a billing stop is the run's failure, not an incomplete challenge
                raise
            log.warning("challenge round incomplete, analyst draft kept: %s", exc)
            challenge = {**challenge, "incomplete": str(exc)[:200]}
    researched["read"] = sorted({i.get("url") for i in view.values() if i.get("kind") == "page"})

    open_, _ = register.state()
    verdicts, verdict_text, verify_view = {}, "", {}
    if draft.get("judgements") or draft.get("accepted_updates") or draft.get("retire"):
        verdicts, verdict_text, verify_view = _ask(call, "verify", today, ids, urls, text)
    placed: dict[int, str] = {}
    records, issued, notes = apply(draft, view, verdicts, verify_view, events, open_, today, placed)
    unresolved: list[str] = []
    if mandate:
        from intelligence.commissioning import records as commissioned

        stray = {r["id"] for r in records if r.get("type") == "judgement" and not commissioned.within(
            " ".join([r["assessment"], r["reasoning"], r["implications"], *(f["text"] for f in r["facts"])]), mandate)}
        if stray:
            records = [r for r in records if r.get("id") not in stray]
            issued = [x for x in issued if x not in stray]
            placed = {n: x for n, x in placed.items() if x not in stray}
            notes.append(f"{len(stray)} judgement(s) outside the approved question; not carried")
        asked = [q for reply in (draft, challenge) for q in _wanted(reply).get("search") or [] if isinstance(q, str)]
        unresolved = list(dict.fromkeys(" ".join(_TAG.sub("[withheld]", q).split())[:300] for q in asked
                                        if commissioned.within(q, mandate)))[:5]
    executive, hypothesis = "", None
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
                    "detail": "autonomous agent", "issued": issued, "abstentions": [], "gaps": researched.get("gaps") or [], **({"executive": executive} if executive else {}),
                    **({"hypothesis": hypothesis} if hypothesis else {})})
    # the investigations first, then the register last: a failure before the register is written leaves the register as it was
    mine = route.agent_dir() / "investigations.jsonl"
    kept, updated, held_back = 0, [], []
    try:
        kept = keep_investigations(draft.get("investigations"), view, today, mine) if keep and not mandate else 0
        updated, held_back = maintain_accepted(draft, view, verdicts, events, today, store) if store else ([], [])
        register.append(records)
    except Exception as exc:
        if kept or updated:
            raise PartialCommit(f"register not written; already appended: {kept} agent investigation line(s), accepted-investigation "
                                f"versions for {updated}: {type(exc).__name__}") from exc
        raise
    noted: dict = {}
    if keep and agenda.enabled():
        try:                                             # after the product is written: it can neither delay nor undo it
            noted = {"agenda": agenda.capture(draft=draft, view=view, plan=plan, plan_view=gathered.get("view") or {},
                                              challenge=challenge, challenge_view=challenge_view, today=today, judgements=register,
                                              cases=store, path=mine)}
        except Exception as exc:  # noqa: BLE001
            log.warning("agenda not updated: %s", type(exc).__name__)
            noted = {"agenda": {"error": type(exc).__name__}}
    return {**noted, **({"unresolved": unresolved, "searched": gathered.get("searched", 0)} if mandate else {}), "gathered": gathered, "status": status, "issued": issued, "executive": executive, "hypothesis": hypothesis, "accepted_updated": updated, "not_carried": [*notes, *held_back],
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


def _platform_outcome(mandate: Mandate, result: dict, register: jd.Register) -> dict:
    """Records what a cleanly completed mandated run found, so the next run is not held back on hand entry. Anything else is left
    unrecorded and keeps its block: a person looks and records."""
    if mandate.stopped or result.get("error") or result.get("status") not in ("ok", "abstained"):
        return {"recorded": False, "why": "the run did not complete cleanly: a person records what changed"}
    if not result.get("searched"):
        return {"recorded": False, "why": "no search of the approved question completed: a person records what changed"}

    def short(text: object) -> str:
        text = " ".join(str(text or "").split())
        return text if len(text) <= 600 else text[:597] + "..."

    try:
        from intelligence import collection_permissions as permissions
        from intelligence.commissioning import records

        latest = {r["id"]: r for r in register.records() if r.get("type") == "judgement"}
        findings = []
        for judgement in (latest[x] for x in result.get("issued") or [] if x in latest):
            evidence = []
            for e in judgement.get("evidence") or []:
                url = str(e.get("url") or "")
                if re.fullmatch(r"https?://[^\s@]{4,500}", url) and not permissions.excluded_publisher(url=url):
                    evidence.append({"url": url})
                elif not url and e.get("event_id"):
                    evidence.append({"event_id": e["event_id"]})
            if evidence:
                findings.append({"label": "analytical_judgement", "text": short(judgement["assessment"]), "evidence": evidence})
        questions = result.get("unresolved") or ([] if findings else [mandate.terms["question"]])
        left_out = len(result.get("not_carried") or [])
        draft = {"status": "completed" if findings else "nothing_found", "findings": findings, "open_questions": [short(q) for q in questions],
                 "what_changed": short(result.get("executive") or " ".join(f["text"] for f in findings)
                                       or "Nothing was established on the approved question in this run."),
                 "limitations": short("Recorded by the platform from the run; not verified by a person. Drafted by an AI analyst and "
                                      f"checked by a second AI pass. {left_out} item(s) not carried. "
                                      f"{result.get('evidence_sent', 0)} stored report(s) were sent with what the search found.")}
        if findings:
            critiques = [str(c.get("critique") or "") for c in (result.get("challenge") or {}).get("challenges") or [] if isinstance(c, dict)]
            draft["challenge"] = {"by": "second model pass (not human)", "result": short(" ".join(critiques) or "No challenge was recorded.")}
        return {"recorded": True, "id": records.record_outcome(mandate.id, draft, by="platform", platform=True),
                "by": "platform", "verified": False}
    except Exception as exc:  # noqa: BLE001 - unrecorded keeps the block on the next run
        log.warning("outcome not recorded: %s", type(exc).__name__)
        return {"recorded": False, "why": f"{type(exc).__name__}: {str(exc)[:200]}"}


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
        register = None
        mandate: Mandate | None = None
        profile = os.environ.get("PDB_AGENT_PROFILE", "")
        profile = profile if profile in ("mixed", "challenge") else "flash"
        started = time.monotonic()
        try:
            if mandate_required():
                if publish:                                  # before anything is read or sent
                    result["published"] = False
                    raise MandateRefused(f"a mandated run is never published (decision D2): unset {PUBLISH_FLAG}")
                mandate = Mandate()
            read = be.load_events(cb._sb_request, hours=WINDOW_HOURS)
            events = jd.current_events(read, now)
            if not events:
                raise Unavailable("no events could be read")
            evidence_set = be.build_evidence(events, window_hours=WINDOW_HOURS)
            if mandate:                       # the mandate's own register: nothing mixes with the general judgements or cases
                register, store = jd.Register(route.private(route.agent_dir() / "mandated" / mandate.id)), None
            else:
                register, store = _target(publish), _investigation_store(publish)
            fingerprint = evidence_fingerprint(evidence_set)
            if mandate:                       # the same evidence under another question is not unchanged
                fingerprint = hashlib.sha256(f"{mandate.id}\n{fingerprint}".encode()).hexdigest()
            if earlier := unchanged_since_last_cycle(home / "runs", fingerprint, now):
                result.update(status="unchanged", note=f"no new evidence since {earlier}: no model was asked", evidence_fp=fingerprint, issued=[])
            else:
                call = recording(usage, profile)
                held_to = {}
                if mandate:
                    call, held_to = mandate.guard(call), {"mandate": mandate.terms}
                result.update(cycle(events, evidence_set, register=register, today=today, sb_request=cb._sb_request, store=store,
                                    call=call, **held_to), evidence_fp=fingerprint)
            result.pop("gathered", None)
            result["section"] = judgement_brief.section_lines(today, register, standing_executive=True)
            result["investigation_section"] = [] if mandate else ib.section_lines(today, cb._sb_request, store)
        except MandateRefused as exc:
            log.error("agent run refused: %s", exc)
            result.update(status="refused", error=f"MandateRefused: {str(exc)[:300]}")
        except Exception as exc:  # noqa: BLE001 - a failed run leaves the standing judgements and the briefs as they are
            log.error("agent run failed: %s: %s", type(exc).__name__, exc)
            result["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        # recorded for failed runs too: what was spent was spent
        result.update(profile=profile, usage=usage, cost=cost(usage), seconds=round(time.monotonic() - started))
        record = route.private(home / "runs") / f"{now:%Y%m%dT%H%M%S}.json"
        record.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        record.chmod(0o600)
        # the connecting hypothesis is general work over all standing judgements: not part of an investigation
        if register is not None and mandate is None and not result.get("error") and result.get("status") != "unchanged":
            _add_hypothesis(result, register, today, usage, profile)       # after the product is written; best effort, never blocks it
            record.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        if mandate is not None:
            result["mandate"] = mandate.report()
            result["investigation"] = dict(mandate.terms)
            if register is not None and result.get("status") != "unchanged":
                result["outcome"] = _platform_outcome(mandate, result, register)
            record.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        try:                                                    # the readable brief beside the record; a failure here changes nothing else
            from intelligence import agent_brief
            known: dict = {}
            for part in json.loads((home / "route-refs.json").read_text(encoding="utf-8")).values():
                known.update(part)
            written = record.with_suffix(".md")
            written.write_text(agent_brief.render(result, known), encoding="utf-8")
            written.chmod(0o600)
        except Exception as exc:  # noqa: BLE001
            log.warning("brief not rendered: %s", type(exc).__name__)
    log.info("agent run: %s issued=%s published=%s", result["status"], result.get("issued"), publish)
    return result


def _add_hypothesis(result: dict, register: jd.Register, today: date, usage: list[dict], profile: str,
                    mandate: Mandate | None = None) -> None:
    """Ask for a connecting hypothesis once the cycle's product is complete. Any failure (provider, ceiling, refusal) is recorded in the result and
    changes nothing else: an absent hypothesis never makes a valid brief invalid."""
    extra: list[dict] = []
    try:
        call = recording(extra, profile)
        found, why, _ = hypothesise(mandate.guard(call) if mandate else call, today, register)
        result["hypothesis_step"] = {"found": bool(found), "why": why[:200]}
        if found:
            register.append([{"type": "hypothesis", "run_date": today.isoformat(), "hypothesis": found}])
            result["hypothesis"] = found
            result["section"] = judgement_brief.section_lines(today, register, standing_executive=True)
            if agenda.enabled():                  # a shadow register is replaced at the next run; the agenda is what keeps it
                open_ = register.state()[0]
                passed = judgement_brief._failed_reviews(register.records())[1]
                result["hypothesis_step"]["kept"] = agenda.keep_hypothesis(found, sorted(k for k in open_ if k in passed), today)
    except Exception as exc:  # noqa: BLE001 - best effort by design
        result["hypothesis_step"] = {"found": False, "why": f"{type(exc).__name__}: {str(exc)[:160]}"}
    usage.extend(extra)
    result["usage"], result["cost"] = usage, cost(usage)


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
            result["section"] = judgement_brief.section_lines(today, register, standing_executive=True)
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

    if mandate_required():
        raise MandateRefused("the comparison run is not covered by a mandate")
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
        try:
            print(json.dumps(run_compare(), indent=1, ensure_ascii=False))
        except MandateRefused as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        return 0
    result = run_live()
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if result["status"] in ("ok", "abstained") else 1


if __name__ == "__main__":
    sys.exit(main())
