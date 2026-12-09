"""Indicator ledger CLI: list indicator status, or record an observed outcome (append only).

  python -m tools.intelligence.indicator_ledger list   [--register DIR] [--date YYYY-MM-DD] [--text]
  python -m tools.intelligence.indicator_ledger record --key KEY --outcome occurred|did_not_occur|unclear --note TEXT
                                                       [--ref EVENT_ID ...] --actor NAME [--register DIR]

``list`` prints keys, status, dates and judgement ids; indicator wording only with ``--text`` (local terminal use: it is
model-written text over source material and must not be pasted into hosted sessions). ``record`` validates before writing.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

from intelligence import indicator_ledger as il
from intelligence import judgements as jd


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--register")
    ls.add_argument("--date")
    ls.add_argument("--text", action="store_true")
    rec = sub.add_parser("record")
    rec.add_argument("--register")
    rec.add_argument("--key", required=True)
    rec.add_argument("--outcome", required=True, choices=il.OUTCOMES)
    rec.add_argument("--note", required=True)
    rec.add_argument("--ref", action="append", default=[])
    rec.add_argument("--actor", required=True)
    a = ap.parse_args(argv)
    register = jd.Register(a.register)
    today = date.fromisoformat(a.date) if getattr(a, "date", None) else datetime.now(jd.TZ).date()
    entries = il.ledger(register.records(), today)
    if a.cmd == "list":
        for e in entries:
            text = f"  {e.indicator} | trigger: {e.threshold}" if a.text else ""
            print(f"{e.key} {e.status:<8} {e.check_by} {e.judgement_id} open={e.judgement_open} outcome={e.outcome or '-'}{text}")
        print(" ".join(f"{k}={v}" for k, v in il.counts(entries).items()))
        return 0
    try:
        record = il.outcome_record(entries, a.key, a.outcome, a.note, a.ref, actor=a.actor)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    register.append([record])
    print(f"recorded {record['outcome']} for {record['key']} ({record['id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
