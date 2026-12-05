"""Sanitised brief-text transfer: what a captains_daily_briefs row may contribute to the local shadow, and when it changes.

Design (not deployed, not wired into sync.py; sync.py currently withholds brief_text entirely with "[not synchronised]"):

* Only the columns in CARRIED are copied. Anything else, including health_snapshot (capacity and check-in data), is dropped and
  reported, so a column added later is withheld until someone decides it may travel (fail closed).
* brief_text goes through redact.brief_text(text, brief_type): sections under a heading that is not on the public allowlist, the
  capacity and personal sections, and lines naming the restricted publisher are withheld, each replaced by a visible label. A brief
  type that is not a public type is withheld whole. The result is run through redact.brief_text a second time and must not change;
  otherwise the row is refused.
* Identifiers, timestamps, evidence references and the revision digest are carried unchanged. The digest is taken from the SOURCE
  row, never from the sanitised one, so redaction does not look like a change and the same source always yields the same digest.
* plan() is pure: it compares source digests with the digests the shadow already holds and returns what to upsert and what to delete.
  It refuses a large deletion without a person looking, as sync.py does.

Nothing here reads a database. Callers pass rows in (dicts keyed by column name).

Interface for the local store (BLOCKED, see evidence/agent3-brief-sync.md): the sync role cannot read captains_daily_briefs.brief_text
(column grant withheld; role test PASS "cannot read captains_daily_briefs.brief_text"), so sync.py does not read brief text. Until the
Captain decides otherwise, the only path is a file: an approved hosted-side export, run by a person, writes a JSON list of rows to a
file outside the repository; ``dry_run`` plans from that file and prints counts only. Treat the export file as restricted: it holds
raw brief text. Nothing here connects to a database or writes to the local store.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redact  # the publisher and personal rules live in one place and are shared with sync.py

CARRIED = ("id", "brief_type", "brief_date", "generated_at", "signals_count", "evidence_window_hours", "brief_text", "collection_caveat")
TEXT_COLUMNS = ("brief_text", "collection_caveat")
MAX_DELETE_FRACTION = 0.2


class Refused(RuntimeError):
    """A row or plan that must not be transferred. Nothing for it is written."""


def revision_digest(source_row: dict) -> str:
    """Digest of the source row as the hosted side holds it (every column, including the ones never carried)."""
    canonical = json.dumps(source_row, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.md5(canonical.encode("utf-8"), usedforsecurity=False).hexdigest()


def _clean_text(column: str, value, brief_type: str):
    if value is None:
        return None, 0
    if not isinstance(value, str):
        raise Refused(f"column {column} is not text; refusing rather than guessing")
    if column == "brief_text":
        clean, stats = redact.brief_text(value, brief_type)
        again, _ = redact.brief_text(clean, brief_type)
        if again != clean:
            raise Refused("brief_text is not stable under a second redaction pass; refusing")
        return clean, stats["publisher"] + stats["personal"] + len(stats["withheld_headings"])
    clean, removed = redact.value(value)
    return clean, removed


def sanitise_row(source_row: dict) -> tuple[dict, dict]:
    """The row as the shadow may hold it, and a small report of what was removed. Raises Refused on a row it cannot judge."""
    row_id, brief_type = source_row.get("id"), source_row.get("brief_type")
    if row_id is None or not isinstance(brief_type, str):
        raise Refused("row has no id or brief_type")
    out, removed = {}, {}
    for column in CARRIED:
        if column not in source_row:
            continue
        if column in TEXT_COLUMNS:
            out[column], removed[column] = _clean_text(column, source_row[column], brief_type)
        else:
            out[column] = source_row[column]
    dropped = sorted(c for c in source_row if c not in CARRIED)
    report = {"id": row_id, "removals": removed, "dropped_columns": dropped, "digest": revision_digest(source_row)}
    return out, report


def plan(source_rows: list[dict], held: dict) -> dict:
    """held: {id: digest} as the shadow records it. Returns what to write and what to remove; writes nothing."""
    upserts, reports, seen = [], [], set()
    for source in source_rows:
        row, report = sanitise_row(source)
        if row["id"] in seen:
            raise Refused(f"duplicate id {row['id']} in source")
        seen.add(row["id"])
        reports.append(report)
        if held.get(row["id"]) != report["digest"]:
            upserts.append({"row": row, "digest": report["digest"]})
    gone = sorted(set(held) - seen)
    if len(gone) > max(1, int(len(held) * MAX_DELETE_FRACTION)):
        raise Refused(f"{len(gone)} of {len(held)} held briefs are missing from the source; a person must look first")
    return {"upsert": upserts, "delete": gone, "unchanged": len(source_rows) - len(upserts), "reports": reports}


def parse_export(text: str) -> list[dict]:
    """The rows of an export file: a JSON list of objects. Anything else is refused."""
    try:
        rows = json.loads(text)
    except ValueError as exc:
        raise Refused(f"export is not JSON: {exc}") from exc
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise Refused("export must be a JSON list of row objects")
    return rows


def dry_run(export_text: str, held: dict) -> dict:
    """Counts only: what plan() would write and remove for an export. Never returns brief text."""
    result = plan(parse_export(export_text), held)
    removals: dict[str, int] = {}
    for report in result["reports"]:
        for column, count in report["removals"].items():
            removals[column] = removals.get(column, 0) + count
    return {
        "source_rows": len(result["reports"]),
        "upsert": len(result["upsert"]),
        "unchanged": result["unchanged"],
        "delete": len(result["delete"]),
        "removals_by_column": removals,
        "dropped_columns": sorted({c for r in result["reports"] for c in r["dropped_columns"]}),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Dry-run the sanitised brief transfer from an approved export file. Prints counts only.")
    ap.add_argument("export", type=Path, help="JSON list of captains_daily_briefs rows from the approved hosted-side export")
    ap.add_argument("--held", type=Path, help="JSON object {id: digest} the local shadow already holds (default: none)")
    args = ap.parse_args(argv)
    held = json.loads(args.held.read_text(encoding="utf-8")) if args.held else {}
    try:
        summary = dry_run(args.export.read_text(encoding="utf-8"), {int(k): v for k, v in held.items()})
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
