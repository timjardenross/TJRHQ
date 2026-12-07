"""Seven-day content signal recovery (local processing only). Dry run by default; --apply writes insert-only rows.

Runs the same scorer as the scheduler (content_intelligence_service.score_and_persist), so the terms-review gate applies. It makes
no model call. Writes only INSERT on content_signals (ON CONFLICT DO NOTHING), so reruns are idempotent. The report holds counts
and identifiers only; no titles, summaries or credentials.
Usage (operator, through the same wrapper that starts the scheduler, so credentials come from the existing path):
    python3 recover_content_signals.py --days 7            # dry run: report only
    python3 recover_content_signals.py --days 7 --apply    # after owner grant verification
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime


def run(days: int, apply: bool, service=None) -> dict:
    if service is None:
        from intelligence import content_intelligence_service as cis
        service = cis.ContentIntelligenceService()
    scored = service.score_and_persist(days=days, apply=apply)
    counts = dict(getattr(service, "last_counts", {}) or {})
    return {"at": datetime.now(UTC).isoformat(), "days": days, "apply": apply, "scored_or_would_write": scored,
            "counts": counts, "note": "dry run writes nothing" if not apply else "insert-only; rerun is idempotent"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    report = run(args.days, args.apply)
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
