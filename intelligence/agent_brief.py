"""The autonomous agent's brief, rendered from one run record: a reader's document, not an engineering log.

Reads a run record (``route.agent_dir()/runs/*.json``) and writes Markdown. It adds no analysis: the executive, the judgements and the
investigations are the texts the register and the investigation store already carry, the leads are the analyst's own unreviewed notes
and are labelled so, and the gaps and limits are stated whether or not anything new was found. A cycle with no new judgement still
produces a brief: the standing assessments, open questions and collection gaps remain visible.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urldefrag

from intelligence import judgement_brief
from intelligence import judgements as jd
from intelligence.judgement_brief import lead_text

_LIMIT = ("Shadow edition: drafted by an AI analyst from public sources and checked by a second AI pass; not human verified and not "
          "published. A quiet or empty section is not evidence of stability or of no change.")


def _links(refs: list, known: dict) -> str:
    urls = [urldefrag(known[r]["url"])[0] for r in refs if isinstance(known.get(r), dict) and known[r].get("url")]
    return "; ".join(dict.fromkeys(urls))


def render(run: dict, known_refs: dict | None = None) -> str:
    known = known_refs or {}
    when = str(run.get("at") or "")[:10]
    out = [f"# Presidential Daily Brief: autonomous agent, shadow edition ({when})", "", f"_{_LIMIT}_", ""]
    section = [str(x) for x in run.get("section") or []]
    executive = next((x for x in section if x.startswith("- Executive")), None)
    out += ["## 1. Executive", "", executive[2:] if executive else "No executive could be drawn: no reviewed judgement is current.", ""]

    leads = [x for x in run.get("leads") or [] if isinstance(x, dict) and x.get("what")]
    out += ["## 2. Developments noted this cycle, not yet assessed", "",
            "The analyst's own notes from the evidence it read. They are leads, not reviewed judgements.", ""]
    for lead in leads:
        out.append(f"- {lead['what']}")
        if lead.get("why_it_matters"):
            out.append(f"  - Why it matters: {lead['why_it_matters']}")
        if links := _links(lead.get("refs") or [], known):
            out.append(f"  - Sources: {links}")
    if not leads:
        out.append("- None recorded.")
    out.append("")

    out += ["## 3. Assessments", ""]
    body = [x for x in section if not x.startswith(("- Executive", "Drafted by an AI analyst"))]
    out += [*(f"{x}" for x in body), ""]

    out += ["## 4. Open questions under investigation", ""]
    out += [str(x) for x in run.get("investigation_section") or ["None recorded."]]
    out.append("")

    researched = run.get("researched") or {}
    out += ["## 5. Gaps and limits", ""]
    for gap in researched.get("gaps") or []:
        out.append(f"- Not served by what could be read: {gap}")
    out.append(f"- Reach: {len(researched.get('found') or [])} addresses found, {len(researched.get('read') or [])} pages read, "
               f"{run.get('evidence_sent', 0)} evidence items sent for analysis.")
    for note in run.get("not_carried") or []:
        out.append(f"- Not carried: {note}")
    cost = run.get("cost") or {}
    footer = (f"_Run {run.get('status')}; {cost.get('calls', 0)} model calls, about US${cost.get('usd', 0)}, "
              f"{cost.get('search_queries', 0)} searches, {run.get('seconds', 0)} s._")
    out += ["", footer, ""]
    return "\n".join(out)


# ---- the three reading layers: the same verified text, selected and ordered by rule; no model call, nothing rewritten ----

def _first(text: object) -> str:
    return next((x for x in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())) if x), "")


def _sentences(text: object, most: int) -> str:
    return " ".join([x for x in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())) if x][:most])


def _ranked(register, today: date, run_date: str) -> tuple[list[dict], set[str]]:
    """(current reviewed judgements, most material first; the ids assessed today). Order: assessed today, then confidence, then the
    national and systemic area before sector before emerging, then id. It is a rule, so the same evidence always reads in the same order."""
    records = register.records()
    _failed, passed = judgement_brief._failed_reviews(records)
    open_, _ = register.state()
    current = [j for j in open_.values() if str(j.get("review_by") or "") >= today.isoformat() and j["id"] in passed]
    fresh = {j["id"] for j in current if j.get("run_date") == run_date}
    order = {"national_systemic": 0, "sector": 1, "emerging_cascading": 2}
    current.sort(key=lambda j: (j["id"] not in fresh, {"high": 0, "moderate": 1}.get(j.get("confidence"), 2), order.get(j.get("area"), 3), j["id"]))
    return current, fresh


def _tag(j: dict, fresh: set[str]) -> str:
    if j["id"] not in fresh:
        return f"STANDING since {j.get('first_issued') or j.get('run_date')}"
    return "NEW today" if j.get("change") == "new" else f"{str(j.get('change')).upper()} today"


_LEAD_ID = re.compile(r"\b(?:J-<[A-Z_]+>-[A-Z0-9]+|J-\d{6,8}-[A-Z0-9]+|J-\d{2}-[A-Z0-9]+|INV-[A-Z0-9-]+)")


def _plain(text: object) -> str:
    """A lead's text without register identifiers (one of them was mangled by the privacy filter); the dossier keeps them."""
    text = re.sub(r"(?:standing judgements?|judgements?)\s+(?:J-[\w<>-]+)", "a standing assessment", str(text or ""), flags=re.IGNORECASE)
    text = re.sub(r"investigations?\s+INV-[A-Z0-9-]+", "a tracked investigation", text, flags=re.IGNORECASE)
    return _LEAD_ID.sub("a standing assessment", text)


_INV_WATCH = re.compile(r"^- Watch: (.*?); trigger: (.*?); check by (\d{4}-\d\d-\d\d)", re.MULTILINE)


def _watch(current: list[dict], run: dict | None = None) -> list[tuple[str, str, str]]:
    """Every watch indicator of the current judgements and of the open investigations as (check by, indicator, trigger), earliest first,
    repeats merged."""
    seen, rows = set(), []
    for what, trigger, when in _INV_WATCH.findall("\n".join(str(x) for x in (run or {}).get("investigation_section") or [])):
        if (what.strip().lower(), when) not in seen:
            seen.add((what.strip().lower(), when))
            rows.append((when, what, trigger))
    for j in current:
        for i in j.get("indicators") or []:
            key = (str(i.get("indicator")).strip().lower(), str(i.get("check_by")))
            if key not in seen:
                seen.add(key)
                rows.append((str(i.get("check_by")), str(i.get("indicator")), str(i.get("threshold"))))
    return sorted(rows)


_ADVICE = re.compile(r"^(?:recommended action:\s*)|\b(?:should|must|ought to|need to|needs to)\b|^(?:prioriti[sz]e|test|confirm|map|review|restrict|request|scan|ensure|check|consider|maintain|treat|verify|begin|start)\b",
                     re.IGNORECASE)


def _split_implications(text: object) -> tuple[str, str]:
    """(forecast sentences, recommended-action sentences): advice to the reader is not a forecast, and the two are shown apart."""
    forecast, advice = [], []
    for sentence in [x for x in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())) if x]:
        (advice if _ADVICE.search(sentence) else forecast).append(re.sub(r"^recommended action:\s*", "", sentence, flags=re.IGNORECASE))
    return " ".join(forecast), " ".join(advice)


def _items(current: list[dict], fresh: set[str], today: date, live: dict[str, dict] | None) -> list[dict]:
    """The reviewed judgements as the shared editorial rules see them: status, freshness wording, technical-advisory and consequence ranking, origin."""
    from intelligence import brief_editorial as ed

    out = []
    for j in current:
        evidence = [str(e.get("publication_date"))[:10] for e in j.get("evidence") or [] if re.match(r"\d{4}-\d{2}-\d{2}", str(e.get("publication_date") or ""))]
        status = ("new" if j.get("change") == "new" else "changed") if j["id"] in fresh else "standing"
        label = ed.area_name(jd.AREAS.get(j.get("area"), str(j.get("area") or "")))[0]
        relevance = str(j.get("australian_relevance") or "")
        external = [d for i in j.get("indicators") or [] if (d := ed.parse_when(f"{i.get('indicator')} {i.get('threshold')}", today)) and 0 <= (d - today).days <= 14]
        soonest = min(((d - today).days for d in external), default=None)
        forecast, advice = _split_implications(j.get("implications"))
        out.append({"j": j, "status": status, "area": label, "relevance": relevance, "kind": ed.relevance_kind(relevance), "forecast": forecast, "advice": advice,
                    "technical": ed.is_technical(str(j.get("assessment") or ""), relevance), "fresh": ed.freshness(evidence, today, status),
                    "score": ed.materiality(label, str(j.get("confidence") or ""), str(j.get("assessment") or ""), relevance, soonest),
                    "origin": ("live record" if live is None or (j["id"] in live and live[j["id"]].get("assessment") == j.get("assessment"))
                               else "shadow update of a live assessment" if j["id"] in live else "shadow only")})
    out.sort(key=lambda x: (-x["score"], x["j"]["id"]))
    return out


def _investigation_changes(run: dict) -> tuple[list[str], int]:
    """(one line per accepted investigation this cycle changed, how many proposed updates failed verification)."""
    text = "\n".join(str(x) for x in run.get("investigation_section") or [])
    lines = []
    for inv in run.get("accepted_updated") or []:
        block = re.search(rf"{re.escape(str(inv))} \(.*?\)\n(.*?)(?=\nINV-|\Z)", text, re.DOTALL)
        lead = _first(next((x.split(":", 1)[1] for x in (block.group(1).split("\n") if block else []) if x.startswith("- Assessment (judgement):")), ""))
        name = " ".join(w if len(w) <= 3 else w.capitalize() for w in str(inv).removeprefix("INV-").split("-"))
        lines.append(f"{name}: updated and verified this cycle" + (f". {lead}" if lead else "."))
    failed = sum(1 for n in run.get("not_carried") or [] if str(n).startswith("INV-") and "did not pass verification" in str(n))
    return lines, failed


def _themes(run: dict, items: list[dict], today: date, most: int = 4) -> list[str]:
    """What would strengthen or weaken the assessments, by theme: no internal check dates; a dated event is shown only when its own text gives the date and
    it falls within two weeks."""
    from intelligence import brief_editorial as ed

    themes: dict[str, list[tuple[str, str]]] = {}
    dated = []
    for item in items:
        if item["technical"]:
            continue
        for i in item["j"].get("indicators") or []:
            text = f"{i.get('indicator')} {i.get('threshold')}"
            when = ed.parse_when(text, today) if ed._DATE_TEXT.search(text) else None
            if when is not None:
                if 0 <= (when - today).days <= 14:
                    dated.append((when, str(i.get("indicator")), item["area"]))
            else:
                themes.setdefault(item["area"], []).append((str(i.get("indicator")), str(i.get("threshold"))))
    for what, trigger, _when in _INV_WATCH.findall("\n".join(str(x) for x in run.get("investigation_section") or [])):
        themes.setdefault("Standing investigations", []).append((what, trigger))
    out = [f"- {w.day} {w.strftime('%B')}: {what} ({theme})" for w, what, theme in sorted(set(dated))[:3]]
    for theme, rows in sorted(themes.items(), key=lambda kv: -len(kv[1]))[:most]:
        unique = list(dict.fromkeys(rows))
        out.append(f"- {theme}: " + "; ".join(f"{w} (would change the view if: {t})" for w, t in unique[:2]) + (f"; {len(unique) - 2} more in the dossier" if len(unique) > 2 else ""))
    return out or ["- No indicator is set."]


def render_layers(run: dict, register, today: date, known_refs: dict | None = None, live_register=None) -> dict[str, str]:
    """{"executive", "daily", "dossier"} from the same reviewed record, ordered by consequence for Australia rather than by novelty (the rules the morning
    and evening products use), with no model call and nothing rewritten. ``live_register``: the live record, so a judgement that exists only in a shadow
    run is labelled as such. Review schedules and evidence metadata stay in the dossier."""

    run_date = today.isoformat()
    current, fresh = _ranked(register, today, run_date)
    live = live_register.state()[0] if live_register is not None else None
    items = _items(current, fresh, today, live)
    headline = [x for x in items if not x["technical"]]
    technical = [x for x in items if x["technical"]]
    gaps = [str(g) for g in (run.get("researched") or {}).get("gaps") or []]
    leads = [x for x in run.get("leads") or [] if isinstance(x, dict) and x.get("what")]
    changes, failed_updates = _investigation_changes(run)
    shadow_only = sum(1 for x in items if x["origin"] != "live record")
    refused = len(run.get("not_carried") or [])
    hypothesis = run.get("hypothesis")
    note = (f"_{len(items)} assessments in force: {sum(1 for x in items if x['status'] != 'standing')} assessed today, {sum(1 for x in items if x['status'] == 'standing')} standing"
            + (f"; {shadow_only} differ from the live record (shadow-only or shadow updates; the live record is unchanged)" if shadow_only else "") + (f"; {refused} draft(s) refused or not carried (listed in the dossier)" if refused else "")
            + ". Drafted by an AI analyst from public sources and checked by a second AI pass; not human verified; shadow edition, not published._")

    def standing_line(x: dict) -> str:
        return f"{lead_text(x['j'].get('assessment'))} ({x['fresh']}; {x['area'].lower()}; {x['j'].get('confidence')} confidence; {x['origin']})"

    ex = [f"# Executive intelligence: {run_date}", "", note, "", "## Overall position", ""]
    if headline:
        top = headline[0]
        ex.append(f"- {lead_text(top['j'].get('assessment'))}" + (f" Implication: {_first(top['forecast'])}" if top["forecast"] else ""))
    else:
        ex.append("- No assessment is currently in force.")
    ex.append(f"- {len(headline)} assessment(s) bear on Australian resilience" + (f"; {len(technical)} technical advisory item(s) without shown Australian exposure are in the daily layer" if technical else "") + ".")
    ex.append("- " + (f"Standing investigations changed: {'; '.join(c.split(':')[0] for c in changes)}." if changes else "No standing investigation changed this cycle.")
              + (f" {failed_updates} proposed update(s) did not pass verification." if failed_updates else ""))
    if hypothesis:
        ex += ["", "## Strategic hypothesis (analytical, to be tested; not a verified judgement)", "", hypothesis["statement"], "",
               f"Alternative explanation: {hypothesis['alternative']}",
               *([f"Would strengthen it: {'; '.join(hypothesis['strengthen'])}."] if hypothesis.get("strengthen") else []),
               *([f"Would weaken it: {'; '.join(hypothesis['weaken'])}."] if hypothesis.get("weaken") else [])]
    ex += ["", "## Most consequential assessments", ""]
    for x in headline[:3]:
        ex.append(f"- **{standing_line(x)}**")
        if x["forecast"]:
            ex.append(f"  - Why it matters (forecast): {_first(x['forecast'])}")
    ex += ["", "## What would change the picture", "", *_themes(run, items, today, most=3)[:5], "", "## Coverage", "",
           (f"- Partial. Not served by what could be read today: {'; '.join(gaps)}. A quiet sector here is not evidence of stability."
            if gaps else "- No requirement was reported unserved. A quiet section is still not evidence of stability."), ""]

    day = [f"# Daily intelligence brief: {run_date}", "", note, "", "## 1. Overall position and what changed", ""]
    day.append(ex[6] if headline else "- No assessment is currently in force.")
    changed = [x for x in headline if x["status"] != "standing"]
    day += [f"- {len(changed)} assessment(s) were issued or changed today" + (": " + "; ".join(f"{x['area'].lower()} ({x['fresh'].lower()})" for x in changed) if changed else ".")]
    day += ["", "## 2. Assessments, most consequential first", ""]
    for x in headline:
        j = x["j"]
        day += [f"### {lead_text(j.get('assessment'))}", "", f"_{x['fresh']}; {x['area'].lower()}; {j.get('confidence')} confidence; {x['origin']}._", ""]
        rest = " ".join(re.split(r"(?<=[.!?])\s+", " ".join(str(j.get('assessment') or '').split()))[len(re.split(r'(?<=[.!?])\s+', lead_text(j.get('assessment'))) if lead_text(j.get('assessment')) else 1):])
        if rest:
            day += [rest, ""]
        if x["forecast"]:
            day.append(f"- Looking ahead (forecast, not fact): {_sentences(x['forecast'], 2)}")
        if x["advice"]:
            day.append(f"- Recommended action: {_sentences(x['advice'], 2)}")
        if x["relevance"]:
            day.append(("- Australian exposure: " if x["kind"] == "exposure" else "- Regulatory coverage (operational exposure not shown): ") + _first(x["relevance"]))
        if j.get("uncertainty"):
            day.append(f"- Main uncertainty: {_first(j['uncertainty'])}")
        day.append("")
    day += ["## 3. Standing investigations", ""]
    day += [f"- {c}" for c in changes] or ["- No accepted investigation changed in this cycle."]
    if failed_updates:
        day.append(f"- {failed_updates} proposed investigation update(s) did not pass verification and were not applied.")
    day += ["", "## 4. Technical advisories (no Australian exposure shown)", ""]
    day += [f"- {_sentences(x['j'].get('assessment'), 2)} ({x['fresh'].lower()}; {x['origin']})" + (f" Recommended action: {_sentences(x['advice'], 2)}" if x["advice"] else "")
            for x in technical] or ["- None in force."]
    day += ["", "## 5. Emerging developments (analyst notes, not reviewed judgements)", ""]
    for lead in leads:
        day.append(f"- {_plain(lead['what'])}" + (f" {_plain(lead['why_it_matters'])}" if lead.get("why_it_matters") else ""))
    if not leads:
        day.append("- None recorded.")
    day += ["", "## 6. What would change the picture", "", *_themes(run, items, today), "", "## 7. Record status and coverage", ""]
    day += [f"- Live record: {sum(1 for x in items if x['origin'] == 'live record')} assessment(s) match it. Differing in this shadow run: {shadow_only}. Drafts refused or not carried this cycle: {refused} (reasons in the dossier)."]
    day += [f"- Not served today: {g}" for g in gaps] or ["- No requirement was reported unserved."]
    day += ["- Collection is partial: some publishers are paused or barred to automated reading, so absence of reporting is not absence of events.", ""]
    return {"executive": "\n".join(ex), "daily": "\n".join(x for x in day if x is not None), "dossier": render(run, known_refs)}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("usage: python -m intelligence.agent_brief RUN.json [REFS.json]", file=sys.stderr)
        return 2
    known: dict = {}
    if len(args) > 1:
        for part in json.loads(Path(args[1]).read_text(encoding="utf-8")).values():
            known.update(part)
    print(render(json.loads(Path(args[0]).read_text(encoding="utf-8")), known))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
