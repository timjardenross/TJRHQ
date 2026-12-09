"""One significance-led morning edition across world, strategic and intellectual intelligence (flag EDITION_SIGNIFICANCE_V1, default OFF).

The delivered edition chose only from two paths: incidents that passed the resilience materiality rule, and regulator releases. Other
eligible stored material (official statements abroad, energy and economics, internet infrastructure, cyber research, research papers,
data and ideas) was collected and then classified "other" and never read. This module assesses that material beside the regulator
releases on stated criteria, orders everything by significance rather than by category, and attaches the existing cumulative record
(standing judgements, investigation assessments, standing requirements) where a development bears on it.

Ordering is explicit and lexicographic, not a weighted score: a stated consequence first, then the number of criteria met, then
independent corroboration, then official origin, then recency. Every shown item says which criteria it met.

Epistemic labels, printed with every analytical line:
- [standing judgement ...] / [investigation assessment ...] / [standing requirement ...]: cumulative record, written before today.
- [rule-based]: generated today by fixed rules from headline wording. Not analysis.
Connections found here are shared subject terms only; a causal link is never claimed.

Pure apart from ``load_records`` and ``load_domains`` (read-only, fail soft). No model call, no network.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from intelligence.brief import story_consolidation as sc

log = logging.getLogger(__name__)

FLAG = "EDITION_SIGNIFICANCE_V1"
DOMAINS_PATH = Path(__file__).resolve().parents[2] / "config" / "edition_domains.json"
DEPENDENCIES_PATH = Path(__file__).resolve().parents[2] / "config" / "dependency_knowledge.json"
LAYERS = ("world", "strategic", "intellectual")
LAYER_NAMES = {"world": "World", "strategic": "Strategic", "intellectual": "Intellectual"}

SIGNIFICANCE_HEADING = "DEVELOPMENTS ORDERED BY SIGNIFICANCE (ALL DOMAINS)"
CONNECTIONS_HEADING = "CONNECTIONS, EXPLANATIONS AND IMPLICATIONS"
HORIZONS_HEADING = "FORWARD HORIZONS"
SHOWN_LIMIT = 8                   # the reader receives every shown item: the cap is the edition's, not the renderer's
BREADTH_MIN_CRITERIA = 2          # a layer's best item is guaranteed a place only when it meets at least this many criteria

EPISTEMIC_KEY = ("Labels: [standing judgement], [investigation assessment] and [standing requirement] are the cumulative record written "
                 "before today; [rule-based] lines are generated today by fixed rules from headline wording and are not analysis. "
                 "Connections are shared subject terms; no causal link is claimed.")


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


# ── criteria (headline and summary wording only) ─────────────────────────────

_CONSEQUENCE_RX = re.compile(
    r"\b(?:sanction\w*|tariffs?|export controls?|ceasefire|invasion|invade\w*|missiles?|air ?strikes?|drone strikes?|troops|nuclear|coup|"
    r"default\w*|recession|inflation|interest rates?|rate (?:cut|rise|hike)s?|shortages?|blackouts?|load.shedding|outages?|breach\w*|"
    r"ransomware|zero.day|actively exploited|exploited|emergency|evacuat\w+|bans?|banned|record (?:high|low)|collapse\w*|bankrupt\w*|"
    r"insolven\w+|price caps?|supply chains?|critical infrastructure|cable (?:cut|damage\w*|fault\w*)|sabotage|espionage|state.sponsored|"
    r"warnings?|security alert|cyber.?attacks?|attack(?:s|ed)? on|seized|blockade|disrupt\w*)\b", re.IGNORECASE)
_SCOPE_RX = re.compile(r"\b(?:global\w*|worldwide|nationwide|international|across (?:the )?(?:country|europe|region|world)|"
                       r"(?:millions?|billions?) (?:of )?(?:people|customers|users|households|residents|accounts|devices)|"
                       r"all (?:households|customers|users)|systemic)\b", re.IGNORECASE)
# Routine classes (Captain, 8 Dec 2026): they never displace assessed or more consequential intelligence. Code classifies only to demote;
# nothing is promoted by wording. A routine item reaches the ranked list only when the standing record cites it as evidence.
_INDIVIDUAL_RX = re.compile(r"\b(?:bans?|banned|disqualif\w*|permanently bans|former (?:\w+ ){0,2}(?:adviser|director|ceo|executive|manager|"
                            r"broker|planner)|against (?:a |the )?former)\b", re.IGNORECASE)
_SYSTEMIC_RX = re.compile(r"\b(?:banks?|insurers?|super(?:annuation)? funds?|exchanges?|clearing|settlement|market operators?|payments? systems?|"
                          r"critical infrastructure|sector-wide|industry-wide)\b", re.IGNORECASE)
ROUTINE_ENFORCEMENT = "regulator action against an individual"
ROUTINE_VENDOR = "vendor service incident abroad"


def routine(c: Candidate) -> str:
    """The routine class of an item, or "". Vendor status pages and enforcement against one person are routine."""
    if "status" in c.source.lower() and c.origin == "incident":
        return ROUTINE_VENDOR
    text = f"{c.title} {c.summary[:300]}"
    if c.origin == "regulation" and _INDIVIDUAL_RX.search(text) and not _SYSTEMIC_RX.search(text):
        return ROUTINE_ENFORCEMENT
    return ""


_ANTICIPATION_RX = re.compile(
    r"\b(?:will|plans? to|expected to|set to|comes? into (?:force|effect)|consultation|deadline|forecasts?|outlook|roadmap|"
    r"propos(?:al|ed|es)|by (?:20\d\d|january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"from (?:20\d\d|january|february|march|april|may|june|july|august|september|october|november|december))\b", re.IGNORECASE)
_NOVELTY_RX = re.compile(r"\b(?:novel|first|new (?:attack|method|approach|technique|class|model)|we (?:propose|show|present|introduce|find)|"
                         r"breakthrough|outperform\w*|state.of.the.art|unprecedented|discover\w*)\b", re.IGNORECASE)
_LEARNING_RX = re.compile(r"\b(?:decision\w*|resilien\w+|system\w*|behaviou?r\w*|incentives?|trust|measur\w+|evidence|bias\w*|risks?|"
                          r"failures?|cooperation|productivity|attention|leadership|uncertain\w*|feedback|complexity|learning|"
                          r"institution\w*|adapt\w*)\b", re.IGNORECASE)
_STRATEGIC_INTEREST_RX = re.compile(r"\b(?:post.quantum|quantum|llms?|large language|ai agents?|agentic|artificial intelligence|"
                                    r"side.channel|supply.chain|ransomware|zero.knowledge|fuzz\w*|vulnerab\w+|privacy|semiconductor\w*|"
                                    r"chips?|data cent(?:re|er)s?|subsea|undersea|bgp|routing|dns|payments?|grid|batter\w+)\b", re.IGNORECASE)
_CHALLENGE_RX = re.compile(r"\b(?:contrary|challenges? (?:the )?(?:view|assumption|consensus)|overturn\w*|myths?|despite|surprising\w*|"
                           r"less than expected|more than expected|weaker than|stronger than|reverse\w*|u.turn)\b", re.IGNORECASE)

CONSEQUENCE, SCOPE, CORROBORATED, REQUIREMENT, CONNECTED, NOVEL, ANTICIPATES, LEARNING, CHALLENGE, STRATEGIC_INTEREST, DECISION = (
    "stated consequence", "wide scope", "independently corroborated", "bears on a standing requirement", "connects across domains",
    "novel finding", "anticipates a development", "transferable learning", "challenges an expectation", "touches a strategic interest",
    "a regulator's decision")
DEPENDENCY = "touches an Australian dependency"


@dataclass
class Candidate:
    ref: str                       # event id
    title: str
    summary: str
    source: str
    layer: str
    domain: str
    kind: str                      # official | specialist | research | ideas | news
    collected_at: str = ""
    origin: str = "breadth"        # breadth | regulation | incident
    reports: int = 1
    independent: int = 1
    lines: list[str] = field(default_factory=list)      # already-rendered lines (regulation, incident) kept as they are
    basis: list[str] = field(default_factory=list)      # criteria met, each "criterion (reason)"
    consequence: bool = False
    requirement: str = ""          # PIR id
    links: list[str] = field(default_factory=list)      # refs of candidates in another domain sharing subject terms
    judgement: dict | None = None  # register record that cites this development as evidence (same document address)
    urls: set[str] = field(default_factory=set)
    related: list[dict] = field(default_factory=list)   # register records sharing subject terms only: candidate links, not established
    routine: str = ""
    tier: int = 2                  # 1 material (decision or stated consequence), 2 other; routine and cited items are not ranked
    dating: str = ""               # publication time not established: shown as newly collected; never a ranking factor
    history: str = ""              # one related-history line (intelligence.related_history) when it develops an earlier item
    continuing: bool = False       # a further report of a development an earlier edition already carried, adding nothing
    story: tuple = ()              # (title, summary) of every report joined into this item, for related history
    sources: tuple = ()            # stored source names behind a regulation or incident candidate, for the rights check in build()
    dependency: str = ""           # dependency knowledge id the headline names (DEPENDENCY criterion); context, never a consequence

    @property
    def criteria(self) -> int:
        return len(self.basis)

    def key(self):
        return (self.tier, not self.consequence, -self.criteria, -self.independent, self.kind != "official", _neg_time(self.collected_at), self.ref)

    @property
    def label(self) -> str:
        return f"{LAYER_NAMES.get(self.layer, self.layer)} · {self.domain}"


def _neg_time(value: str) -> float:
    try:
        return -datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _hit(rx: re.Pattern, text: str) -> str:
    m = rx.search(text or "")
    return m.group(0).lower() if m else ""


# ── configuration and register (read-only, fail soft) ─────────────────────────

def load_domains(path: Path | None = None) -> dict:
    """{"sources": {name: [layer, domain, kind]}, "domains": {domain: why}, "dependencies": [...]}. {} when unreadable: no breadth item
    is then read. ``dependencies`` comes from the shared dependency knowledge (also read by the AI tasks, unchanged here) less the
    edition's ``dependency_terms_excluded``: words too general to show that a headline is about the dependency. [] when unreadable."""
    try:
        data = json.loads(Path(path or DOMAINS_PATH).read_text())
        return {"sources": {k: v for k, v in data.get("sources", {}).items() if isinstance(v, list) and len(v) == 3},
                "domains": dict(data.get("domains", {})),
                "dependencies": load_dependencies(data.get("dependency_terms_excluded") or [])}
    except (OSError, ValueError) as exc:
        log.warning("[significance-edition] domain map unreadable: %s", type(exc).__name__)
        return {}


def load_dependencies(excluded: list[str], path: Path | None = None) -> list[dict]:
    """[{id, why, rx}] for each dependency with at least one specific term left. Fail soft: [] (the criterion is then never met)."""
    try:
        entries = json.loads(Path(path or DEPENDENCIES_PATH).read_text()).get("entries") or []
    except (OSError, ValueError) as exc:
        log.warning("[significance-edition] dependency knowledge unreadable: %s", type(exc).__name__)
        return []
    drop = {str(t).lower() for t in excluded}
    out = []
    for e in entries:
        terms = [t for t in e.get("terms") or [] if str(t).lower() not in drop]
        if e.get("id") and terms:
            out.append({"id": str(e["id"]), "why": str(e.get("why_it_matters") or ""),
                        "rx": re.compile(r"\b(?:" + "|".join(re.escape(t) for t in terms) + r")\b", re.IGNORECASE)})
    return out


def dependency_of(c: Candidate, dependencies: list[dict]) -> tuple[dict, str] | None:
    """The first dependency a development abroad names in its headline, with the matched term. Headline only: a summary mention is
    too weak to say the development is about the dependency. Regulator releases and Australian incidents are not checked: the
    criterion exists to surface indirect exposure from abroad."""
    if c.origin != "breadth":
        return None
    for d in dependencies:
        if m := d["rx"].search(c.title):
            return d, m.group(0).lower()
    return None


def _record_day(r: dict) -> str:
    return str(r.get("run_date") or r.get("at") or r.get("first_issued") or "")[:10]


def standing_records(records: list[dict], today: date, *, kind: str) -> list[dict]:
    """Judgement-format records current on ``today``: the latest version per id written on or before today, not retired, review date not
    passed, and (for the judgement register) whose latest version passed evidence review. Replays never see later records."""
    from intelligence.judgement_brief import _failed_reviews
    held = [r for r in records if _record_day(r) and _record_day(r) <= today.isoformat()]
    latest: dict[str, dict] = {}
    retired: set[str] = set()
    for r in held:
        if r.get("type") == "judgement" and r.get("id"):
            latest[r["id"]] = r
            retired.discard(r["id"])
        elif r.get("type") == "retire":
            retired.add(str(r.get("id")))
    failed, passed = _failed_reviews(held)
    from intelligence.judgements import dev_drafts_allowed
    drafts = kind == "judgement" and dev_drafts_allowed()
    out = []
    for jid, j in latest.items():
        if jid in retired or str(j.get("review_by") or "9999") < today.isoformat():
            continue
        if kind == "judgement" and jid not in passed:
            if not drafts or jid in failed:
                continue
            j = {**j, "_unreviewed": True}
        out.append({**j, "_kind": kind})
    return out


def load_records(today: date) -> list[dict]:
    """Standing judgements and investigation assessments for ``today``. [] on any problem: the edition is then built without them."""
    out: list[dict] = []
    for kind, env, default in (("judgement", "PDB_JUDGEMENTS_DIR", "/var/lib/tjrhq/judgements"),
                               ("investigation", "INTEL_INVESTIGATIONS_DIR", "/var/lib/tjrhq/investigations")):
        path = Path(os.environ.get(env) or default) / "register.jsonl"
        try:
            rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
            out += standing_records(rows, today, kind=kind)
        except (OSError, ValueError) as exc:
            log.info("[significance-edition] %s register not read: %s", kind, type(exc).__name__)
    return out


def _record_text(j: dict) -> str:
    facts = " ".join(str(f.get("text") or "") for f in j.get("facts") or [] if isinstance(f, dict))
    return f"{j.get('assessment') or ''} {facts} {j.get('implications') or ''}"


def _record_label(j: dict) -> str:
    when = str(j.get("first_issued") or j.get("run_date") or "")[:10]
    confidence = j.get("confidence") or "unstated"
    name = "standing judgement" if j.get("_kind") == "judgement" else "investigation assessment"
    if j.get("_unreviewed"):
        from intelligence.judgements import DEV_DRAFT_LABEL
        name = f"judgement, {DEV_DRAFT_LABEL},"
    return f"[{name} {j.get('id')}, {when}, {confidence} confidence]"


def _first_sentence(text: object, most: int = 220) -> str:
    s = re.split(r"(?<=[.!?])\s+", str(text or "").strip())[0]
    return s if len(s) <= most else s[: most - 1].rsplit(" ", 1)[0] + "…"


# ── publisher rights (re-checked at selection, fail closed) ───────────────────

def current_rights():
    """The scheduler's publisher rights as they are now, or None when they cannot be read. Read on every build, never cached, so a
    change after configuration takes effect at the next edition."""
    try:
        from core.security import public_agent_route as restrictions
        return restrictions.source_rights()
    except Exception:  # noqa: BLE001 - fail closed: unreadable rights are not rights
        return None


def source_use_now(name: str, source_id: str, rights) -> str:
    """"full", "headline" (title and link only) or "" (not to be used). Anything that cannot be resolved is "".
    The scheduler's own ``source_use`` answers for sending text to a model, where metadata-only and metadata-plus-model modes differ.
    Publication is stricter in one way only: any metadata mode means title and link, never a summary."""
    if rights is None:
        return ""
    try:
        from core.security import public_agent_route as restrictions
        paused, modes = rights
        keys = {restrictions._norm(name), restrictions._norm(source_id)} - {""}
        if not keys or restrictions._NEVER.search(name) or keys & paused:
            return ""
        given = {modes[k] for k in keys if k in modes}
        if not given or given == {"full"}:
            return "full"
        return "headline"
    except Exception:  # noqa: BLE001 - fail closed
        return ""


def apply_rights(events: list[dict], rights=None, mapped=None) -> tuple[list[dict], dict[str, int]]:
    """Events as the edition may use them. A source whose current rights are full passes as stored. A headline-only source keeps its
    title, link and dates and loses its summary, so no summary text is classified, joined into a story or published. A paused,
    denied or unresolved source is dropped. If rights cannot be read at all, nothing from any source is used. Returns the events and
    counts ``{"headline": n, "withheld": n}`` (counts only; no text). ``mapped``: only sources in this collection are judged (the edition
    reads no others); the rest pass through untouched."""
    rights = current_rights() if rights is None else rights
    out, counts = [], {"headline": 0, "withheld": 0}
    for e in events:
        if mapped is not None and str(e.get("source") or "") not in mapped:
            out.append(e)
            continue
        use = source_use_now(str(e.get("source") or ""), str(e.get("source_id") or ""), rights)
        if use == "full":
            out.append(e)
        elif use == "headline":
            out.append({**e, "summary": "", "_rights": "headline"})
            counts["headline"] += 1
        else:
            counts["withheld"] += 1
    return out, counts


# ── candidates ────────────────────────────────────────────────────────────────

def breadth_candidates(events: list[dict], used: set[str], domains: dict) -> list[Candidate]:
    """Stored items from mapped sources that neither the incident path nor the regulation path used. Unmapped sources are not read:
    the map is the eligibility decision for this edition, kept in configuration where it can be reviewed."""
    sources = domains.get("sources") or {}
    reports = []
    meta = {}
    dating: dict[str, str] = {}
    for e in events:
        eid = str(e.get("id") or "")
        name = str(e.get("source") or "")
        if not eid or eid in used or name not in sources:
            continue
        layer, domain, kind = sources[name]
        if layer not in LAYERS:
            continue
        reports.append(sc.Report(id=eid, title=str(e.get("title") or ""), summary=str(e.get("summary") or ""), source=name,
                                 family=name, url=str(e.get("url") or ""), collected_at=str(e.get("collected_at") or "")))
        meta[eid] = (layer, domain, kind)
        dating[eid] = str(e.get("_dating") or "")
    out = []
    for story in sc.consolidate(reports):
        lead = story.reports[-1]                         # the latest report carries the story's current wording
        layer, domain, kind = meta[lead.id]
        kinds = {meta[r.id][2] for r in story.reports}
        out.append(Candidate(ref=lead.id, title=lead.title, summary=lead.summary, source=lead.source, layer=layer, domain=domain,
                             kind="official" if "official" in kinds else kind, collected_at=lead.collected_at, reports=len(story.reports),
                             independent=story.independent_sources, urls={r.url for r in story.reports if r.url},
                             dating="" if any(not dating[r.id] for r in story.reports) else dating[lead.id],
                             story=tuple((r.title, r.summary) for r in story.reports)))
    return out


def assess(c: Candidate, pirs: list | None = None, dependencies: list[dict] | None = None) -> Candidate:
    """Fill ``basis`` and ``consequence`` from the item's own wording and origin. Idempotent. ``dependencies``: from ``load_domains``;
    None or [] leaves the Australian-dependency criterion unassessed."""
    text = f"{c.title} {c.summary[:600]}"
    basis = []
    research = c.kind in ("research", "ideas")
    if c.origin == "regulation" and c.consequence:
        basis.append(DECISION)
    if not research and (w := _hit(_CONSEQUENCE_RX, text)):
        basis.append(f"{CONSEQUENCE} ({w})")
        c.consequence = True
    if w := _hit(_SCOPE_RX, text):
        basis.append(f"{SCOPE} ({w})")
    if c.independent > 1:
        basis.append(f"{CORROBORATED} ({c.independent} sources)")
    if research and (w := _hit(_NOVELTY_RX, text)):
        basis.append(f"{NOVEL} ({w})")
    if research and (w := _hit(_STRATEGIC_INTEREST_RX, text)):
        basis.append(f"{STRATEGIC_INTEREST} ({w})")
    if (w := _hit(_LEARNING_RX, text)) and (research or c.layer == "intellectual"):
        basis.append(f"{LEARNING} ({w})")
    if w := _hit(_ANTICIPATION_RX, text):
        basis.append(f"{ANTICIPATES} ({w})")
    if w := _hit(_CHALLENGE_RX, text):
        basis.append(f"{CHALLENGE} ({w})")
    c.dependency = ""
    if dependencies and (hit := dependency_of(c, dependencies)):
        c.dependency = hit[0]["id"]
        basis.append(f"{DEPENDENCY} ({hit[0]['id']}: {hit[1]})")
    if pirs:
        from intelligence import requirements as req
        strong = sorted({m.pir_id for m in req.tag_item({"id": c.ref, "title": c.title, "summary": c.summary[:600]}, pirs).strong_matches})
        if strong:
            c.requirement = strong[0]
            basis.append(f"{REQUIREMENT} ({', '.join(strong[:3])})")
    c.basis = basis
    return c


def connect(cands: list[Candidate], records: list[dict]) -> None:
    """A development is connected to a standing record only when that record cites the same document as evidence (CONNECTED).
    Shared subject terms, between items or with a record, are candidate links: shown in the full text, never as a relationship."""
    bag = {c.ref: sc.words(f"{c.title}") for c in cands}
    for a in cands:
        for b in cands:
            if a is b or a.domain == b.domain:
                continue
            if len(bag[a.ref] & bag[b.ref]) >= 2:
                a.links.append(b.ref)
        cited = [j for j in records if a.urls & _evidence_urls(j)]
        if cited:
            a.judgement = cited[-1]
            a.basis.append(f"{CONNECTED} (cited as evidence in {a.judgement.get('id')})")
        a.related = [j for j in records if j not in cited and len(bag[a.ref] & sc.words(_record_text(j))) >= 3][:2]


def _evidence_urls(j: dict) -> set[str]:
    return {str(e.get("url")).strip() for e in j.get("evidence") or [] if isinstance(e, dict) and e.get("url")}


def order(cands: list[Candidate], limit: int = SHOWN_LIMIT) -> tuple[list[Candidate], list[Candidate]]:
    """(shown, held back). Significance order; then each layer's best item is guaranteed a place if it meets the breadth bar, taking the
    place of the lowest shown item from a layer that already has more than one. Nothing outranks a stated consequence by this rule."""
    ranked = sorted(cands, key=Candidate.key)
    shown = [c for c in ranked if c.criteria][:limit]          # an item meeting no stated criterion is never listed to fill the page
    for layer in LAYERS:
        if any(c.layer == layer for c in shown):
            continue
        best = next((c for c in ranked if c not in shown and c.layer == layer and c.criteria >= BREADTH_MIN_CRITERIA), None)
        if best is None:
            continue
        counts = {x: sum(1 for c in shown if c.layer == x) for x in LAYERS}
        out = next((c for c in reversed(shown) if counts[c.layer] > 1 and not c.consequence), None)
        if out is not None:
            shown[shown.index(out)] = best
    shown.sort(key=Candidate.key)
    return shown, [c for c in ranked if c not in shown]


# ── rendering ─────────────────────────────────────────────────────────────────

def _short(text: str, most: int = 150) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= most else text[: most - 1].rsplit(" ", 1)[0] + "…"


def why_it_matters(c: Candidate, pirs_by_id: dict, domains: dict) -> str:
    """Only the standing record, where it cites this development, says why it matters. A requirement's question or a domain sentence
    is context, not an assessment (Captain, 8 Dec 2026): it stays in the full text."""
    if c.judgement:
        return f"{_record_label(c.judgement)} {_first_sentence(c.judgement.get('assessment'))}"
    return ""


def context_line(c: Candidate, domains: dict) -> str:
    """One context line. A named Australian dependency is the more specific context: its standing description, labelled as inference
    because the report does not state the connection to Australia."""
    if c.dependency:
        why = next((d["why"] for d in domains.get("dependencies") or [] if d["id"] == c.dependency), "")
        if why:
            return f"    Context [rule-based; inference, not reported]: {why}"
    why = (domains.get("domains") or {}).get(c.domain)
    return f"    Context [rule-based]: {why}" if why else ""


def candidate_lines(c: Candidate, pirs_by_id: dict, domains: dict, names: dict[str, Candidate]) -> list[str]:
    if c.lines:
        head = [c.lines[0].replace("- ", f"- [{c.label}] ", 1), *c.lines[1:]]
    else:
        origin = {"official": "official statement", "research": "research", "ideas": "ideas and evidence", "specialist": "specialist analysis",
                  "news": "news report"}.get(c.kind, c.kind)
        more = f"; {c.reports} reports, {c.independent} source(s)" if c.reports > 1 else ""
        head = [f"- [{c.label}] {_short(c.title)} ({c.source}; {origin}{more}) [{c.ref[:8]}]"]
    if c.dating:
        head[0] = head[0].replace(f") [{c.ref[:8]}]", f"; {c.dating}) [{c.ref[:8]}]", 1)
    lines = [*head, f"    Significance: {'; '.join(c.basis) or 'no stated criterion met'}."]
    if c.history:
        lines.append(c.history)
    if why := why_it_matters(c, pirs_by_id, domains):
        lines.append(f"    Why it matters: {why}")
    if ctx := context_line(c, domains):
        lines.append(ctx)
    other = [names[r] for r in c.links if r in names][:2]
    for o in [*[f"{x.label} [{x.ref[:8]}]" for x in other], *[_record_label(j) for j in c.related]]:
        lines.append(f"    Candidate link, not assessed: shares subject terms with {o}.")
    return lines


def section_lines(shown: list[Candidate], held: list[Candidate], pirs: list, domains: dict) -> list[str]:
    pirs_by_id = {p.get("id"): p for p in pirs or []}
    names = {c.ref: c for c in [*shown, *held]}
    lines = [x for c in shown for x in candidate_lines(c, pirs_by_id, domains, names)]
    if not lines:
        return ["- No development in the mapped domains met a stated criterion in collected reporting. This is not an all-clear."]
    if held:
        per = {x: sum(1 for c in held if c.layer == x) for x in LAYERS}
        lines.append("- Not shown, lower significance: " + ", ".join(f"{n} {LAYER_NAMES[x].lower()}" for x, n in per.items() if n) + ".")
    return lines


def tail_lines(routine_items: list[Candidate], carried: list[Candidate], cited: list[Candidate], backlog: int) -> list[str]:
    """What the ranked list leaves out and why, counted once."""
    out = []
    if routine_items:
        parts = []
        for kind in (ROUTINE_ENFORCEMENT, ROUTINE_VENDOR):
            items = [c for c in routine_items if c.routine == kind]
            if items:
                by = {}
                for c in items:
                    by[c.source or "unnamed source"] = by.get(c.source or "unnamed source", 0) + 1
                parts.append(f"{len(items)} {kind}{'s' if len(items) > 1 else ''} ("
                             + ", ".join(f"{n} {k}" for k, n in sorted(by.items())) + ")")
        out.append("- Routine, not ranked: " + "; ".join(parts) + ".")
    again = []
    if carried:
        again.append(f"{len(carried)} shown in the previous edition")
    if cited:
        again.append(f"{len(cited)} already cited as evidence in the standing record ("
                     + ", ".join(sorted({str(c.judgement.get('id')) for c in cited})) + ")")
    if backlog:
        again.append(f"{backlog} item(s) first collected since the previous edition but published before it (not new)")
    if again:
        out.append("- Not listed again: " + "; ".join(again) + ".")
    return out


def coverage_gaps(events: list[dict], domains: dict) -> dict[str, list[str]]:
    """{layer: [domain, ...]} for mapped domains with no collected report from any mapped source in ``events`` (the edition's window).
    Structural, not a judgement about the world: it says where collection was silent, so silence is not read as stability."""
    sources = domains.get("sources") or {}
    mapped: dict[str, set[str]] = {}
    for layer, domain, _kind in sources.values():
        if layer in LAYERS:
            mapped.setdefault(layer, set()).add(domain)
    seen = {(sources[n][0], sources[n][1]) for e in events if (n := str(e.get("source") or "")) in sources}
    return {layer: sorted(d for d in mapped.get(layer, ()) if (layer, d) not in seen) for layer in LAYERS if mapped.get(layer)}


def coverage_line(gaps: dict[str, list[str]], domains: dict | None = None) -> list[str]:
    """``domains`` (the edition map) lets a layer with every domain silent be named once ("all world domains")."""
    total: dict[str, set[str]] = {}
    for layer, domain, _kind in ((domains or {}).get("sources") or {}).values():
        total.setdefault(layer, set()).add(domain)
    parts = [f"all {LAYER_NAMES[layer].lower()} domains" if len(ds) == len(total.get(layer, ())) else f"{LAYER_NAMES[layer].lower()}: {', '.join(ds)}"
             for layer, ds in gaps.items() if ds]
    if not parts:
        return []
    return ["- Coverage: no reporting was collected in this edition's window for " + "; ".join(parts)
            + ". Silence there may be no publication or a collection gap; it is not evidence of stability."]


def rights_line(counts: dict[str, int]) -> list[str]:
    """Said only when rights withheld something that was collected for a mapped source: the reader must not read the omission as quiet."""
    if not counts.get("withheld"):
        return []
    return [("- Coverage: some collected items were not used because publisher rights could not be confirmed or do not allow it. "
             "Their absence is not evidence of quiet.")]


def connection_lines(cited: list[Candidate], shown: list[Candidate] | None = None) -> list[str]:
    """Cumulative reasoning from the standing records that cite today's developments as evidence: implications, competing explanations,
    uncertainty. Nothing here is generated today. Shared subject terms are listed last as candidate links, not relationships."""
    out, seen = [], set()
    for c in cited:
        j = c.judgement
        if not j or j.get("id") in seen:
            continue
        seen.add(j.get("id"))
        label = _record_label(j)
        out.append(f"- {c.label} [{c.ref[:8]}] is cited as evidence in {label}: {_first_sentence(j.get('assessment'))}")
        if j.get("implications"):
            out.append(f"    Implication (second order) {label}: {_first_sentence(j.get('implications'))}")
        if j.get("competing_explanation"):
            out.append(f"    Competing explanation {label}: {_first_sentence(j.get('competing_explanation'))}")
        if j.get("uncertainty"):
            out.append(f"    Uncertainty {label}: {_first_sentence(j.get('uncertainty'))}")
    shown = shown or []
    pairs = [(c, r) for c in shown for r in c.links if c.ref < r]
    for c, r in pairs[:3]:
        other = next((x for x in shown if x.ref == r), None)
        if other:
            out.append(f"- Candidate link, not assessed: {c.label} [{c.ref[:8]}] and {other.label} [{other.ref[:8]}] share subject terms.")
    return out or ["- No development today is cited as evidence in a standing judgement or investigation."]


def horizon_lines(shown: list[Candidate], records: list[dict], today: date, cited: list[Candidate] | None = None) -> list[str]:
    """Indicators already written into the standing record, by horizon, then today's items that state a future development."""
    buckets: dict[str, list[str]] = {"Next 24 hours": [], "Next 7 days": [], "1 to 3 months": [], "Strategic (beyond 3 months or no date)": []}
    for j in records:
        for ind in j.get("indicators") or []:
            if not isinstance(ind, dict) or not ind.get("indicator"):
                continue
            try:
                due = date.fromisoformat(str(ind.get("check_by"))[:10])
            except ValueError:
                due = None
            if due is not None and due < today:
                continue
            days = (due - today).days if due else None
            where = ("Next 24 hours" if days is not None and days <= 1 else "Next 7 days" if days is not None and days <= 7
                     else "1 to 3 months" if days is not None and days <= 92 else "Strategic (beyond 3 months or no date)")
            threshold = f"; threshold: {_short(str(ind.get('threshold')), 120)}" if ind.get("threshold") else ""
            buckets[where].append(f"- {_short(str(ind['indicator']), 160)}{threshold}" + (f"; check by {due}" if due else "")
                                  + f" {_record_label(j)}")
    lines = []
    for name, rows in buckets.items():
        if rows:
            lines += [f"{name}:", *rows[:4]] + ([f"- {len(rows) - 4} further indicator(s) in the register."] if len(rows) > 4 else [])
    ahead = [c for c in shown if any(b.startswith(ANTICIPATES) for b in c.basis)]
    if ahead:
        lines += ["Stated in today's reporting, date not assessed [rule-based]:",
                  *[f"- {c.label}: {_short(c.title, 120)} [{c.ref[:8]}]" for c in ahead[:4]]]
    question = next((j for j in records if j.get("key_assumption") and any(c.judgement is j for c in cited or [])), None)
    if question:
        lines.append(f"Question for today {_record_label(question)}: does today's reporting still support the key assumption that "
                     f"{_first_sentence(question.get('key_assumption'), 200).rstrip('.').lower() if question.get('key_assumption') else ''}?")
    return lines or ["- No forward indicator is recorded in the standing record and no item today states a future development."]


def build(events: list[dict], used: set[str], *, regulation: list[Candidate], incidents: list[Candidate], pirs: list | None,
          records: list[dict], today: date, domains: dict | None = None, previous_refs: frozenset = frozenset(),
          backlog: int = 0, history: list | None = None, rights=None) -> list[tuple[str, list[str]]]:
    """The three sections of the significance-led edition. ``used``: event ids already taken by the incident or regulation path.
    ``previous_refs``: short references the previous edition carried; ``backlog``: older items left out as not new.
    Developments the standing record cites as evidence are carried by that record, not listed again; routine items are counted;
    the rest are ranked as candidates, not assessments.
    ``history``: items earlier editions printed (``related_history.published``). A development that adds new evidence, escalates or
    contradicts one of them is ranked with one line of history; a further report that adds nothing is carried, not listed again."""
    domains = domains if domains is not None else load_domains()
    collected = events                                   # collection facts (coverage) are not publication; rights apply to use
    rights = current_rights() if rights is None else rights
    events, rights_counts = apply_rights(events, rights, domains.get("sources") or {})
    def usable(c) -> bool:                               # regulation and incident candidates too; no known source is not usable
        names = c.sources or tuple(n.strip() for n in str(c.source or "").split(",") if n.strip())
        return bool(names) and all(source_use_now(n, "", rights) for n in names)
    before = len(regulation) + len(incidents)
    regulation, incidents = [c for c in regulation if usable(c)], [c for c in incidents if usable(c)]
    rights_counts["withheld"] += before - len(regulation) - len(incidents)
    cands = [*regulation, *incidents, *breadth_candidates(events, used, domains)]
    for c in cands:
        assess(c, pirs, domains.get("dependencies"))
        if history:
            from intelligence import related_history as rh
            if lk := rh.link_story(c.ref, c.story or ((c.title, c.summary),), c.source, history, today):
                if lk.develops:
                    c.basis.append(f"{rh.CRITERION} ({lk.relation})")
                    c.history = rh.history_line(lk, today)
                else:
                    c.continuing = True
        c.routine = routine(c)
        c.tier = 1 if c.consequence else 2
    connect(cands, records)
    cited = [c for c in cands if c.judgement]
    carried = [c for c in cands if not c.judgement and (c.ref[:8] in previous_refs or c.continuing)]
    routine_items = [c for c in cands if c.routine and c not in cited and c not in carried]
    shown, held = order([c for c in cands if c not in cited and c not in carried and c not in routine_items])
    return [(SIGNIFICANCE_HEADING, [*section_lines(shown, held, pirs or [], domains), *tail_lines(routine_items, carried, cited, backlog),
                                    *coverage_line(coverage_gaps(collected, domains), domains),
                                    *rights_line(rights_counts)]),
            (CONNECTIONS_HEADING, connection_lines(cited, shown)),
            (HORIZONS_HEADING, horizon_lines(shown, records, today, cited))]


def today_of(now: datetime) -> date:
    from zoneinfo import ZoneInfo
    return (now if now.tzinfo else now.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo("Australia/Melbourne")).date()


__all__ = ["CONNECTIONS_HEADING", "EPISTEMIC_KEY", "FLAG", "HORIZONS_HEADING", "SIGNIFICANCE_HEADING", "Candidate", "apply_rights", "assess", "breadth_candidates",
           "build", "connect", "coverage_gaps", "current_rights", "enabled", "load_domains", "load_records", "order", "source_use_now",
           "standing_records", "today_of"]
