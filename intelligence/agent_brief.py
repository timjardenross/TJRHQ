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


def render_layers(run: dict, register, today: date, known_refs: dict | None = None) -> dict[str, str]:
    """{"executive", "daily", "dossier"}: the one-to-two-minute read, the five-to-eight-minute read and the full record. All three reuse
    the register's reviewed judgements and the run's own notes; the third is ``render`` unchanged. Today's judgements are kept apart from
    standing ones, and a gap is stated where coverage is partial."""
    run_date = today.isoformat()
    current, fresh = _ranked(register, today, run_date)
    gaps = [str(g) for g in (run.get("researched") or {}).get("gaps") or []]
    watch = _watch(current, run)
    leads = [x for x in run.get("leads") or [] if isinstance(x, dict) and x.get("what")]
    today_n, standing_n = len(fresh), len(current) - len(fresh)
    note = (f"_{today_n} assessed today, {standing_n} standing. Drafted by an AI analyst from public sources and checked by a second AI pass; "
            f"not human verified; shadow edition, not published._")

    ex = [f"# Executive intelligence: {run_date}", "", note, ""]
    if hypothesis := run.get("hypothesis"):
        ex += ["## Strategic hypothesis (analytical, to be tested; not a verified judgement)", "", hypothesis["statement"], "",
               f"Alternative explanation: {hypothesis['alternative']}",
               *([f"Would strengthen it: {'; '.join(hypothesis['strengthen'])}."] if hypothesis.get("strengthen") else []),
               *([f"Would weaken it: {'; '.join(hypothesis['weaken'])}."] if hypothesis.get("weaken") else []),
               *([f"Would strengthen or weaken it: {'; '.join(hypothesis['indicators'])}."] if hypothesis.get("indicators") and not (hypothesis.get("strengthen") or hypothesis.get("weaken")) else []), ""]
    ex += ["## The position", ""]
    for j in current[:4]:
        ex.append(f"- **{_tag(j, fresh)}.** {judgement_brief.lead_text(j.get('assessment'))} (confidence {j.get('confidence')})")
        if j.get("australian_relevance"):
            ex.append(f"  - For Australia: {_first(j['australian_relevance'])}")
    ex += ["", "## Next to watch", ""]
    ex += [f"- by {when}: {what}" for when, what, _t in watch[:3]] or ["- No indicator is set."]
    ex += ["", "## Coverage", "",
           (f"- Partial. Not served by what could be read today: {'; '.join(gaps)}. A quiet sector here is not evidence of stability."
            if gaps else "- No requirement was reported unserved. A quiet section is still not evidence of stability."), ""]

    day = [f"# Daily intelligence brief: {run_date}", "", note, "", "## 1. What is new today", ""]
    new = [j for j in current if j["id"] in fresh]
    for j in new:
        day += [f"### {_tag(j, fresh)}: {judgement_brief.lead_text(j.get('assessment'))}", "", _sentences(j.get("assessment"), 3), "",
                f"- Confidence: {j.get('confidence')}. {_first(j.get('uncertainty'))}",
                f"- For Australia: {_first(j.get('australian_relevance'))}" if j.get("australian_relevance") else "",
                f"- Looking ahead (forecast, not fact): {_sentences(j.get('implications'), 2)}", ""]
    if not new:
        day += ["No new judgement passed the checks in this cycle; the standing assessments below are the position.", ""]
    day += ["## 2. Standing assessments", ""]
    for j in current:
        if j["id"] not in fresh:
            day += [f"- **{_tag(j, fresh)}.** {_sentences(j.get('assessment'), 2)} Confidence {j.get('confidence')}; review by {j.get('review_by')}."]
    day += ["", "## 3. Australian implications", ""]
    day += [f"- {_first(j.get('australian_relevance'))} ({_first(j.get('implications'))})" for j in current if j.get("australian_relevance")] or ["- None stated."]
    day += ["", "## 4. Emerging developments (analyst notes, not reviewed judgements)", ""]
    for lead in leads:
        day.append(f"- {_plain(lead['what'])}" + (f" {_plain(lead['why_it_matters'])}" if lead.get("why_it_matters") else ""))
    if not leads:
        day.append("- None recorded.")
    day += ["", "## 5. Forward watch", ""]
    horizon = [("Within the week", 7), ("By the next review date (about two weeks)", 21), ("Later", 10_000)]
    for label, days in horizon:
        batch = [(w, a, t) for w, a, t in watch if (date.fromisoformat(w) - today).days <= days and not any(
            (date.fromisoformat(w) - today).days <= d for _l, d in horizon[:horizon.index((label, days))])]
        if batch:
            day += [f"**{label}**", *(f"- {when}: {what}. Trigger: {trigger}." for when, what, trigger in batch), ""]
    if not watch:
        day.append("- No indicator is set.")
    day += ["", "## 6. Coverage and limits", ""]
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
