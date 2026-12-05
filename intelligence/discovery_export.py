"""Read-only export of held events for ``python -m intelligence.agenda discover`` (flag ``PDB_P3_DISCOVERY``). Manual command only.

    python -m intelligence.discovery_export OUT.jsonl [--days N]
    python -m intelligence.agenda discover OUT.jsonl

Reads through the intelligence store layer (``intelligence_store._get_strict``), so it follows wherever that layer points. It only
reads. Run it with the same environment as the scheduler so that it reaches the authoritative store.

Publisher rules, all of which must pass: the scheduler's own pause and headline-only settings (``public_agent_route.source_rights``;
if they cannot be read, nothing is exported) and ``collection_permissions`` (``mask_rows``, ``excluded_record``). A row whose source
cannot be named is left out. The file holds publisher text: it is written 0600, outside the repository.

An incomplete read, an unreadable registry or no events at all is an error, and no file is written or replaced.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.security import public_agent_route as route
from intelligence import collection_permissions as permissions
from intelligence import discovery_selection as discovery
from intelligence import paged_read, provenance
from intelligence.persistence import intelligence_store as store

REPOSITORY = Path(__file__).resolve().parent.parent
SELECT = ("event_id,source_id,raw_title,raw_summary,canonical_url,published_at,collected_at,suppressed,disposition,event_type,"
          "risk_rating,customer_impact,operational_relevance,intelligence_source_registry(source_name)")
_CARRIED = ("event_id", "source_id", "published_at", "collected_at", "disposition", "event_type", "risk_rating", "customer_impact",
            "operational_relevance")


class ExportError(Exception):
    """Nothing was written."""


def _get(table: str, query: str) -> list:
    return store._get_strict(f"{table}?{query}", timeout=30)


def collect(*, since: datetime, max_rows: int = paged_read.MAX_ROWS) -> tuple[list[dict], dict]:
    """(items permitted to leave the store, counts). Raises ExportError unless the whole window was read."""
    try:
        rights = route.source_rights()
    except Exception as exc:
        raise ExportError(f"publisher restrictions could not be read: {exc}") from exc
    try:
        registry = _get("intelligence_source_registry", "select=source_id,source_name&limit=1")
    except Exception as exc:
        raise ExportError(f"source registry could not be read ({type(exc).__name__})") from exc
    if not registry:
        raise ExportError("the source registry came back empty")
    permissions.forget_registry()
    if permissions.unmatched():
        raise ExportError("the metadata-only setting cannot be trusted")
    rows = paged_read.read_all(
        _get, "intelligence_events",
        f"collected_at=gte.{since.strftime('%Y-%m-%dT%H:%M:%SZ')}&signal_status=neq.DUPLICATE&select={SELECT}" + provenance.select_columns(),
        id_col="event_id", max_rows=max_rows)
    if not rows.complete:
        raise ExportError(f"incomplete read after {len(rows)} event(s): {rows.reason}")
    if not rows:
        raise ExportError("no events were read: check the store and the window")
    items = []
    for row in permissions.mask_rows(list(rows)):
        name = (row.get("intelligence_source_registry") or {}).get("source_name") or ""
        use = route.source_use(name, str(row.get("source_id") or ""), rights) if name else ""
        if not use:
            continue
        item = {"title": row.get("raw_title") or "", "source": name, "url": row.get("canonical_url") or "",
                "summary": (row.get("raw_summary") or "") if use == "full" else "", "suppressed": bool(row.get("suppressed")),
                **{k: row.get(k) for k in _CARRIED}}
        if item["title"] and not permissions.excluded_record(item):
            items.append(item)
    return items, {"read": len(rows), "written": len(items), "left_out": len(rows) - len(items)}


def write(path: Path, items: list[dict]) -> None:
    """One JSON object per line, 0600, replacing ``path`` only once the whole file is on disk."""
    handle, temporary = tempfile.mkstemp(prefix=".discovery-", suffix=".tmp", dir=path.parent)     # mkstemp creates it 0600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            os.fchmod(out.fileno(), 0o600)
            # ASCII escapes: the reader splits lines, and publisher text may hold Unicode line separators
            out.writelines(json.dumps(item) + "\n" for item in items)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="intelligence.discovery_export", description=__doc__.split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--days", type=int, default=7, choices=range(1, 32), metavar="1-31")
    ap.add_argument("--max-rows", type=int, default=paged_read.MAX_ROWS, help="reaching this is an error, not a cut")
    args = ap.parse_args(argv)
    if not discovery.discovery_enabled():
        print(f"discovery is off ({discovery.DISCOVERY_FLAG})", file=sys.stderr)
        return 2
    try:
        if args.out.resolve().is_relative_to(REPOSITORY):
            raise ExportError("the file would be inside the repository")
        items, counts = collect(since=datetime.now(timezone.utc) - timedelta(days=args.days), max_rows=args.max_rows)
        write(args.out, items)
    except (ExportError, OSError) as exc:
        print(f"export failed, nothing written: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
