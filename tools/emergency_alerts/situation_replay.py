"""Replay recent alerts through the redesigned situation product and compare with the emails actually sent.

    python3 -I tools/emergency_alerts/situation_replay.py --alerts EXPORT.jsonl --out DIR [--start 2026-12-01 --end 2026-12-09]
        [--sitreps 07:30,12:30,18:30] [--step-min 15]

EXPORT.jsonl: one `alerts` row per line (Prod Ops export; stays local). DIR is created mode 700 and receives:
  metrics.json         counts only (safe to print or commit): emails per day, existing vs proposed, by rule.
  deliveries/          rendered immediate messages and situation reports (contain alert text: LOCAL ONLY).

stdout carries counts only: no headline, description, location or link is printed.

Reconstruction limits (the alerts table keeps one row per event and overwrites it):
  - an alert is treated as active from first sight (created_at / issued_at) to last sight (updated_at / expiry);
  - only its final tier is known, so escalations inside one row are seen only through the emergency_email_* columns;
  - existing emails are counted from emergency_email_sent_at (first email), emergency_email_last_at when later than
    the first (at least one UPDATE), and emergency_email_lifted_at (LIFTED), plus FEED / DIGEST counts if given.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from intelligence import emergency_situations as es

MEL = ZoneInfo("Australia/Melbourne")


def _ts(value: object) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _first(row: dict, *keys: str) -> datetime | None:
    for k in keys:
        v = _ts(row.get(k))
        if v:
            return v
    return None


def window(row: dict) -> tuple[datetime | None, datetime | None]:
    start = _first(row, "created_at", "first_seen", "first_seen_at", "issued_at")
    issued = _ts(row.get("issued_at"))
    if start and issued and issued < start and start - issued < timedelta(hours=6):
        start = issued
    end = _first(row, "last_seen", "last_seen_at", "updated_at")
    exp = _ts(row.get("expiry"))
    if row.get("status") == "active" and not row.get("closed"):
        end = max(filter(None, (end, exp))) if (end or exp) else None
    return start, end


def existing_emails(rows: list[dict], start: datetime, end: datetime) -> list[tuple[datetime, str]]:
    out = []
    for r in rows:
        first = _ts(r.get("emergency_email_sent_at"))
        last = _ts(r.get("emergency_email_last_at"))
        lifted = _ts(r.get("emergency_email_lifted_at"))
        tag = "BOM-HIGH" if es.is_bom(r) else {"emergency_warning": "EW", "watch_and_act": "WA", "advice": "ADVICE"}.get(
            r.get("emergency_email_tier") or r.get("severity") or "", "OTHER")
        if first and start <= first < end:
            out.append((first, tag))
        if last and first and last > first + timedelta(minutes=1) and start <= last < end:
            out.append((last, "UPDATE"))
        if lifted and start <= lifted < end:
            out.append((lifted, "LIFTED"))
    return out


def sitrep_times(start: datetime, end: datetime, spec: str) -> list[datetime]:
    times = [tuple(map(int, t.split(":"))) for t in spec.split(",") if t]
    day = start.astimezone(MEL).date()
    out = []
    while True:
        for h, m in times:
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=MEL)
            if start <= t < end:
                out.append(t)
        day += timedelta(days=1)
        if datetime(day.year, day.month, day.day, tzinfo=MEL) >= end:
            return out


def _render_sitrep(at: datetime, sits: list[es.Situation], changes: dict, quiet: bool) -> str:
    lines = [f"<h2>Situation report {at.astimezone(MEL):%a %d %b %H:%M %Z}</h2>"]
    if quiet:
        lines.append("<p>No material change since the last report.</p>")
    crit = [s for s in sits if s.level == es.CRITICAL]
    ser = [s for s in sits if s.level == es.SERIOUS]
    mon = [s for s in sits if s.level == es.MONITOR]
    lines.append(f"<p>{len(crit)} critical, {len(ser)} serious, {len(mon)} monitoring situations; "
                 f"{sum(len(s.incidents) for s in sits)} active incidents. Since last report: "
                 + ", ".join(f"{v} {k}" for k, v in changes.items() if v) + ".</p>")
    for title, group in (("Critical", crit), ("Serious", ser)):
        if not group:
            continue
        lines.append(f"<h3>{title}</h3><ul>")
        for s in group:
            d = es.describe(s)
            lead = s.incidents[0].lead
            tiers = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(d["warning_levels"].items()))
            places = ", ".join(s.locations()[:6])
            lines.append(
                f"<li><b>{html.escape(s.jurisdiction)} {html.escape(s.family)}</b>: {tiers}. "
                f"Extent: {d['extent']['incidents']} incidents, span {d['extent']['span_km']} km. "
                f"Potential exposure: {html.escape(places) or 'area named in warning'}. "
                f"Confirmed impact: none reported. "
                f"<br><small>Lead: {html.escape(str(lead.get('headline') or ''))}</small></li>")
        lines.append("</ul>")
    if mon:
        by = Counter((s.jurisdiction, s.family) for s in mon)
        lines.append("<h3>Monitoring</h3><p>" + "; ".join(f"{j} {f} x{n}" for (j, f), n in sorted(by.items())) + "</p>")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alerts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", default="2026-12-01")
    ap.add_argument("--end", default="2026-12-09")
    ap.add_argument("--sitreps", default="07:30,12:30,18:30")
    ap.add_argument("--step-min", type=int, default=15)
    ap.add_argument("--feed-digest", default="", help="JSON {day: {FEED: n, DIGEST: n}} from logs, optional")
    args = ap.parse_args(argv)

    os.umask(0o077)
    out = Path(args.out)
    (out / "deliveries").mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)

    rows = [json.loads(line) for line in Path(args.alerts).read_text().splitlines() if line.strip()]
    start = datetime.fromisoformat(args.start).replace(tzinfo=MEL)
    end = datetime.fromisoformat(args.end).replace(tzinfo=MEL)
    spans = []
    for r in rows:
        a, b = window(r)
        if a:
            spans.append((a, b or a + timedelta(hours=1), r))

    # Rows excluded from email by the existing product (hazard reduction, structure fire...) are already filtered
    # at the adapter; everything in `alerts` is eligible for the situation picture.
    policy = es.ImmediatePolicy()
    sitreps = sitrep_times(start, end, args.sitreps)
    deliveries: list[es.Delivery] = []
    last_rep_state: dict[str, str] = {}
    t = start - timedelta(hours=12)  # warm-up: alerts already active when the window opens are not "new"
    step = timedelta(minutes=args.step_min)
    next_rep = 0
    rendered = 0
    per_rule_sits: Counter = Counter()
    peak = 0
    while t < end:
        active = [r for a, b, r in spans if a <= t < b]
        new = policy.step(t, active)
        if t >= start:
            deliveries.extend(new)
            for d in new:
                per_rule_sits[d.rule] += 1
                (out / "deliveries" / f"{t.astimezone(MEL):%Y%m%d-%H%M}-immediate-{d.rule}-{rendered:04d}.json").write_text(
                    json.dumps({"rule": d.rule, "situation": d.situation, "incident": d.incident,
                                "rows": [r for r in active if es.incident_key(r) == d.incident][:3]}, default=str, indent=1))
                rendered += 1
        while next_rep < len(sitreps) and sitreps[next_rep] <= t:
            at = sitreps[next_rep]
            sits = es.situations(active)
            peak = max(peak, len(sits))
            state = {s.key: f"{s.level}:{len(s.incidents)}:{s.wa_or_higher}" for s in sits}
            changes = {
                "new": len(set(state) - set(last_rep_state)),
                "changed": sum(1 for k in state if k in last_rep_state and state[k] != last_rep_state[k]),
                "ended": len(set(last_rep_state) - set(state)),
            }
            quiet = not any(changes.values())
            morning = at.astimezone(MEL).hour < 10
            if morning or not quiet:
                deliveries.append(es.Delivery(at, "sitrep", "SITREP"))
                (out / "deliveries" / f"{at.astimezone(MEL):%Y%m%d-%H%M}-sitrep.html").write_text(
                    _render_sitrep(at, sits, changes, quiet))
            last_rep_state = state
            next_rep += 1
        t += step

    existing = existing_emails(rows, start, end)
    feed_digest = json.loads(Path(args.feed_digest).read_text()) if args.feed_digest else {}
    days = sorted({(start + timedelta(days=i)).astimezone(MEL).date().isoformat() for i in range((end - start).days)})
    per_day = {}
    for day in days:
        ex = Counter(tag for at, tag in existing if at.astimezone(MEL).date().isoformat() == day)
        for k, v in (feed_digest.get(day) or {}).items():
            ex[k] += v
        pr = Counter(d.rule for d in deliveries if d.at.astimezone(MEL).date().isoformat() == day)
        per_day[day] = {"existing": dict(ex), "existing_total": sum(ex.values()),
                        "proposed": dict(pr), "proposed_total": sum(pr.values())}
    all_sits = es.situations([r for _, _, r in spans if _ < end and _ >= start - timedelta(hours=12)])
    metrics = {
        "window": [args.start, args.end],
        "rows": len(rows),
        "rows_in_window": len(spans),
        "incidents": len(es.incidents([r for _, _, r in spans])),
        "situations_over_window": len(all_sits),
        "peak_concurrent_situations_at_sitrep": peak,
        "per_day": per_day,
        "existing_total": sum(v["existing_total"] for v in per_day.values()),
        "proposed_total": sum(v["proposed_total"] for v in per_day.values()),
        "proposed_by_rule": dict(per_rule_sits),
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(json.dumps(metrics, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
