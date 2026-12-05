"""Receive brief text for the local shadow ONLY from the hosted sanitised interface (intel_sync_brief.brief_public).

The sync role cannot read captains_daily_briefs.brief_text or health_snapshot; the view returns sanitised text that a SQL function
built from redact.py produced (04-brief-interface.sql, admin package). This module treats that output as untrusted anyway:

* every row must be a dict whose keys are exactly the interface columns (brief_transfer.CARRIED). An unknown key, including
  health_snapshot, refuses the whole batch rather than being dropped silently: the interface changed and a person must look.
* every row then goes through brief_transfer.sanitise_row (redact.brief_text twice, must be stable), as a second, independent pass.

File-free: the input is a list of row dicts. No database, no file, no network. sync.py calls receive() with the rows fetched from the
interface view; tests call it with synthetic rows.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brief_transfer as bt

INTERFACE_COLUMNS = frozenset(bt.CARRIED)


def receive(interface_rows: list[dict], held: dict) -> dict:
    """Plan the local shadow from interface rows. held: {id: digest} the shadow holds. Writes nothing.

    Returns brief_transfer.plan()'s result: upsert (row + digest), delete (ids), unchanged, reports (counts and column names only)."""
    if not isinstance(interface_rows, list):
        raise bt.Refused("interface output must be a list of rows")
    for row in interface_rows:
        if not isinstance(row, dict):
            raise bt.Refused("interface row is not an object")
        unknown = sorted(set(row) - INTERFACE_COLUMNS)
        if unknown:
            raise bt.Refused(f"interface returned columns it must not: {unknown}")
        missing = sorted(INTERFACE_COLUMNS - set(row))
        if missing:
            raise bt.Refused(f"interface row lacks columns: {missing}")
    result = bt.plan(interface_rows, held)            # sanitise_row runs on every row (second pass over the interface output)
    for item in result["upsert"]:
        row = item["row"]
        if row["brief_text"] is not None and not isinstance(row["brief_text"], str):
            raise bt.Refused("sanitised brief_text is not text")
    return result
