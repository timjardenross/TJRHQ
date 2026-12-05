#!/usr/bin/env python3
"""Fail when a test run skipped tests it was supposed to run. Reads a pytest --junitxml report.

    python3 tools/ci/skips.py report.xml --allow INTEL_PRODUCTS_EVIDENCE_DIR

A skip passes only when its reason contains one of the --allow strings. A report in which nothing ran also fails.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET


def check(report_path: str, allowed: list[str]) -> tuple[int, int, list[str]]:
    """Return (ran, skipped_allowed, unexpected skip descriptions)."""
    ran = ok_skips = 0
    unexpected: list[str] = []
    for case in ET.parse(report_path).getroot().iter("testcase"):
        skip = case.find("skipped")
        if skip is None:
            ran += 1
            continue
        reason = f"{skip.get('message') or ''} {skip.text or ''}"
        if any(a in reason for a in allowed):
            ok_skips += 1
        else:
            unexpected.append(f"{case.get('classname')}::{case.get('name')}: {(skip.get('message') or '').strip()}")
    return ran, ok_skips, unexpected


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report")
    ap.add_argument("--allow", action="append", default=[], help="substring of an acceptable skip reason (repeatable)")
    args = ap.parse_args(argv)

    ran, ok_skips, unexpected = check(args.report, args.allow)
    print(f"{ran} test(s) ran, {ok_skips} skipped for an accepted reason, {len(unexpected)} skipped unexpectedly")
    for line in unexpected:
        print(f"  unexpected skip: {line}")
    if unexpected:
        return 1
    if ran == 0:
        print("no test ran")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
