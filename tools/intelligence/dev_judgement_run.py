"""Development judgement runs on replay candidates (Captain decision 1, 8 Dec 2026). Uses the EXISTING judgement capability unchanged
(intelligence.judgements.run and the router task ``intelligence-judgement``); nothing here drafts, checks or decides anything itself.

Isolation and evidence cutoff:
* evidence: the replay snapshot as it stood at ``--at`` on each date (no later collection is read);
* register: a development copy under ``--out`` holding only records written by that time; the production register is never written;
* standing judgements are NOT sent (``standing_ids`` is always empty): the router loads them from the live register, whose later versions
  would carry hindsight. Their as-of text reaches the edition through the register copy instead;
* bounded: at most ``--sample`` candidates (the capability's own ranking) per date;
* ``--dry-run``: candidates and eligibility only; nothing is sent anywhere.
Counts and identifiers only are printed: no publisher text.

    python tools/intelligence/dev_judgement_run.py --data DIR --registers DIR --out DIR --dates 2026-12-04 --sample 8 [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

LOCAL = ZoneInfo("Australia/Melbourne")


def isolated_drafter(body: dict):
    from intelligence import judgements as jd
    return jd.draft_via_router({**body, "standing_ids": []})


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True)
    p.add_argument("--registers", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--dates", required=True)
    p.add_argument("--at", default="06:30", help="local time of the run on each date (before the 07:00 edition)")
    p.add_argument("--sample", type=int, default=8)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    import replay_briefs as rb

    from intelligence import brief_evidence as be
    from intelligence import investigation_classification as ic
    from intelligence import judgements as jd
    from intelligence import requirements as req

    restricted = ic.restricted_sources()
    snapshot = rb.Snapshot(args.data)
    pirs = req.load_pirs()
    hh, mm = (int(x) for x in args.at.split(":"))
    report = {}
    for day in args.dates.split(","):
        y, m, d = (int(x) for x in day.split("-"))
        at = datetime(y, m, d, hh, mm, tzinfo=LOCAL).astimezone(timezone.utc)
        work = os.path.join(args.out, day)
        if not os.path.isdir(os.path.join(work, "judgements")):
            rb._registers(args.registers, work, at)                   # as-of copy, then development records are appended to it
        register = jd.Register(os.path.join(work, "judgements"))
        events = jd.current_events(be.load_events(snapshot.getter(at), hours=72, now=at), at)
        evidence = be.build_evidence(events, window_hours=72, now=at) if events else be.EvidenceSet(be.ed.METHOD_VERSION, at, 72, 0, [])
        candidates, excluded = jd.build_candidates(evidence, pirs=pirs)
        # the allowlist (v2, 26 Nov) predates the 29-30 Nov restriction decisions: a source the register now marks restricted or
        # for escalation is excluded here as well (tightening only; the production allowlist is not changed)
        kept = [c for c in candidates if not any(s.get("source") in restricted for s in c["sources"])]
        excluded = {**excluded, "restricted in the source register since the allowlist": len(candidates) - len(kept)}
        sample = kept[: args.sample]
        entry = {"candidates": len(candidates), "sampled": len(sample), "excluded": excluded,
                 "sample_event_ids": [s["event_id"][:8] for c in sample for s in c["sources"]],
                 "sample_sources": sorted({s.get("source") for c in sample for s in c["sources"]})}
        if not args.dry_run and sample:
            original = jd.build_candidates
            jd.build_candidates = lambda *_a, _s=sample, _e=excluded, **_k: (_s, _e)
            try:
                result = jd.run(evidence, coverage=None, register=register, drafter=isolated_drafter, pirs=pirs, now=at, force=True)
            finally:
                jd.build_candidates = original
            run = result["run"] or {}
            entry.update(status=result["status"], outcome=run.get("outcome"), issued=run.get("issued"),
                         abstentions=len(run.get("abstentions") or []), limits=len(run.get("limits") or []))
        report[day] = entry
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
