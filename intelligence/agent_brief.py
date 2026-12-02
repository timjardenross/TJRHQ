"""The autonomous agent's brief, rendered from one run record: a reader's document, not an engineering log.

Reads a run record (``route.agent_dir()/runs/*.json``) and writes Markdown. It adds no analysis: the executive, the judgements and the
investigations are the texts the register and the investigation store already carry, the leads are the analyst's own unreviewed notes
and are labelled so, and the gaps and limits are stated whether or not anything new was found. A cycle with no new judgement still
produces a brief: the standing assessments, open questions and collection gaps remain visible.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urldefrag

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
