"""Owner's tool.  python -m intelligence.commissioning <command>   (flag PDB_P3_COMMISSIONING; no model or provider is called)

With PDB_P3_APPROVAL_PROVENANCE on, ``decide ... approve`` and ``review-failure`` are refused here: they are answered in XO.

    init-ledger                              first use only
    init-spend-ledger PATH --paid-usd N      create the Gemini spend ledger the strict router requires
    propose FILE.json --by NAME
    decide PROPOSAL approve|decline|defer --by NAME
    pending | watch | bypass
    outcome MANDATE FILE.json --by NAME
    report MANDATE
    review-failure MANDATE --reason TEXT --by NAME
    close MANDATE --reason TEXT --by NAME
    reconcile PROVIDER/ACCOUNT REMAINING
    held                                     reservations with no recorded outcome (counted in full)
    settle-unknown RESERVATION               count one in full as failed, so a newer balance reading can absorb it
    view-state FILE.json --by NAME           {"question", "position"}
    view-brief VIEW                          what the first argument is given: no position
    view-argue VIEW FILE.json --by NAME      {"argument", "sources"}
    view-reveal VIEW                         refused until the first argument is recorded
    view-revise VIEW FILE.json --by NAME     {"argument", "reason_kind", "reason", "sources"}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from intelligence.commissioning import config, ledger, paths, records


def _spend_ledger(path: Path, paid_usd: float) -> None:
    config.require_on()
    now = datetime.now(timezone.utc)
    body = {"month": now.strftime("%Y-%m"), "paid_usd": config.number(paid_usd, "paid_usd"), "free_usd": 0.0, "calls": 0, "by": {}}
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)          # never over an existing ledger
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(body, handle)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="commissioning")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, args in (("init-ledger", ()), ("init-spend-ledger", ("path",)), ("propose", ("file",)), ("decide", ("id", "decision")),
                       ("pending", ()), ("watch", ()), ("bypass", ()), ("outcome", ("id", "file")), ("report", ("id",)),
                       ("review-failure", ("id",)), ("close", ("id",)), ("reconcile", ("account", "remaining")),
                       ("view-state", ("file",)), ("view-brief", ("id",)), ("view-argue", ("id", "file")), ("view-reveal", ("id",)),
                       ("view-revise", ("id", "file")), ("held", ()), ("settle-unknown", ("id",))):
        p = sub.add_parser(name)
        for arg in args:
            p.add_argument(arg, type=float if arg == "remaining" else str)
        if name in ("propose", "decide", "outcome", "review-failure", "close", "view-state", "view-argue", "view-revise"):
            p.add_argument("--by", required=True)
        if name in ("review-failure", "close"):
            p.add_argument("--reason", required=True)
        if name == "init-spend-ledger":
            p.add_argument("--paid-usd", type=float, required=True)
    a = ap.parse_args(argv)
    read = lambda f: json.loads(Path(f).read_text(encoding="utf-8"))
    try:
        if a.cmd == "init-ledger":
            ledger.init()
        elif a.cmd == "init-spend-ledger":
            _spend_ledger(Path(a.path), a.paid_usd)
        elif a.cmd == "propose":
            print(records.propose(read(a.file), by=a.by))
        elif a.cmd == "decide":
            print(records.decide(a.id, a.decision, by=a.by) or a.decision)
        elif a.cmd in ("pending", "watch"):
            for p in records.pending() if a.cmd == "pending" else records.passive_watch():
                print(p["id"], p["question"])
        elif a.cmd == "bypass":
            for path, what in paths.UNGOVERNED:
                print(f"{path}: {what}")
        elif a.cmd == "outcome":
            print(records.record_outcome(a.id, read(a.file), by=a.by))
        elif a.cmd == "report":
            print("\n".join(records.report_lines(a.id)))
        elif a.cmd == "review-failure":
            records.review_failure(a.id, reason=a.reason, by=a.by)
        elif a.cmd == "close":
            records.close(a.id, reason=a.reason, by=a.by)
        elif a.cmd == "held":
            for key, row in ledger.held().items():
                print(key, row["mandate"], row["account"], f"{row['units']:g}", row["at"])
        elif a.cmd == "settle-unknown":
            ledger.settle(a.id, None, "failed")
        elif a.cmd == "view-state":
            body = read(a.file)
            print(records.state_view(body["question"], body["position"], by=a.by))
        elif a.cmd == "view-brief":
            print(json.dumps(records.blind_brief(a.id)))
        elif a.cmd == "view-argue":
            body = read(a.file)
            records.argue_view(a.id, body["argument"], body["sources"], by=a.by)
        elif a.cmd == "view-reveal":
            print(records.reveal_view(a.id))
        elif a.cmd == "view-revise":
            body = read(a.file)
            records.revise_view(a.id, body["argument"], reason_kind=body["reason_kind"], reason=body["reason"], by=a.by,
                                sources=body.get("sources"))
        else:
            print(json.dumps(ledger.reconcile(a.account, a.remaining)))
    except (config.Refused, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
