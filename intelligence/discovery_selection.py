"""Delivery-side selection of what the brief would otherwise never show (Priority 3, Increment 1 items 4 and 5), and discovery over
held items (WP3.2, flag PDB_P3_DISCOVERY: ``discover``, at the end). No I/O beyond reading the two requirement files and the publisher
rules' registry check.

Two optional sections, each capped at two items, each behind its own flag (default OFF):

  PDB_P3_WATCH_ITEMS  high-consequence reports resting on ONE source, labelled "reported, not verified". They are listed apart and
                      never change an incident's evidence status, priority or publisher count, so they are never counted as corroborated.
  PDB_P3_VALUE_ITEMS  developments worth knowing without any immediate consequence, drawn from the existing "worth knowing" builder
                      (``brief_evidence.worth_knowing``). The line makes no consequence claim.

Integrator's call (one place, for the morning and evening brief, after ``brief_compact.compose``)::

    text = discovery_selection.add_to_brief(text, lambda: be.load_events(_sb_request, hours=24), previous=_last_stored_brief_text())

With both flags off ``text`` is returned unchanged and the loader is never called.

One item appears once: a report already in the delivered text (including one chosen on stated consequence, PDB_P3_CONSEQUENCE_SELECTION)
is not repeated. The consequence selection (at most 2) and these two sections share one cap of ``COMBINED_LIMIT`` additions per brief.
Excluded publishers (``collection_permissions``) are dropped before anything is built.

Neither heading contains "WORTH KNOWING" and no line carries an incident id: the evening assessment splits the stored morning text on
those words and reads ids from it.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from intelligence import brief_compact, p3_delivery
from intelligence import brief_evidence as be
from intelligence import collection_permissions as permissions
from intelligence import event_detection as ed
from intelligence import requirements as pir
from intelligence import weekly_evidence as we
from intelligence.ranking.ranker import is_research_source
from intelligence.weekly_evidence import publisher_family

log = logging.getLogger("discovery_selection")

WATCH_FLAG = "PDB_P3_WATCH_ITEMS"
VALUE_FLAG = "PDB_P3_VALUE_ITEMS"
LIMIT = 2                      # per section per brief; a cap, never a quota
WINDOW_HOURS = 24
WATCH_HEADING = "WATCH: REPORTED, NOT VERIFIED"
VALUE_HEADING = "WORTH NOTING (no consequence claimed)"
COMBINED_LIMIT = 4             # consequence-selected + watch + value additions in one brief
_SELECTED_HEADINGS = ("ALSO REPORTED, WITH A STATED CONSEQUENCE", "SELECTED ON STATED CONSEQUENCE")
_HEADLINE_MAX = 160

# an event the headline itself states. Required of every watch item: classifier materiality alone also picks up court, licensing and
# travel stories (seen in replay)
_SEVERE_RX = re.compile(r"\b(?:major (?:incident|outage|failure)|cyber[ -]?attack|ransomware|data breach|hack(?:ed|ers)|outage|blackout|"
                        r"disrupt(?:s|ed|ion)|(?:systems?|network) fail(?:s|ed|ure)|exposes? .{0,30}\bdata)\b", re.IGNORECASE)
_NOT_A_CURRENT_EVENT = ("warning", "forecast", "retrospective", "potential")
# the headline reports something that might happen, or the aftermath of something past
_NOT_NOW_RX = re.compile(r"\b(?:could|may|might|would|to be|resigns?|inquiry|inquest|sues?|lawsuit|fined|sentenced)\b", re.IGNORECASE)
# a provider status entry is operational record-keeping, covered by the incident sections; it is not an idea to keep
_STATUS_ENTRY_RX = re.compile(r"\bstatus:|\(resolved\)", re.IGNORECASE)
# ideas that stay useful without a consequence today: preferred among the "worth knowing" candidates, never required
_IDEA_RX = re.compile(r"\b(?:research|study|systemic|concentration|dependenc\w+|interdependenc\w+|resilience|architecture|post[- ]?mortem|"
                      r"root cause|lessons?|experiences?|first time|new (?:technique|method|approach))\b", re.IGNORECASE)


# a report of harm is not "worth noting without consequence", whatever materiality the classifier gave it
_HARM_RX = re.compile(r"\b(?:hack(?:s|ed|ers?|ing)?|steals?|stole|stolen|theft|breach(?:es|ed)?|ransom\w*|fraud\w*|scam\w*|cyber[ -]?attacks?|"
                      r"outage|blackout|disrupt(?:s|ed|ion))\b", re.IGNORECASE)
_FIGURE_RX = re.compile(r"\b\d{1,3}(?:,\d{3})+\b")


def _on(flag: str, env: dict | None) -> bool:
    return str((env if env is not None else os.environ).get(flag, "")).strip().lower() in ("1", "true", "yes", "on")


def _plain(text: str | None) -> str:
    return " ".join(html.unescape(text or "").casefold().split())


def _same_figure(headline: str, line: str) -> bool:
    """The same story told in other words: a line quoting the headline's grouped figure and at least two of its words."""
    if not set(_FIGURE_RX.findall(headline)) & set(_FIGURE_RX.findall(line)):
        return False
    return len(set(re.findall(r"[a-z]{4,}", _plain(headline))) & set(re.findall(r"[a-z]{4,}", _plain(line)))) >= 2


def _already_shown(i: be.IncidentView, shown: str) -> bool:
    text = _plain(shown)
    return (any(_plain(ed.core_title(t))[:60] in text for t in [i.headline] + [r.get("title") or "" for r in i.reports] if t)
            or any(_same_figure(i.headline, line) for line in shown.split("\n")))


_EVENT_KINDS = (re.compile(r"breach|hack|ransom|cyber[ -]?attack|expos|stolen|theft", re.IGNORECASE),
                re.compile(r"outage|blackout|disrupt|offline|major incident|fail", re.IGNORECASE))
_NOT_NAMES = frozenset(["the", "new", "australia", "australian", "data", "cyber", "major", "bank", "personal", "significant", "nsw", "victoria", "victorian", "queensland", "sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra", "tasmania"])


def _recurs(i: be.IncidentView, shown: str) -> bool:
    """A single-source item already given as one, back under another headline: it shares a name, the kind of event and at least
    three words with an earlier watch line."""
    words = lambda text: set(re.findall(r"[a-z]{4,}", _plain(text)))
    names = lambda text: {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z0-9]{2,}\b", ed.core_title(text))} - _NOT_NAMES
    titles = [i.headline] + [r.get("title") or "" for r in i.reports]
    inside = False
    for line in shown.split("\n"):
        if line.startswith("<b>"):
            inside = WATCH_HEADING in line
        elif inside and line.startswith("• "):
            head = html.unescape(line[2:]).rsplit(". Single source", 1)[0].rsplit(" (", 1)[0]
            if any(names(head) & names(t) and len(words(head) & words(t)) >= 3
                   and any(k.search(head) and k.search(t) for k in _EVENT_KINDS) for t in titles):
                return True
    return False


def _same(a: be.IncidentView, b: be.IncidentView) -> bool:
    """One thing must not take two slots: similar wording, or the same publisher naming the same entity."""
    ea, eb = be._wk_entities(a), be._wk_entities(b)
    if be._wk_same_development(be._wk_tokens(a), be._wk_tokens(b), ea, eb):
        return True
    return bool(ea & eb) and bool({r["publisher"] for r in a.reports} & {r["publisher"] for r in b.reports})


def _originals(i: be.IncidentView) -> list[dict]:
    return [r for r in i.reports if r["role"] == "original"]


def _high_consequence(i: be.IncidentView) -> str | None:
    """Why this counts as high consequence, from what the report states; None when it does not."""
    if not _SEVERE_RX.search(i.headline):
        return None
    if i.materiality == "high" and i.impact_status == "stated":
        return "high materiality, impact stated"
    if i.sector_tier == 1:
        return "severe event stated at an essential service"
    return None


def watch_items(ev: be.EvidenceSet, *, shown: str = "", limit: int = LIMIT) -> list[be.IncidentView]:
    """High-consequence incidents resting on one source that the brief does not already carry. Australian first, then newest."""
    cutoff = ev.generated_at - timedelta(hours=WINDOW_HOURS)
    picks = []
    for i in ev.incidents:
        originals = _originals(i)
        if (not originals or i.publishers > 1 or i.independent_publishers > 1 or i.evidence_status not in ("reported", "unverified")
                or not i.last_seen or i.last_seen < cutoff or i.impact_status in _NOT_A_CURRENT_EVENT
                or i.event_type in ("hazard", "vulnerability") or i.headline.startswith("CVE-")):
            continue
        if all(r["source_kind"] in (we.AGGREGATOR, we.REGISTRY, we.CONTENT) for r in originals):
            continue
        if any(is_research_source(r.get("source_name"), r.get("url")) or be.is_retrospective_source(r.get("source_name") or "") for r in originals):
            continue
        if be._WK_LOW_QUALITY_RX.search(i.headline) or _NOT_NOW_RX.search(i.headline) or not _high_consequence(i) or _already_shown(i, shown) or _recurs(i, shown):
            continue
        picks.append(i)
    picks.sort(key=lambda i: (not be._wk_au(i), i.materiality != "high", -i.last_seen.timestamp(), i.headline))
    out: list[be.IncidentView] = []
    for i in picks:
        if len(out) < limit and not any(_same(i, o) for o in out):
            out.append(i)
    return out


# register metadata (dates of registration or commencement) says nothing about what an instrument does
_REGISTER_META_RX = re.compile(r"register version in force from \S+|registered \d{4}-\d{2}-\d{2}; commencement \d{4}-\d{2}-\d{2}", re.IGNORECASE)
_SUBSTANCE_WORDS = 1                # new words a summary must add; a headline-only item adds none


def _has_substance(i: be.IncidentView) -> bool:
    """A report states something beyond its title."""
    words = lambda text: set(re.findall(r"[a-z]{4,}", _plain(text)))
    return any(len(words(_REGISTER_META_RX.sub(" ", r.get("summary") or "")) - words(r.get("title") or "")) >= _SUBSTANCE_WORDS
               for r in _originals(i))


def value_items(ev: be.EvidenceSet, *, shown: str = "", exclude: list[be.IncidentView] | None = None, limit: int = LIMIT) -> list[be.IncidentView]:
    """The existing "worth knowing" candidates (all its quality and evidence gates apply), idea-bearing ones first."""
    taken = list(exclude or [])
    pool = [i for i, _category, _score in be.worth_knowing(ev, limit=20)]
    pool.sort(key=lambda i: not _IDEA_RX.search(i.headline + " " + " ".join(r.get("summary") or "" for r in _originals(i))))   # stable
    out: list[be.IncidentView] = []
    for i in pool:
        if len(out) >= limit:
            break
        if i.event_type == "cyber_incident" or (_HARM_RX.search(i.headline) and not _IDEA_RX.search(i.headline)):
            continue
        if not _has_substance(i):
            continue
        if _STATUS_ENTRY_RX.search(i.headline) or _already_shown(i, shown) or any(_same(i, o) for o in taken) or any(is_research_source(r.get("source_name"), r.get("url")) for r in i.reports):
            continue
        taken.append(i)
        out.append(i)
    return out


def _source(i: be.IncidentView) -> str:
    originals = _originals(i) or i.reports
    return originals[0].get("source_name") or originals[0].get("publisher") or "source not named"


def _headline(i: be.IncidentView) -> str:
    text = " ".join(i.headline.split())
    return text if len(text) <= _HEADLINE_MAX else text[:_HEADLINE_MAX].rsplit(" ", 1)[0] + "…"


def selected_count(delivered: str) -> int:
    """Items already added to ``delivered`` on stated consequence."""
    count, inside = 0, False
    for line in delivered.split("\n"):
        if line.startswith("<b>"):
            inside = any(h in line for h in _SELECTED_HEADINGS)
        elif inside and line.startswith(("• ", "- ")):
            count += 1
    return count


def section_lines(ev: be.EvidenceSet, *, shown: str = "", env: dict | None = None, room: int = COMBINED_LIMIT) -> list[str]:
    """Telegram-HTML lines for the sections that are switched on and have something. [] otherwise: an empty section is not announced."""
    lines: list[str] = []
    watch = watch_items(ev, shown=shown, limit=min(LIMIT, room)) if _on(WATCH_FLAG, env) else []
    if watch:
        lines += ["", f"<b>{WATCH_HEADING}</b>"]
        lines += [html.escape(f"• {_headline(i)} ({_source(i)}). Single source; not confirmed or corroborated.", quote=False) for i in watch]
    value = value_items(ev, shown=shown, exclude=watch, limit=max(0, min(LIMIT, room - len(watch)))) if _on(VALUE_FLAG, env) else []
    if value:
        lines += ["", f"<b>{VALUE_HEADING}</b>"]
        lines += [html.escape(f"• {_headline(i)} ({_source(i)})" + ("; via an aggregator feed, not verified." if i.evidence_status == "unverified" else "."),
                              quote=False) for i in value]
    return lines


def add_to_brief(text: str, events, *, previous: str | None = None, now: datetime | None = None, env: dict | None = None) -> str:
    """``text`` with the sections placed in the delivered part. ``events``: ``brief_evidence.load_events`` rows, or a function returning them.
    ``previous``: the last stored brief, so an item already given is not repeated. Never raises: on any problem ``text`` is unchanged."""
    if not (_on(WATCH_FLAG, env) or _on(VALUE_FLAG, env)):
        return text
    try:
        rows = events() if callable(events) else events
        rows = [r for r in rows or [] if not permissions.excluded_publisher(r.get("source"), r.get("source_id"), r.get("url"))]
        if not rows:
            return text
        ev = be.build_evidence(rows, now=now or datetime.now(timezone.utc), window_hours=WINDOW_HOURS)
        delivered = brief_compact.delivered_part(text)
        lines = section_lines(ev, shown=delivered + "\n" + brief_compact.delivered_part(previous or ""), env=env,
                              room=max(0, COMBINED_LIMIT - selected_count(delivered)))
        if not lines:
            return text
        return p3_delivery.place(text, "\n".join(lines).strip())
    except Exception as exc:  # noqa: BLE001 - an optional section must never stop or empty a brief
        log.warning("discovery sections unavailable: %s", type(exc).__name__)
        return text


# ── discovery over held items (PDB_P3_DISCOVERY) ──────────────────────────────
# Three modes. Directed: an item bears on a requirement or strategic question by wording. Adjacent: it touches a neighbouring subject
# only. Open: it matches nothing we asked about, sampled one per field. Nothing is scored; a cap is a cap, never a quota. This neither
# selects nor ranks what a brief delivers.

DISCOVERY_FLAG = "PDB_P3_DISCOVERY"
QUESTIONS_PATH = Path(__file__).resolve().parent.parent / "config" / "discovery_requirements.json"
DIRECTED_LIMIT, ADJACENT_LIMIT, OPEN_LIMIT, MISS_LIMIT = 8, 5, 7, 10
DIMENSIONS = ("consequence", "relevance", "novelty", "connectivity", "anticipation", "challenge", "learning", "transferability")
_NOT_ASSESSED = "not assessed"
_FORWARD_RX = re.compile(r"\b(?:will|plans? to|propos\w+|consultation|forecast\w*|outlook|draft|roadmap|by 20[2-9]\d)\b", re.IGNORECASE)
_DISPUTE_RX = re.compile(r"\b(?:myth|overturns?|rethink\w*|revisit\w*|contrary to|disput\w+|debunk\w*|challeng(?:es|ing) the|not what)\b",
                         re.IGNORECASE)
_FINDING_RX = re.compile(r"\b(?:study|research\w*|evidence|findings?|finds?|shows?|why|how|measur\w+|survey|analysis|history|trends?|"
                         r"first time|discover\w+|lessons?)\b", re.IGNORECASE)
# notices about an organisation's own business: never offered as something to think about
_NOTICE_RX = re.compile(r"\b(?:webinar|podcast|register now|call for (?:papers|applications)|appoint\w+|vacanc\w+|annual report|agenda|"
                        r"photo essay|newsletter|scheduled maintenance|auction results?|statistical release|weekly report|"
                        r"enforcement action with former|general licen[cs]e|designations? (?:update|removals?)|notice of ofac|approval of statement)\b", re.IGNORECASE)
_DROPPED = ("DISCARD", "IGNORE", "ARCHIVE", "SUPPRESS", "SUPPRESSED")


def discovery_enabled(env: dict | None = None) -> bool:
    return _on(DISCOVERY_FLAG, env)


def discovery_config(path: Path | None = None) -> dict:
    cfg = json.loads(Path(path or QUESTIONS_PATH).read_text(encoding="utf-8"))
    seen = set()
    for q in cfg["strategic_questions"]:
        if q["id"] in seen or q["domain"] not in cfg["domains"] or not q.get("question") or not q.get("would_change_mind"):
            raise ValueError(f"strategic question {q.get('id')}: unique id, known domain, question and would_change_mind are required")
        seen.add(q["id"])
    return cfg


def held_items(rows) -> list[dict]:
    """Stored or collected rows in one shape, after the publisher rules. Accepts raw_title/title, source_name/source."""
    rows = [dict(r) for r in rows or [] if isinstance(r, dict)]
    for r in rows:
        r["source_name"] = (r.get("source_name") or r.get("source")
                            or (r.get("intelligence_source_registry") or {}).get("source_name") or "")
    out = []
    for r in permissions.mask_rows(rows):
        item = {"title": " ".join(str(r.get("raw_title") or r.get("title") or "").split()), "source": r["source_name"],
                "summary": str(r.get("raw_summary") or r.get("summary") or ""), "url": r.get("canonical_url") or r.get("url") or "",
                "at": str(r.get("published_at") or r.get("collected_at") or ""), "suppressed": bool(r.get("suppressed"))}
        item.update({k: r.get(k) for k in ("event_type", "risk_rating", "customer_impact", "materiality", "disposition",
                                           "operational_relevance", "event_id")})
        if item["title"] and not permissions.excluded_record(item):
            out.append(item)
    return out


def _matchers(cfg: dict, decided: dict) -> tuple[list[dict], list[dict], dict]:
    """(direct, adjacent, text of each requirement or question) in the form ``requirements.tag_item`` reads."""
    direct, near, text = list(pir.load_pirs()), [], {}
    text.update({p["id"]: p["question"] for p in direct})
    near += [{"id": k, "priority": "X", "terms": v} for k, v in cfg.get("pir_adjacent", {}).items()]
    for q in cfg["strategic_questions"]:
        if decided.get(q["id"]) in ("declined", "closed"):
            continue
        text[q["id"]] = q["question"]
        direct.append({"id": q["id"], "priority": "X", "terms": q.get("terms", []), "context": q.get("context", [])})
        near.append({"id": q["id"], "priority": "X", "terms": q.get("adjacent", [])})
    return direct, near, text


# A name stated as an administrative area is geography ("Municipality: Greater Bendigo" is a place, not a bank). The field or
# area form is removed before wording is matched; the same name anywhere else in the record still counts.
_AREA_RX = re.compile(r"(?i:\b(?:municipality|local government area|lga|council area|suburb|region|district))\s*:\s*[^|\n]*"
                      r"|\b(?:Greater|City of|Shire of|Town of)\s+[A-Z][A-Za-z'-]+(?!\s+(?:and\s+\w+\s+)?Bank\b)")


def matching_view(item: dict) -> dict:
    """The fields the wording matchers read, with stated geography taken out."""
    return {"title": _AREA_RX.sub(" ", item["title"]), "summary": _AREA_RX.sub(" ", item["summary"]),
            "event_type": item.get("event_type")}


def domain_of(item: dict, cfg: dict) -> str:
    if known := cfg.get("source_domains", {}).get(item["source"]):
        return known
    found = pir.tag_item({"title": item["title"], "summary": item["summary"]},
                         [{"id": d, "priority": "X", "terms": t} for d, t in cfg.get("domain_terms", {}).items()])
    return found.matches[0].pir_id if found.matches else "unclassified"


def _grouped(items: list[dict]) -> list[dict]:
    """One entry per headline. Copies are counted by publisher family and are never read as corroboration."""
    groups: dict[str, dict] = {}
    for item in sorted(items, key=lambda x: (x["at"], x["source"]), reverse=True):
        key = " ".join(re.sub(r"[^a-z0-9]+", " ", ed.core_title(item["title"]).casefold()).split()) or item["title"].casefold()
        group = groups.setdefault(key, {**item, "publishers": []})
        family = publisher_family(item["source"], item["title"])
        if family not in group["publishers"]:
            group["publishers"].append(family)
        group["suppressed"] = group["suppressed"] and item["suppressed"]
    return list(groups.values())


def _title_words(title: str) -> set[str]:
    return set(re.findall(r"[a-z]{5,}", title.casefold()))


def significance(item: dict, matches: list, near: list, texts: dict, pool: list[dict]) -> dict:
    """The doctrine's eight dimensions, each in words. What cannot be told from the held text says "not assessed"."""
    head = item["title"]
    out = dict.fromkeys(DIMENSIONS, _NOT_ASSESSED)
    if found := _SEVERE_RX.search(head):
        out["consequence"] = f"the headline states '{found.group(0).lower()}'; its effect is not established"
    elif pir.is_high_severity(item):
        out["consequence"] = "stored classifier fields mark it high severity; the effect is not established here"
    else:
        out["consequence"] = "none stated in the held text"
    if matches:
        out["relevance"] = "; ".join(f"bears on {m.pir_id} by wording ({m.basis}): {texts[m.pir_id]}" for m in matches[:2])
    elif near:
        out["relevance"] = "; ".join(f"next to {m.pir_id} ({m.basis}), not directly on it" for m in near[:2])
    else:
        out["relevance"] = "matches no requirement or strategic question: offered for breadth only"
    words = _title_words(head)
    earlier = next((o for o in pool if o["at"] < item["at"] and len(words & _title_words(o["title"])) >= 4), None)
    out["novelty"] = (f"may not be new: wording close to an earlier held item ({earlier['title'][:90]})" if earlier
                      else "no earlier held item with close wording (word comparison only)")
    linked = list(dict.fromkeys(m.pir_id for m in [*matches, *near]))
    out["connectivity"] = (f"touches {', '.join(linked[:4])} by wording; no relationship is established" if len(linked) > 1
                           else "none found by wording")
    if found := _FORWARD_RX.search(head):
        out["anticipation"] = f"looks forward ('{found.group(0).lower()}'); nothing is monitoring it yet"
    if found := _DISPUTE_RX.search(head):
        out["challenge"] = f"wording suggests it disputes something ('{found.group(0).lower()}'); not compared with any held judgement"
    if is_research_source(item["source"], item["url"]):
        out["learning"] = "research source: a method or result to read, not peer review or an established finding"
    elif found := _FINDING_RX.search(head):
        out["learning"] = f"explanatory or evidential wording ('{found.group(0).lower()}'); content not read"
    out["transferability"] = "not assessed: needs a recorded and checked mechanism, dependency or control"
    return out


def _spread(candidates: list[dict], key, limit: int) -> list[dict]:
    """One per key and per source first, then fill. A source never takes more than two places."""
    out, keys, sources = [], set(), {}
    for first_pass in (True, False):
        for c in candidates:
            source = c["source"]
            if len(out) >= limit or c in out or sources.get(source, 0) >= (1 if first_pass else 2) or (first_pass and key(c) in keys):
                continue
            out.append(c)
            keys.add(key(c))
            sources[source] = sources.get(source, 0) + 1
    return out


def _lead(item: dict, mode: str, matches: list, near: list, texts: dict, pool: list[dict], domain: str) -> dict:
    return {"mode": mode, "title": item["title"], "source": item["source"], "url": item["url"], "at": item["at"][:10], "domain": domain,
            "ties": [m.pir_id for m in (matches or near)], "publishers": len(item["publishers"]),
            "corroboration": ("one publisher in what is held: reported, not corroborated" if len(item["publishers"]) == 1
                              else f"{len(item['publishers'])} publishers carry this headline; their independence is not established"),
            "significance": significance(item, matches, near, texts, pool)}


def gaps(tagged: list[tuple], cfg: dict, texts: dict, delivered: str = "") -> dict:
    """What the held items do not show: requirements with nothing, fields not collected or resting on one source, declared source
    gaps, and items that were filtered out or not delivered although they match a requirement. Absence here is not non-occurrence."""
    hit = {m.pir_id for _i, matches, _n, _d in tagged for m in matches}
    sources: dict[str, set] = {}
    for item, _m, _n, domain in tagged:
        sources.setdefault(domain, set()).add(item["source"])
    shown = _plain(delivered)
    severe = lambda i: bool(_SEVERE_RX.search(i["title"])) or pir.is_high_severity(i)
    possible, bulk = [], {}
    for item, matches, _near, _domain in tagged:
        ids = [m.pir_id for m in matches]
        if not ids:
            continue
        if item["suppressed"] or str(item.get("disposition") or "").upper() in _DROPPED:
            why = "filtered out at collection or triage"
        elif shown and severe(item) and _plain(ed.core_title(item["title"]))[:60] not in shown:
            why = "severe wording, not in the delivered text given"
        else:
            continue
        if item["title"].startswith("CVE-") or _STATUS_ENTRY_RX.search(item["title"]) or _NOTICE_RX.search(item["title"]):
            bulk[item["source"]] = bulk.get(item["source"], 0) + 1       # routine entries: counted, never listed one by one
            continue
        possible.append({"title": item["title"], "source": item["source"], "ties": ids, "why": why, "severe": severe(item)})
    possible.sort(key=lambda p: not p["severe"])
    return {"requirements_without_evidence": [{"id": k, "question": v} for k, v in texts.items() if k not in hit],
            "domains_not_collected": [d for d in cfg["domains"] if d not in sources],
            "domains_single_source": sorted(d for d, s in sources.items() if len(s) == 1 and d != "unclassified"),
            "declared_source_gaps": {p["id"]: p["gaps"] for p in pir.load_pirs() if p.get("gaps")},
            "possible_misses": possible[:MISS_LIMIT], "possible_misses_total": len(possible),
            "routine_filtered_by_source": dict(sorted(bulk.items(), key=lambda kv: -kv[1])),
            "note": "Possible misses are for a person to judge. No held item is not evidence that nothing happened."}


def discover(rows, *, delivered: str = "", decided: dict | None = None, cfg: dict | None = None) -> dict:
    """Directed, adjacent and open leads over held ``rows``, with the gaps. ``decided``: {question id: agenda status}. No model, no
    network. Leads are unverified headlines tied by wording."""
    cfg = cfg or discovery_config()
    direct, neighbours, texts = _matchers(cfg, decided or {})
    items = _grouped(held_items(rows))
    tagged = []
    for item in items:
        view = matching_view(item)
        matches = pir.tag_item(view, direct).strong_matches
        near = [m for m in pir.tag_item(view, neighbours).strong_matches if m.pir_id in texts] if not matches else []
        domain = domain_of(item, cfg)
        if domain == "unclassified":                     # an unmapped source takes the field of the question it touches
            asked = {q["id"]: q["domain"] for q in cfg["strategic_questions"]}
            domain = next((asked[m.pir_id] for m in [*matches, *near] if m.pir_id in asked), domain)
        tagged.append((item, [m for m in matches if m.pir_id != "X1"], near, domain))
    usable = [t for t in tagged if not (_STATUS_ENTRY_RX.search(t[0]["title"]) or t[0]["title"].startswith("CVE-")
                                        or _NOTICE_RX.search(t[0]["title"]) or t[0]["suppressed"])]
    # newest first (the grouping order), then a stated disruption, then a strategic question before a standing requirement
    usable.sort(key=lambda t: (not _SEVERE_RX.search(t[0]["title"]), not any(m.pir_id.startswith("Q-") for m in [*t[1], *t[2]]),
                               not _FINDING_RX.search(t[0]["title"])))
    found = {t[0]["title"]: t for t in usable}
    pick = lambda chosen, key, limit: _spread([t[0] for t in chosen], lambda c: key(found[c["title"]]), limit)
    modes = {
        "directed": pick([t for t in usable if t[1]], lambda t: next((m.pir_id for m in t[1] if m.pir_id.startswith("Q-")), t[1][0].pir_id),
                         DIRECTED_LIMIT),
        "adjacent": pick([t for t in usable if not t[1] and t[2]], lambda t: t[2][0].pir_id, ADJACENT_LIMIT),
        # open: only a headline that offers something to read, one per field; never a filler
        "open": [],
    }
    fields: set = set()
    for item, matches, near, domain in usable:
        if (not matches and not near and domain not in fields and domain != "unclassified" and len(modes["open"]) < OPEN_LIMIT
                and _FINDING_RX.search(item["title"]) and len(item["title"].split()) >= 6):
            fields.add(domain)
            modes["open"].append(item)
    leads = {mode: [_lead(i, mode, found[i["title"]][1], found[i["title"]][2], texts, items, found[i["title"]][3]) for i in chosen]
             for mode, chosen in modes.items()}
    counts = {"items": len(items), "directed": sum(bool(t[1]) for t in tagged),
              "adjacent": sum(not t[1] and bool(t[2]) for t in tagged), "unmatched": sum(not t[1] and not t[2] for t in tagged)}
    return {**leads, "counts": counts, "gaps": gaps(tagged, cfg, texts, delivered),
            "note": "Headlines tied by wording, not read or verified. A discovery aid; it ranks and publishes nothing."}


def discovery_lines(result: dict) -> list[str]:
    """Plain text for the command line."""
    n = result["counts"]
    summary = (f"{n['items']} distinct headlines: {n['directed']} tied to a requirement or question, {n['adjacent']} adjacent, "
               f"{n['unmatched']} matching nothing.")
    out = [summary]
    for mode in ("directed", "adjacent", "open"):
        out += ["", f"{mode.upper()} ({len(result[mode])})"] + ([] if result[mode] else ["  nothing"])
        for lead in result[mode]:
            out += [f"- [{lead['domain']}] {lead['title']} ({lead['source']}, {lead['at']}). {lead['corroboration']}."]
            said = {k: v for k, v in lead["significance"].items() if not v.startswith((_NOT_ASSESSED, "none ", "no earlier"))}
            out += [f"    {k}: {v}" for k, v in said.items()]
            out += [f"    nothing to say from the held text: {', '.join(k for k in DIMENSIONS if k not in said)}"]
    g = result["gaps"]
    out += ["", "GAPS", f"  no held item for: {', '.join(x['id'] for x in g['requirements_without_evidence']) or 'none'}",
            f"  fields not collected: {', '.join(g['domains_not_collected']) or 'none'}",
            f"  fields resting on one source: {', '.join(g['domains_single_source']) or 'none'}",
            f"  declared source gaps: {'; '.join(f'{k}: {chr(44).join(v)}' for k, v in g['declared_source_gaps'].items()) or 'none'}",
            f"  possible misses: {g['possible_misses_total']}",
            "  routine entries filtered, counted only: "
            + ("; ".join(f"{k} {v}" for k, v in list(g["routine_filtered_by_source"].items())[:5]) or "none")]
    out += [f"  - {p['title']} ({p['source']}; {', '.join(p['ties'])}; {p['why']})" for p in g["possible_misses"]]
    return [*out, "", g["note"], result["note"]]
