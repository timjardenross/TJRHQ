"""Offline reconstruction of morning editions from a local snapshot: legacy approximation against corrected selection.

Read-only. No database, no provider, no delivery. Input is a snapshot of persisted events (``events.jsonl`` written by
``replay_briefs.py --fetch``) plus, per day, the text of the edition actually delivered (where held) and a replayed edition.

    python -I tools/intelligence/reconstruct_editions.py --data DIR --dates 2026-12-02,2026-12-03 \
        [--delivered DATE=FILE ...] [--replayed DATE=FILE ...] [--brief-time DATE=ISO ...] --out DIR

Every edition text and every item title stays in ``--out`` (created mode 700). Standard output carries counts and event
identifiers only, so a hosted session can read it without receiving publisher text.

What is compared, per morning (all approximate except the delivered text):
  delivered       the edition the reader received (authoritative; only where the stored text is held locally)
  replayed        the Captain's edition recomposed from the snapshot by replay_briefs.py (approximate)
  legacy_ori      approximate legacy ORI selection: identities first seen by the brief's own 06:00 collection (the legacy brief
                  chose only from items not yet persisted). Collection timing was not retained, so this is NOT an exact replay.
  corrected_ori   publication_window.select_top over the persisted window, with delivery history taken from the earlier
                  reconstructed corrected editions (treated as confirmed).
Limits stated in every report: suppression and rank values are the snapshot's (taken later than the brief), the snapshot holds
only persisted rows, and legacy timing is approximated from collected_at.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from intelligence import brief_compact
from intelligence.brief import publication_window
from intelligence.brief.publication_selection import MIN_RANK

LOCAL = ZoneInfo("Australia/Melbourne")
WINDOW = timedelta(hours=24)
LEGACY_COLLECTION = (timedelta(minutes=-3), timedelta(minutes=5))    # the brief's own sweep, around 06:00 local
TOP = 5                                                                 # OR_INTEL_TOP_EVENTS_LIMIT default
LIMITS = [
    "Legacy ORI selection is approximated from collected_at; the collection timing that decided it was not retained.",
    "Rank and suppression values are the snapshot's, recorded after the brief ran.",
    "The snapshot holds persisted rows only; anything never stored cannot be recovered here.",
    "Delivered editions are the authoritative publication record; replayed editions are approximations.",
    "Matching an item to an edition uses its normalised title; paraphrased items are not detected (undercounts carriage).",
    "Reader-received text is the part above the full-detail marker; the full detail is stored, not sent.",
]


def ts(value) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def norm(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def key_phrase(title: str, words: int = 8) -> str:
    """The part of a title used to find it in an edition: its first words, normalised. Short titles are not matched."""
    parts = norm(title).split()
    return " ".join(parts[:words]) if len(parts) >= 4 else ""


def carried(row: dict, edition_norm: str) -> bool:
    phrase = key_phrase(row.get("raw_title") or "")
    return bool(phrase) and phrase in edition_norm


_COMMON = {"about", "after", "again", "against", "amid", "among", "before", "being", "between", "could", "during", "first",
           "following", "from", "further", "their", "there", "these", "under", "update", "updated", "warns", "where", "which",
           "while", "would", "australia", "australian", "australians", "government", "people", "report", "reports", "says",
           "said", "today", "latest", "new", "news"}


def distinctive(title: str) -> set[str]:
    return {w for w in norm(title).split() if (len(w) >= 5 or w.isdigit() and len(w) >= 2) and w not in _COMMON}


def carried_loosely(row: dict, edition_norm: str, share: float = 0.6) -> bool:
    """Conservative carriage test for paraphrased editions: most of the title's distinctive words appear in the edition."""
    words = distinctive(row.get("raw_title") or "")
    if len(words) < 2:
        return carried(row, edition_norm)
    present = set(edition_norm.split())
    return len(words & present) / len(words) >= share


def is_australian(row: dict) -> bool:
    geo = str(row.get("geography") or "").casefold()
    return "au" == geo or "australia" in geo or geo.startswith("au")


def legacy_selection(rows: list[dict], brief_at: datetime, top: int = TOP) -> list[dict]:
    """Approximate legacy ORI candidates: unsuppressed identities first seen during the brief's own sweep, best first."""
    start, end = brief_at + LEGACY_COLLECTION[0], brief_at + LEGACY_COLLECTION[1]
    first_seen: dict[str, datetime] = {}
    for r in rows:
        k = publication_window.identity_of(r)
        t = ts(r["collected_at"])
        if k not in first_seen or t < first_seen[k]:
            first_seen[k] = t
    picked = [r for r in rows if start <= ts(r["collected_at"]) < end and first_seen[publication_window.identity_of(r)] >= start
              and not r.get("suppressed")]
    picked.sort(key=lambda r: -float(r.get("rank_score") or 0))
    return picked[:top]


class SnapshotStore:
    """The two store reads select_top needs, answered from the snapshot as of the brief time."""

    def __init__(self, rows: list[dict], brief_at: datetime, cycles: list[dict]):
        self.rows, self.brief_at, self.cycles = rows, brief_at, cycles

    def fetch_window_events(self, period_start):
        return [r for r in self.rows if period_start <= ts(r["collected_at"]) < self.brief_at and not r.get("suppressed")]

    def fetch_confirmed_cycles(self, period_start):
        return self.cycles


def near_duplicates(rows: list[dict]) -> int:
    """Items in one edition whose normalised titles share their first six words with an earlier item."""
    seen, dup = set(), 0
    for r in rows:
        k = key_phrase(r.get("raw_title") or "", 6)
        if k and k in seen:
            dup += 1
        seen.add(k)
    return dup


def band(rank: float) -> str:
    return "70+" if rank >= 70 else "55-69" if rank >= 55 else "40-54" if rank >= MIN_RANK else "<40"


def summarise(rows: list[dict]) -> dict:
    out = {"count": len(rows), "australian": sum(is_australian(r) for r in rows), "bands": {}}
    for r in rows:
        b = band(float(r.get("rank_score") or 0))
        out["bands"][b] = out["bands"].get(b, 0) + 1
    return out


def render_items(heading: str, rows: list[dict], reasons: dict[str, str] | None = None) -> str:
    lines = [f"<b>{heading}</b>"]
    for r in rows:
        when = ts(r["collected_at"]).astimezone(LOCAL).strftime("%a %H:%M")
        why = f" [{reasons.get(str(r['event_id']))}]" if reasons else ""
        lines.append(f"- {html.escape(r.get('raw_title') or '')} ({html.escape(r.get('source_name') or '')}; rank "
                     f"{float(r.get('rank_score') or 0):.0f}; seen {when}){why}")
    if not rows:
        lines.append("- None selected.")
    return "\n".join(lines)


def reconstruct_day(day: date, rows: list[dict], brief_at: datetime, history_cycles: list[dict], delivered: str | None,
                    replayed: str | None, prior_editions: list[str]) -> tuple[dict, dict, list[dict]]:
    """One morning. Returns (report with counts and ids, local texts, corrected rows for the next day's history)."""
    period_start = brief_at - WINDOW
    store = SnapshotStore(rows, brief_at, history_cycles)
    chosen, selection, _unlinked = publication_window.select_top(store, period_start, TOP)
    by_id = {str(r["event_id"]): r for r in rows}
    corrected = [by_id[e.event_id] for e in chosen]
    reasons = {e["event_id"]: e["reason"] for e in selection.included}
    material = [by_id[e["event_id"]] for e in selection.included]          # every eligible, unbriefed item before the cap
    legacy = legacy_selection(rows, brief_at)
    legacy_ids = {str(r["event_id"]) for r in legacy}

    reference = delivered if delivered is not None else replayed
    # what the reader received is the part above the full-detail marker; the full stored record is kept for the portal/archive
    reader = brief_compact.delivered_part(reference) if reference is not None else None
    ref_norm, full_norm = norm(reader or ""), norm(reference or "")
    prior_norm = norm(" ".join(brief_compact.delivered_part(t) for t in prior_editions))
    in_ref = [r for r in corrected if reader is not None and carried(r, ref_norm)]
    recovered = [r for r in corrected if str(r["event_id"]) not in legacy_ids
                 and not (reader is not None and carried_loosely(r, ref_norm))]
    in_ref_loose = [r for r in corrected if reader is not None and carried_loosely(r, ref_norm)]
    material_loose = [r for r in material if reader is not None and carried_loosely(r, ref_norm)]
    repeated = [r for r in corrected if prior_editions and carried(r, prior_norm)]
    material_carried = [r for r in material if reader is not None and carried(r, ref_norm)]
    material_in_full = [r for r in material if delivered is not None and carried(r, full_norm)]
    report = {
        "date": day.isoformat(),
        "brief_at_utc": brief_at.astimezone(timezone.utc).isoformat(timespec="minutes"),
        "reference": "delivered" if delivered is not None else ("replayed (approximate)" if replayed is not None else "none held"),
        "window_persisted_unsuppressed": len(store.fetch_window_events(period_start)),
        "eligible_unbriefed": summarise(material),
        "eligible_in_reader_part": len(material_carried) if reference is not None else None,
        "eligible_in_reader_part_loose": len(material_loose) if reference is not None else None,
        "eligible_in_full_stored_record": len(material_in_full) if delivered is not None else None,
        "reader_part_chars": len(reader) if reader is not None else None,
        "legacy_ori_approx": {**summarise(legacy), "ids": sorted(legacy_ids)},
        "corrected_ori": {**summarise(corrected), "ids": [str(r["event_id"]) for r in corrected],
                          "reasons": sorted({reasons.get(str(r["event_id"]), "") for r in corrected})},
        "corrected_already_in_reference_edition": len(in_ref) if reference is not None else None,
        "corrected_already_in_reference_edition_loose": len(in_ref_loose) if reference is not None else None,
        "recovered": {**summarise(recovered), "ids": [str(r["event_id"]) for r in recovered]},
        "introduced_repetition": {"in_earlier_editions": len(repeated), "near_duplicates_within_edition": near_duplicates(corrected),
                                  "ids": [str(r["event_id"]) for r in repeated]},
        "excluded_reasons": _reason_counts(selection.excluded),
    }
    marker = "<i>Reconstruction: corrected selection over the persisted window (offline replay, approximate). Not delivered.</i>"
    added = render_items("PRIORITY INTELLIGENCE NOT CARRIED BY THIS EDITION (corrected selection)",
                         [r for r in corrected if r not in in_ref_loose], reasons)
    texts = {
        "legacy-ori-approx": render_items("ORI SELECTION, legacy approximation", legacy),
        "corrected-ori": render_items("ORI SELECTION, corrected", corrected, reasons),
    }
    if reference is not None:
        texts["complete-corrected"] = f"{reader.rstrip()}\n\n{marker}\n\n{added}"
    return report, texts, corrected


def _reason_counts(excluded: list[tuple[str, str]]) -> dict:
    out: dict[str, int] = {}
    for _id, reason in excluded:
        out[reason] = out.get(reason, 0) + 1
    return out


def load_rows(data: str) -> list[dict]:
    with open(os.path.join(data, "events.jsonl"), encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def _read(path: str | None) -> str | None:
    if path is None:
        return None
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _pairs(values: list[str]) -> dict[str, str]:
    return dict(v.split("=", 1) for v in values)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--data", required=True)
    p.add_argument("--dates", required=True, help="comma-separated Melbourne dates of the mornings")
    p.add_argument("--delivered", action="append", default=[], help="DATE=FILE: delivered edition text")
    p.add_argument("--replayed", action="append", default=[], help="DATE=FILE: replayed Captain's edition")
    p.add_argument("--brief-time", action="append", default=[], help="DATE=ISO time the ORI brief ran (default 06:02 local)")
    p.add_argument("--out", required=True)
    args = p.parse_args(argv)
    rows = load_rows(args.data)
    delivered, replayed, times = _pairs(args.delivered), _pairs(args.replayed), _pairs(args.brief_time)
    os.makedirs(args.out, mode=0o700, exist_ok=True)
    os.chmod(args.out, 0o700)
    history: list[dict] = []
    prior: list[str] = []
    reports = []
    for d in args.dates.split(","):
        day = date.fromisoformat(d)
        brief_at = ts(times[d]) if d in times else datetime(day.year, day.month, day.day, 6, 2, tzinfo=LOCAL)
        dtext, rtext = _read(delivered.get(d)), _read(replayed.get(d))
        report, texts, corrected = reconstruct_day(day, rows, brief_at, history, dtext, rtext, prior)
        report["texts"] = {}
        for name, text in texts.items():
            path = os.path.join(args.out, f"{d}-{name}.txt")
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
                fh.write(text)
            report["texts"][name] = {"chars": len(text), "sha256_16": hashlib.sha256(text.encode()).hexdigest()[:16]}
        reports.append(report)
        history.append({"delivered": True, "rows": corrected})
        prior.append(dtext if dtext is not None else (rtext or ""))
    result = {"limits": LIMITS, "days": reports}
    with open(os.open(os.path.join(args.out, "report.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        json.dump(result, fh, indent=1)
    json.dump(result, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
