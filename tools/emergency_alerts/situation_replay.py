"""Replay recent alerts through the redesigned situation product and compare with the emails actually sent.

    python3 -I tools/emergency_alerts/situation_replay.py --alerts EXPORT.jsonl --out DIR [--start 2026-12-01 --end 2026-12-09]
        [--sitreps 07:30,12:30,18:30] [--step-min 15] [--ref REF.csv] [--delivered DELIVERED.json] [--feed-state FEED_STATE.jsonl]

EXPORT.jsonl  one `alerts` row per line (Prod Ops export; stays local).
REF.csv       optional public reference points: lat,lon,kind,value,name,critical (population centroids, infrastructure).
DELIVERED     optional {day: {TAG: n}} of emails actually delivered (Prod Ops); replaces the reconstruction below.
FEED_STATE    optional emergency_alert_feed_state export (one row per line): a source with a recorded problem is treated
              as not collected from its `since` onwards.
Feed health: each cycle passes the policy the sources proven collected at that time (a row of the source seen at or after
it, and no recorded feed problem). An alert missing while its source is unproven is held, never lifted; the count of
incidents still held at the end of the window is reported as held_unconfirmed.

DIR is created mode 700 and receives:
  metrics.json   counts only (safe to print/commit): emails per day existing vs proposed, by rule; situations.
  emails/        every proposed email rendered in full (.html), plus cowork.jsonl (the non-notifying machine feed).
                 These contain alert text: LOCAL ONLY, never commit or send.

stdout carries counts only: no headline, description, location or link is printed.

Reconstruction limits (the alerts table keeps one row per event and overwrites it):
  - an alert is active from first sight (created_at / issued_at) to last sight (updated_at, or expiry while active);
  - only its final tier is known, so escalation inside one row is invisible to the replay;
  - without DELIVERED, existing emails are reconstructed from the emergency_email_* columns: sent_at (first email),
    last_at later than sent_at (at least one UPDATE), lifted_at (LIFTED). That undercounts repeated UPDATEs, FEED and
    DIGEST emails, so a reduction is only claimed against DELIVERED counts.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.platform import alert_email
from intelligence import emergency_situations as es

MEL = ZoneInfo("Australia/Melbourne")
TIER_NAME = {"emergency_warning": "Emergency Warning", "watch_and_act": "Watch and Act", "advice": "Advice",
             "unknown": "no agency tier", "bom_high": "BoM high attention", "bom_standard": "BoM standard"}
RULE_TAG = {"I1": "EW", "I2": "BOM-CRITICAL", "I3": "ESCALATION", "I4": "EW-LIFTED"}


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
    if row.get("status") == "active" and not row.get("closed") and exp:
        end = max(end, exp) if end else exp
    return start, end


def source_evidence(rows: list[dict]) -> dict[str, datetime]:
    """Latest time each source is known to have been collected: the latest first/last sight of any of its rows."""
    out: dict[str, datetime] = {}
    for r in rows:
        src = str(r.get("source_key") or "")
        for k in ("last_seen", "last_seen_at", "updated_at", "created_at", "first_seen", "first_seen_at"):
            v = _ts(r.get(k))
            if v and (src not in out or v > out[src]):
                out[src] = v
    return out


def feed_down_since(path: str) -> dict[str, datetime]:
    """source -> since, for sources with a recorded feed problem (emergency_alert_feed_state export)."""
    out: dict[str, datetime] = {}
    if not path:
        return out
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("problem"):
            out[str(r.get("source_key"))] = _ts(r.get("since")) or datetime.min.replace(tzinfo=timezone.utc)
    return out


def sources_ok_at(t: datetime, evidence: dict[str, datetime], down: dict[str, datetime]) -> set[str]:
    """Sources proven collected at t: seen at or after t, and not inside a recorded feed problem."""
    return {s for s, last in evidence.items() if last >= t and not (s in down and t >= down[s])}


def existing_emails(rows: list[dict], start: datetime, end: datetime) -> list[tuple[datetime, str]]:
    out = []
    for r in rows:
        first, last, lifted = (_ts(r.get(k)) for k in ("emergency_email_sent_at", "emergency_email_last_at", "emergency_email_lifted_at"))
        tag = "BOM-HIGH" if es.is_bom(r) else {"emergency_warning": "EW", "watch_and_act": "WA", "advice": "ADVICE"}.get(
            r.get("emergency_email_tier") or r.get("severity") or "", "OTHER")
        if first and start <= first < end:
            out.append((first, tag))
        if last and first and last > first + timedelta(minutes=1) and start <= last < end:
            out.append((last, "UPDATE"))
        # lifted_at is also stamped silently for non-EW alerts; only an emailed Emergency Warning gets a LIFTED email
        if lifted and start <= lifted < end and r.get("emergency_email_tier") == "emergency_warning":
            out.append((lifted, "LIFTED"))
    return out


def shadow_checks(rows: list[dict], log: list[tuple[datetime, str, str | None]], start: datetime, end: datetime) -> dict:
    """Shadow pass criteria 1-2 as counts and ids: every Emergency Warning email actually sent has an I1 for the same
    incident no later than one cycle after it (the export has one row per event, so an escalated alert may show EW
    earlier in the replay), and every LIFTED email has an I4 within an hour. Unmatched alert ids are listed."""
    def first(rule: str, key: str) -> list[datetime]:
        return [t for t, r, k in log if r == rule and k == key]

    ew_sent = ew_ok = lift_sent = lift_ok = 0
    missed_ew, missed_lift, delay_min = [], [], []
    for r in rows:
        if r.get("emergency_email_tier") != "emergency_warning":
            continue
        key = es.incident_key(r)
        sent, lifted = _ts(r.get("emergency_email_sent_at")), _ts(r.get("emergency_email_lifted_at"))
        if sent and start <= sent < end:
            ew_sent += 1
            hits = [t for t in first("I1", key) if t <= sent + timedelta(minutes=15)]
            if hits:
                ew_ok += 1
                delay_min.append(round((min(hits, key=lambda t: abs(t - sent)) - sent).total_seconds() / 60))
            else:
                missed_ew.append(str(r.get("id")))
        if lifted and start <= lifted < end:
            lift_sent += 1
            if any(abs(t - lifted) <= timedelta(hours=1) for t in first("I4", key)):
                lift_ok += 1
            else:
                missed_lift.append(str(r.get("id")))
    i2 = sorted({k for t, r, k in log if r == "I2" and k})
    return {"ew_emails_sent": ew_sent, "ew_with_i1": ew_ok, "ew_missed_alert_ids": missed_ew,
            "i1_minus_sent_minutes_max": max(delay_min) if delay_min else None,
            "lifted_emails_sent": lift_sent, "lifted_with_i4": lift_ok, "lifted_missed_alert_ids": missed_lift,
            "i2_incidents_for_manual_check": i2}


def sitrep_times(start: datetime, end: datetime, spec: str) -> list[datetime]:
    times = [tuple(map(int, t.split(":"))) for t in spec.split(",") if t]
    day, out = start.astimezone(MEL).date(), []
    while datetime(day.year, day.month, day.day, tzinfo=MEL) < end:
        for h, m in times:
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=MEL)
            if start <= t < end:
                out.append(t)
        day += timedelta(days=1)
    return out


def load_ref(path: str) -> es.ExposureIndex | None:
    if not path or not Path(path).exists():
        return None
    pts = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            pts.append(es.RefPoint(float(r["lat"]), float(r["lon"]), r["kind"], int(float(r.get("value") or 1)),
                                   r.get("name") or "", str(r.get("critical") or "").lower() in ("1", "true", "yes")))
    return es.ExposureIndex(pts)


# ---------- rendering (local only) ----------

def _e(x: object) -> str:
    return html.escape(str(x if x is not None else ""))


def _when(ts: object, jur: str | None = None) -> str:
    dt = _ts(ts)
    return dt.astimezone(MEL).strftime("%a %d %b %H:%M %Z") if dt else "time not given"


def title(sit: es.Situation) -> str:
    where = ", ".join(sit.locations()[:2]) or (sit.incidents[0].lead.get("headline") or "")[:60]
    return f"{'/'.join(sit.jurisdictions)} {sit.family.replace('_', ' ')}: {where}"


def _fields(pairs: list[tuple[str, object]]) -> str:
    return "<pre>" + "\n".join(f"{k}: {v if v is not None else ''}" for k, v in pairs) + "</pre>"


def _situation_block(sit: es.Situation, progression: str = "") -> str:
    d = es.describe(sit)
    levels = ", ".join(f"{n} {TIER_NAME.get(k, k)}" for k, n in sorted(d["warning_levels"].items(), key=lambda kv: kv[0]))
    e = d["potential_exposure"]
    if e["band"] == es.EXPOSURE_UNKNOWN:
        expo = "not assessed (no reference data for this area yet)"
    else:
        infra = ", ".join(f"{n} {k}" for k, n in sorted(e["infrastructure_within_reach"].items()) if k != "critical") or "no listed infrastructure"
        near = ", ".join(sit.exposure.places[:3])
        expo = (f"{e['band']}: about {e['population_within_reach'] or 0:,} people"
                + (f" (largest localities: {near})" if near else "") + f"; {infra} within the hazard's reach")
    places = ", ".join(sit.locations()[:8])
    leads = sorted(sit.incidents, key=lambda i: (-es.TIER_RANK.get(i.tier, 0), i.key))[:4]
    lead_html = "".join(
        f"<li>{_e(TIER_NAME.get(i.tier if not es.is_bom(i.lead) else 'bom_' + es.bom_attention(i.lead)))}: "
        f"{_e(i.lead.get('headline'))} ({_e(i.lead.get('location') or i.jurisdiction)}; issued {_e(_when(i.lead.get('issued_at')))}) "
        f"<a href=\"{_e(i.lead.get('canonical_url'))}\">source</a></li>" for i in leads)
    more = len(sit.incidents) - len(leads)
    return (
        f"<h4>{_e(title(sit))} [{sit.level.upper()}]</h4><ul>"
        f"<li><b>Warning levels:</b> {_e(levels)}</li>"
        f"<li><b>Extent:</b> {d['extent']['incidents']} incident(s) in {_e(', '.join(d['jurisdictions']))}"
        + (f", spanning {d['extent']['span_km']} km" if d['extent']['span_km'] else "")
        + (f"; places named: {_e(places)}" if places else "") + "</li>"
        f"<li><b>Potential exposure:</b> {_e(expo)}. <i>Potential only: proximity is not disruption.</i></li>"
        f"<li><b>Confirmed impact:</b> {'; '.join(map(_e, d['confirmed_impact'])) or 'none reported by operators or agencies'}</li>"
        + (f"<li><b>Since last report:</b> {_e(progression)}</li>" if progression else "")
        + f"</ul><p>Current warnings{' (top 4)' if more > 0 else ''}:</p><ul>{lead_html}</ul>"
        + (f"<p>+ {more} more in this situation.</p>" if more > 0 else ""))


def render_immediate(d: es.Delivery, sit: es.Situation | None, inc_rows: list[dict], next_rep: datetime | None) -> tuple[str, str]:
    row = inc_rows[0] if inc_rows else {}
    tag = RULE_TAG[d.rule]
    what = {
        "I1": "New or escalated Emergency Warning",
        "I2": "Bureau critical warning issued",
        "I3": "Situation escalated materially (exposure or spread)",
        "I4": "Emergency Warning lifted or downgraded",
    }[d.rule]
    subj_core = (row.get("headline") or (title(sit) if sit else "situation")) if d.rule != "I3" else (title(sit) if sit else "situation")
    subject = f"[{tag}] {row.get('jurisdiction') or '/'.join(sit.jurisdictions if sit else [])} - {subj_core}"
    change = {"I4": "lifted", "I1": "escalated" if (row.get("emergency_email_tier") not in (None, "emergency_warning")) else "new"}.get(d.rule, "new")
    body = alert_email.fields_block(tag, row, {**es.cowork_extra(d.situation or "", d.incident or "", change, "immediate"),
                                               "Rule": d.rule}) if row else _fields([("Notice", tag), ("Situation", d.situation)])
    body += f"<h3>{_e(what)}</h3>"
    if row:
        body += (f"<p><b>{_e(row.get('headline'))}</b><br>{_e(row.get('location'))}<br>"
                 f"{_e((row.get('description') or '')[:600])}</p>")
    body += "<h3>The situation now</h3>" + (_situation_block(sit) if sit else "<p>Incident no longer listed by the agency.</p>")
    if next_rep:
        body += f"<p>Next situation report {next_rep.astimezone(MEL):%a %H:%M}. Routine updates are held for it.</p>"
    return subject, body


def render_sitrep(at: datetime, sits: list[es.Situation], prog: dict, counts: dict, quiet: bool, records: list[tuple[dict, str, str]]) -> tuple[str, str]:
    crit = [s for s in sits if s.level == es.CRITICAL]
    ser = [s for s in sits if s.level == es.SERIOUS]
    mon = [s for s in sits if s.level == es.MONITOR]
    change = ", ".join(f"{v} {k}" for k, v in counts.items() if v) or "no change"
    subject = f"[SITREP] {at.astimezone(MEL):%a %d %b %H:%M} - {len(crit)} critical, {len(ser)} serious situations; {change}"
    body = _fields([("Type", "SITREP"), ("Issued", at.isoformat()), ("Critical", len(crit)), ("Serious", len(ser)),
                    ("Monitoring", len(mon)), ("Incidents", sum(len(s.incidents) for s in sits)), ("Changes", change),
                    ("Machine records", len(records))])
    body += f"<h2>Emergency situation report, {at.astimezone(MEL):%A %d %B %H:%M %Z}</h2>"
    if quiet:
        body += "<p>No material change since the last report.</p>"
    ended = prog.get("_ended") or []
    if ended:
        body += "<p><b>Ended since last report:</b> " + _e("; ".join(ended[:10])) + (f" (+{len(ended) - 10})" if len(ended) > 10 else "") + "</p>"
    for label, group in (("Critical", crit), ("Serious", ser)):
        if group:
            body += f"<h3>{label}</h3>" + "".join(_situation_block(s, prog.get(s.key, "")) for s in group)
    if mon:
        by = Counter((("/".join(s.jurisdictions)), s.family.replace("_", " ")) for s in mon)
        n_inc = Counter((("/".join(s.jurisdictions)), s.family.replace("_", " ")) for s in mon for _ in s.incidents)
        body += "<h3>Monitoring (advice and standard weather warnings)</h3><p>" + _e(
            "; ".join(f"{j} {f}: {n_inc[(j, f)]} warning(s) in {n} situation(s)" for (j, f), n in sorted(by.items()))) + "</p>"
    body += ("<p><small>Warning levels are the issuing agency's. Potential exposure is estimated from public reference data "
             "within the hazard's reach of reported incident points; it is not reported disruption. Confirmed impact is shown "
             "only when an operator or agency reports it. Being near a warning does not mean a site or service is disrupted. "
             "Reference data: ABS Census 2021 (SAL) and ASGS Ed. 3; Dept of Infrastructure Key Freight Routes; "
             "Geoscience Australia Liquid Fuel Terminals; all CC BY 4.0 (data/reference/ATTRIBUTION.md).</small></p>")
    if records:
        body += (f"<h3>Machine records ({len(records)} alert changes since the last report)</h3>"
                 "<p><small>One header block per alert change, same fields as today's alert emails, for Cowork. "
                 "Also attached as records.jsonl.</small></p>")
        body += "".join(alert_email.fields_block(es.cowork_notice(row, ch), row, es.cowork_extra(sk, es.incident_key(row), ch, "sitrep"))
                        for row, sk, ch in records)
    return subject, body


def _page(subject: str, body: str) -> str:
    return f"<!doctype html><meta charset=utf-8><title>{_e(subject)}</title><p><b>Subject:</b> {_e(subject)}</p><hr>{body}"


# ---------- replay ----------

def _match_prev(sit: es.Situation, prev: dict[str, dict]) -> str | None:
    keys = {i.key for i in sit.incidents}
    best = max(prev.items(), key=lambda kv: len(keys & kv[1]["incidents"]), default=None)
    return best[0] if best and keys & best[1]["incidents"] else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alerts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", default="2026-12-01")
    ap.add_argument("--end", default="2026-12-09")
    ap.add_argument("--sitreps", default="07:30,12:30,18:30")
    ap.add_argument("--step-min", type=int, default=15)
    ap.add_argument("--ref", default=str(Path(__file__).resolve().parents[2] / "data" / "reference" / "exposure_ref.csv"))
    ap.add_argument("--delivered", default="")
    ap.add_argument("--feed-state", default="")
    args = ap.parse_args(argv)

    os.umask(0o077)
    out = Path(args.out)
    emails = out / "emails"
    emails.mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)
    emails.chmod(0o700)

    rows = [json.loads(line) for line in Path(args.alerts).read_text().splitlines() if line.strip()]
    start = datetime.fromisoformat(args.start).replace(tzinfo=MEL)
    end = datetime.fromisoformat(args.end).replace(tzinfo=MEL)
    spans = []
    for r in rows:
        a, b = window(r)
        if a:
            spans.append((a, b if b and b > a else a + timedelta(hours=1), r))

    exposure = load_ref(args.ref)
    evidence = source_evidence(rows)
    down = feed_down_since(args.feed_state)
    policy = es.ImmediatePolicy(exposure)
    reps = sitrep_times(start, end, args.sitreps)
    deliveries: list[es.Delivery] = []
    prev_rep: dict[str, dict] = {}
    inc_state: dict[str, tuple[str, str]] = {}  # incident -> (tier, situation)
    cowork = (emails / "cowork.jsonl").open("w")
    cowork_n = 0
    pending: list[tuple[dict, str, str]] = []
    last_row: dict[str, dict] = {}
    sits_per_day: dict[str, set] = {}
    largest = 0
    t = start - timedelta(hours=12)  # warm-up: alerts already active at the start are not "new"
    step = timedelta(minutes=args.step_min)
    nxt = 0
    last_present: set[str] = set()
    immediate_items: Counter = Counter()
    immediate_log: list[tuple[datetime, str, str | None]] = []
    while t < end:
        active = [r for a, b, r in spans if a <= t < b]
        new = policy.step(t, active, sources_ok_at(t, evidence, down))
        last_present = {es.incident_key(r) for r in active}
        live = t >= start
        sits = es.situations(active, exposure) if (new or live) else []
        by_key = {s.key: s for s in sits}
        inc_to_sit = {i.key: s for s in sits for i in s.incidents}
        if live:
            day = t.astimezone(MEL).date().isoformat()
            sits_per_day.setdefault(day, set()).update(s.key for s in sits if s.level != es.MONITOR)
            largest = max([largest] + [len(s.incidents) for s in sits])
            # Cowork feed: one record per incident change (new / escalated / downgraded / ended)
            current = {}
            for s in sits:
                for i in s.incidents:
                    current[i.key] = (i.tier, s.key)
                    before = inc_state.get(i.key)
                    change = "new" if before is None else (
                        "escalated" if es.TIER_RANK.get(i.tier, 0) > es.TIER_RANK.get(before[0], 0) else
                        "downgraded" if es.TIER_RANK.get(i.tier, 0) < es.TIER_RANK.get(before[0], 0) else None)
                    last_row[i.key] = i.lead
                    if change:
                        pending.append((i.lead, s.key, change))
            for k in set(inc_state) - set(current):
                if k in last_row:
                    pending.append((last_row[k], inc_state[k][1], "lifted"))
            inc_state = current
            # Each critical item is its own email at detection; only non-critical immediates of one cycle share an email.
            for group in es.immediate_messages(new):
                parts = []
                for d in group:
                    sit = inc_to_sit.get(d.incident or "") or by_key.get(d.situation or "") or next(
                        (s for s in sits if d.situation and d.situation.split(":", 1)[-1] in {i.key for i in s.incidents}), None)
                    inc_rows = [r for r in active if es.incident_key(r) == d.incident] or [
                        r for _, _, r in spans if es.incident_key(r) == d.incident][:1]
                    parts.append(render_immediate(d, sit, inc_rows, reps[nxt] if nxt < len(reps) else None))
                    immediate_items[d.rule] += 1
                    immediate_log.append((t, d.rule, d.incident))
                deliveries.append(es.Delivery(t, "immediate", group[0].rule, group[0].situation, group[0].incident))
                lead_subject = parts[0][0]
                subject = lead_subject if len(parts) == 1 else f"{lead_subject} (+{len(parts) - 1} more in this message)"
                body = "<hr>".join(b for _, b in parts)
                (emails / f"{t.astimezone(MEL):%Y%m%d-%H%M}-{RULE_TAG[group[0].rule]}-{len(deliveries):04d}.html").write_text(_page(subject, body))
        else:
            inc_state = {i.key: (i.tier, s.key) for s in es.situations(active) for i in s.incidents}
        while nxt < len(reps) and reps[nxt] <= t:
            at = reps[nxt]
            sits_now = es.situations(active, exposure)
            cur = {s.key: {"level": s.level, "band": s.exposure.band, "tiers": s.tier_counts(), "incidents": {i.key for i in s.incidents},
                           "title": title(s)} for s in sits_now if s.level != es.MONITOR}
            prog, counts = {}, Counter()
            matched = set()
            for s in sits_now:
                if s.level == es.MONITOR:
                    continue
                pk = _match_prev(s, prev_rep)
                if pk is None:
                    prog[s.key] = "new"
                    counts["new"] += 1
                    continue
                matched.add(pk)
                p = prev_rep[pk]
                lr = {es.MONITOR: 0, es.SERIOUS: 1, es.CRITICAL: 2}
                if lr[s.level] > lr[p["level"]]:
                    prog[s.key], _ = f"escalated from {p['level']} to {s.level}", counts.update(["escalated"])
                elif lr[s.level] < lr[p["level"]]:
                    prog[s.key], _ = f"eased from {p['level']} to {s.level}", counts.update(["eased"])
                else:
                    added = len(cur[s.key]["incidents"] - p["incidents"])
                    gone = len(p["incidents"] - cur[s.key]["incidents"])
                    if added or gone:
                        prog[s.key] = f"{added} warning(s) added, {gone} ended"
                        counts["changed"] += 1
                    else:
                        prog[s.key] = "unchanged"
            ended = [prev_rep[k]["title"] for k in prev_rep if k not in matched]
            counts["ended"] = len(ended)
            prog["_ended"] = ended
            quiet = not any(v for k, v in counts.items())
            if at.astimezone(MEL).hour < 10 or not quiet:
                deliveries.append(es.Delivery(at, "sitrep", "SITREP"))
                subject, body = render_sitrep(at, sits_now, prog, dict(counts), quiet, pending)
                stem = f"{at.astimezone(MEL):%Y%m%d-%H%M}-SITREP"
                (emails / f"{stem}.html").write_text(_page(subject, body))
                with (emails / f"{stem}.records.jsonl").open("w") as att:
                    for row, sk, ch in pending:
                        rec = {**{k: v for k, v in es.parse_header_blocks(alert_email.fields_block(es.cowork_notice(row, ch), row))[0].items()},
                               **es.cowork_extra(sk, es.incident_key(row), ch, "sitrep")}
                        att.write(json.dumps(rec) + "\n")
                        cowork.write(json.dumps(rec) + "\n")
                        cowork_n += 1
                pending = []
            prev_rep = cur
            nxt += 1
        t += step
    cowork.close()

    delivered = json.loads(Path(args.delivered).read_text()) if args.delivered else {}
    existing = existing_emails(rows, start, end)
    checks = shadow_checks(rows, immediate_log, start, end)
    days = [(start + timedelta(days=i)).date().isoformat() for i in range((end - start).days)]
    per_day = {}
    for day in days:
        recon = Counter(tag for at, tag in existing if at.astimezone(MEL).date().isoformat() == day)
        actual = delivered.get(day)
        pr = Counter(d.kind for d in deliveries if d.at.astimezone(MEL).date().isoformat() == day)
        per_day[day] = {"existing_reconstructed": dict(recon), "existing_reconstructed_total": sum(recon.values()),
                        "existing_delivered_total": sum(actual.values()) if actual else None,
                        "proposed": dict(pr), "proposed_total": sum(pr.values()),
                        "situations_serious_or_critical": len(sits_per_day.get(day, ()))}
    blocks = [b for f in sorted(emails.glob("*.html")) for b in es.parse_header_blocks(f.read_text())]
    compat = {
        "header_blocks": len(blocks),
        "blocks_missing_required_fields": sum(1 for b in blocks if not all(k in b for k in es.COWORK_REQUIRED)),
        "records_in_attachments": cowork_n,
        "attachment_records_with_inline_block": sum(
            1 for line in (emails / "cowork.jsonl").read_text().splitlines()
            if any(b.get("Alert-ID") == json.loads(line).get("Alert-ID") and b.get("Change") == json.loads(line).get("Change") for b in blocks)),
    }
    metrics = {
        "window": [args.start, args.end],
        "cowork_compatibility": compat,
        "rows": len(rows),
        "rows_with_time": len(spans),
        "incidents": len(es.incidents([r for _, _, r in spans])),
        "largest_situation_incidents": largest,
        "per_day": per_day,
        "existing_reconstructed_total": sum(v["existing_reconstructed_total"] for v in per_day.values()),
        "existing_delivered_total": sum(v["existing_delivered_total"] or 0 for v in per_day.values()) if delivered else None,
        "proposed_total": sum(v["proposed_total"] for v in per_day.values()),
        "proposed_emails_by_kind": dict(Counter(d.kind for d in deliveries)),
        "immediate_items_by_rule": dict(immediate_items),
        "shadow_checks": checks,
        "exposure_reference": bool(exposure),
        "held_unconfirmed": len([k for k in policy.tier if k not in last_present]),
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(json.dumps(metrics, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
