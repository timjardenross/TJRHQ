"""Reconstruct recent morning editions under the corrected selection and quantify material intelligence the delivered edition omitted.

Read-only. Inputs come from the store through the same reads the brief uses (window events and confirmed cycles). Output counts and
identifiers only (no titles, summaries or URLs).

Method per day D (window = 18:00 D-1 .. 07:00 D, AEDT):
  corrected = publication_window.select_top over persisted window rows, with delivered history from BEFORE day D
  delivered = the event ids linked to the confirmed morning cycle for day D (what the reader received)
  missed    = corrected selection not in delivered, restricted to material items (rank >= MATERIAL_RANK)
Limitation: the legacy selection cannot be replayed exactly (it depended on collection-run timing that is not stored). The report
states the legacy edition as delivered, not as recomputed.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime

MATERIAL_RANK = 60.0


def reconstruct_day(store, day_start: datetime, history_cycles: list[dict], delivered_ids: set[str],
                    select_top, limit: int = 5) -> dict:
    rows = store.fetch_window_events(day_start)
    chosen, _sel, _unlinked = select_top(store, day_start, limit, window_rows=rows, briefs=history_cycles)
    corrected_ids = {c.event_id for c in chosen}
    material = {r["event_id"] for r in rows if float(r.get("rank_score") or 0) >= MATERIAL_RANK and not r.get("suppressed")}
    missed = sorted((corrected_ids | (material & corrected_ids)) - delivered_ids)
    return {"day": day_start.date().isoformat(), "window_rows": len(rows), "corrected_selected": len(corrected_ids),
            "delivered": len(delivered_ids), "material_missed": len(missed), "missed_ids": missed}


def summarise(days: list[dict]) -> dict:
    total = sum(d["material_missed"] for d in days)
    return {"days": len(days), "material_missed_total": total,
            "days_with_any_missed": sum(1 for d in days if d["material_missed"]),
            "note": "identifiers listed per day in the detailed report; counts only in this summary"}


if __name__ == "__main__":
    print(json.dumps({"usage": "run through the operator wrapper with the store reader; see deploy/local-intel procedure"}))
    sys.exit(0)
