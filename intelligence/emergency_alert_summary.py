"""Emergency Alert Hub — hourly LLM summary email (migration 0177).

Captain-directed 2026-08-27: "post the event cycle running each hour,
produce an email summary using an LLM". Checks hourly (scheduled from
intelligence/scheduler.py); only calls the LLM and sends an email when the
active-alert set actually changed since the last send — a cheap DB diff
(hash of id+severity+status per active alert) covers the common "nothing
changed" hour without spending an LLM call or an email.

Captain-directed 2026-08-29: still repeated hourly even after the 08-27
unknown-severity fix, because Advice-tier alerts (routine bushfire/flood
churn) flip status hourly too, so the fingerprint kept changing. Now: any
alert at watch_and_act/emergency_warning tier still emails immediately on
change (real urgency); if the whole active set is Advice/unknown only, hold
and send at most once per day (~8am AEST, _DIGEST_HOUR_UTC) instead.

The overview is count-only. With EMERGENCY_DIGEST_AI_OVERVIEW=1 a written one is asked of the model router's
public-data digest route (core/security/public_digest_route.py) and checked before use.
Email goes through core/notifications/resend_email.py, the same wrapper
intelligence/emergency_alerts.py uses.

Never raises — a summary failure must never break the alert ingestion job
it runs alongside.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import time
import urllib.request
from datetime import timedelta
from html import escape as _esc
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core" / "platform"))
import alert_email
import alert_silences
from heartbeat import _KEY, _URL, record_heartbeat, supabase_get

from core.notifications.resend_email import send_email
from core.security import public_digest_route
from intelligence import emergency_overview_check
from intelligence.alert_source_controls import (
    KNOWN_SOURCES,
    blocked_sources,
    current_alerts,
    unverified_text,
)

log = logging.getLogger("emergency-alert-summary")

_DOMAIN_KEY = "emergency_alert_hourly_summary"
_EMAIL_TO = os.environ.get("EMERGENCY_ALERT_EMAIL_TO", "timjardenross1986@gmail.com")
_EMAIL_CC = os.environ.get("EMERGENCY_ALERT_EMAIL_CC") or None
_URGENT_TIERS = {"emergency_warning", "watch_and_act"}
_DIGEST_HOUR_UTC = 22  # ~8am AEST
_NOT_MONITORED = ("nt_securent",)  # adapter returns nothing: the publisher refuses automated requests
# Wording the written overview must never carry: advice, instructions, all-clears or national statements.
_UNSAFE = re.compile(
    r"\b(evacuat\w*|leave (?:now|immediately|early)|(?:seek|take) shelter|you should|residents should|all[- ]clear|"
    r"nationally|nationwide|national(?:ly)? (?:picture|situation|stability)|across (?:the country|australia))\b", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"<[A-Z_]{3,}>")  # a redacted word: the text no longer says what the warning said

def _fingerprint(alerts: list[dict]) -> str:
    """Captain-flagged 2026-08-27: hourly emails were "primarily the same
    update" — reviewed the logs (every hour fired 'changed: True') against
    live data and found why: severity='unknown' alerts (WA/SA CAD-tier
    feeds with no warning-level data — see wa_dfes.py/sa_cfs.py) are ~65%
    of the active set and churn constantly (one flips active/inactive most
    hours) even when nothing genuinely newsworthy happened. Any single
    change anywhere in the full set was enough to trigger a full re-send.

    Fingerprint now excludes severity='unknown' alerts — real
    Advice/Watch and Act/Emergency Warning tier changes still trigger a
    fresh summary immediately; unknown-tier churn no longer does. Trade-
    off, deliberate: a brand-new unknown-severity incident (e.g. a fresh
    WA bushfire with no matching warning yet) won't trigger its own email
    on that basis alone — it's still visible on the live workbench, and
    still included in the email body whenever an advice+ change does fire
    one (the digest body uses the unfiltered alert list)."""
    material = [a for a in alerts if a["severity"] != "unknown"]
    parts = sorted(f"{a['id']}:{a['severity']}:{a['status']}" for a in material)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _get_state() -> dict:
    rows = supabase_get("emergency_alert_summary_state?id=eq.1&select=*")
    return rows[0] if rows else {"last_fingerprint": None, "last_sent_at": None}


def _set_state(fingerprint: str, sent_at: str) -> None:
    if not _URL or not _KEY:
        return
    body = json.dumps({"id": 1, "last_fingerprint": fingerprint, "last_sent_at": sent_at}).encode("utf-8")
    req = urllib.request.Request(
        f"{_URL.rstrip('/')}/rest/v1/emergency_alert_summary_state?on_conflict=id",
        data=body,
        method="POST",
        headers={
            "apikey": _KEY,
            "Authorization": f"Bearer {_KEY}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
    )
    with urllib.request.urlopen(req, timeout=15):  # nosec B310 - url is built from SUPABASE_URL env var (_URL), always https - reviewed 2026-09-12
        return


_URGENT_ORDER = {"emergency_warning": 0, "watch_and_act": 1}


def _verbatim_urgent_section(alerts: list[dict]) -> str:
    """Every Watch and Act and Emergency Warning in the publisher's own words, with location, issue time and source
    links. Never depends on the model or its checker. Empty when none is held."""
    urgent = sorted((a for a in alerts if a["severity"] in _URGENT_TIERS),
                    key=lambda a: (_URGENT_ORDER[a["severity"]], str(a.get("jurisdiction") or ""), str(a.get("headline") or "")))
    if not urgent:
        return ""
    rows = "".join(
        f"<li><strong>[{_esc(str(a['severity']).upper().replace('_', ' '))}] {_esc(str(a['jurisdiction']))}</strong> — {_esc(str(a['headline']))}"
        + (f"<br>{_esc(str(a['location']))}" if a.get("location") else "")
        + (f"<br>issued {_esc(str(a['issued_at']))}" if a.get("issued_at") else "")
        + _source_links(a)
        + "</li>"
        for a in urgent
    )
    return f"<h3>Urgent warnings — official wording ({len(urgent)})</h3><ul>{rows}</ul>"


def _source_links(alert: dict) -> str:
    official, record, _precision = alert_email.official_links(alert)
    links = [(official, "official source"), (record, "data record")]
    return "".join(f' · <a href="{_esc(url)}">{label}</a>' for url, label in links if url and url.startswith(("https://", "http://")))


_TIER_COLUMNS = (("emergency_warning", "Emergency"), ("watch_and_act", "Watch and Act"), ("advice", "Advice"), ("unknown", "No level"))


def _is_bom(alert: dict) -> bool:
    return str(alert.get("source_key") or "").startswith("bom_")


def _counts_section(alerts: list[dict]) -> str:
    """One row per jurisdiction and a national total. BoM warnings have no level and are their own column."""
    table: dict[str, dict[str, int]] = {}
    for a in alerts:
        row = table.setdefault(str(a.get("jurisdiction") or "unknown"), {})
        column = "bom" if _is_bom(a) else (a.get("severity") if a.get("severity") in dict(_TIER_COLUMNS) else "unknown")
        row[column] = row.get(column, 0) + 1
    if not table:
        return "<h3>Counts</h3><p>No current alerts are held. This is not an all-clear.</p>"
    columns = [*_TIER_COLUMNS, ("bom", "BoM")]

    def line(name: str, counts: dict) -> str:
        cells = "".join(f'<td style="text-align:right">{counts.get(key, 0)}</td>' for key, _label in columns)
        return f"<tr><td>{_esc(name)}</td>{cells}<td style=\"text-align:right\"><strong>{sum(counts.values())}</strong></td></tr>"

    national = {key: sum(row.get(key, 0) for row in table.values()) for key, _label in columns}
    head = "".join(f"<th>{label}</th>" for _key, label in columns)
    body = "".join(line(name, table[name]) for name in sorted(table))
    return (f'<h3>Counts</h3><table cellpadding="3" style="border-collapse:collapse"><tr><th></th>{head}<th>Total</th></tr>'
            f"{body}{line('National', national)}</table>")


def _bom_section(alerts: list[dict]) -> str:
    """Every current Bureau of Meteorology warning in its own words, grouped by state. Never part of the AI overview."""
    seen: dict[tuple, dict] = {}  # one warning listed for two states (NSW and ACT) is shown once, under both names
    for a in alerts:
        if _is_bom(a):
            entry = seen.setdefault((a.get("headline"), a.get("location"), a.get("issued_at")), {**a, "states": set()})
            entry["states"].add(str(a.get("jurisdiction") or ""))
    if not seen:
        return ""
    groups: dict[str, list[dict]] = {}
    for entry in seen.values():
        groups.setdefault(", ".join(sorted(entry["states"])), []).append(entry)
    blocks = []
    for state in sorted(groups):
        rows = "".join(
            f"<li>{_esc(str(a.get('headline') or ''))}"
            + (f"<br><small>{_esc(str(a['location']))}" + (f" — issued {_esc(str(a['issued_at']))}" if a.get("issued_at") else "")
               + "</small>" if a.get("location") else (f" — issued {_esc(str(a['issued_at']))}" if a.get("issued_at") else ""))
            + "</li>"
            for a in sorted(groups[state], key=lambda a: str(a.get("headline") or ""))
        )
        blocks.append(f"<p><strong>{_esc(state)}</strong></p><ul>{rows}</ul>")
    return (f"<h3>Bureau of Meteorology warnings — official wording ({len(seen)})</h3>"
            '<p><a href="https://www.bom.gov.au/australia/warnings">Current warnings at the Bureau</a></p>' + "".join(blocks))


_BOM_SERIES = re.compile(r"BoM series ID[A-Z]\d{5}-[0-9T]+")


def _series_of(row: dict) -> str | None:
    found = _BOM_SERIES.search(row.get("description") or "")
    return found.group(0) if found else None


_PIPELINE_FRESH_FOR = 2 * 3600  # seconds: a source "reported" if its integrity row is newer than this


def _feed_health_section() -> str:
    """Feed health by exception: sources that failed, stopped reporting, flagged a warning or sent unreadable items.
    The routine drop ledger stays in emergency_alert_source_integrity. Says so when it cannot be read; never raises."""
    from datetime import datetime, timezone

    try:
        rows = supabase_get("emergency_alert_source_integrity?order=source_key.asc"
                            "&select=source_key,checked_at,status,items_seen,accepted,invalid,warnings")
    except Exception as exc:  # noqa: BLE001 - a read failure must never block the digest
        log.warning("[emergency-alert-summary] could not read source integrity: %s", exc)
        rows = None
    blocked = blocked_sources()
    rows = [row for row in rows or [] if row.get("source_key") not in blocked]  # a blocked source is not a broken pipeline
    if not rows:
        return "<h3>Feed health</h3><p><strong>Could not be read: do not assume the feeds are working.</strong></p>"
    now, problems = datetime.now(timezone.utc), []
    for row in rows:
        found = []
        try:
            age = (now - datetime.fromisoformat(str(row.get("checked_at")).replace("Z", "+00:00"))).total_seconds()
        except (TypeError, ValueError):
            age = None
        if age is None or age > _PIPELINE_FRESH_FOR:
            found.append("has not reported in the last 2 hours")
        if row.get("status") == "failed":
            found.append("FAILED")
        unreadable = sum((row.get("invalid") or {}).values())
        if unreadable:
            found.append(f"{unreadable} unreadable item(s)")
        found += [str(w) for w in row.get("warnings") or []]
        if found:
            problems.append(f"<li><strong>{_esc(str(row['source_key']))}</strong>: {_esc('; '.join(found))}</li>")
    if not problems:
        return f"<h3>Feed health</h3><p>No faults across {len(rows)} sources.</p>"
    return (f"<h3>Feed health — {len(problems)} of {len(rows)} sources need attention</h3><ul>{''.join(problems)}</ul>")


def _generate_summary(alerts: list[dict]) -> tuple[str, str] | None:
    """Ask the model router's public-data digest route (core/security/public_digest_route.py). This process holds no
    provider key and has no other path to a model. None on any failure: the digest then goes out count-only."""
    permitted = [a for a in alerts if a.get("source_key") in public_digest_route.SOURCES]
    if not permitted:
        return None
    # urgent tiers first, so the route's size limit never drops them
    permitted.sort(key=lambda a: a.get("severity") not in _URGENT_TIERS)
    base = os.environ.get("MODEL_ROUTER_URL", "http://127.0.0.1:8891").rstrip("/")
    if urlsplit(base).hostname not in ("127.0.0.1", "localhost"):
        log.warning("[emergency-alert-summary] model router is not local; not sent")
        return None
    headers = {"Content-Type": "application/json"}
    if os.environ.get("MODEL_ROUTER_AUTH_TOKEN", "").strip():
        headers["Authorization"] = "Bearer " + os.environ["MODEL_ROUTER_AUTH_TOKEN"].strip()
    body = json.dumps({"ids": [str(a["id"]) for a in permitted[:public_digest_route.MAX_ALERTS]]}).encode("utf-8")
    try:
        request = urllib.request.Request(f"{base}/api/model/{public_digest_route.TASK}", data=body, headers=headers, method="POST")
        # the router's local safety checks take minutes on this host
        with urllib.request.urlopen(request, timeout=900) as resp:  # nosec B310 - local router only, checked above
            text = str(json.loads(resp.read()).get("response") or "").strip()
    except Exception as exc:  # noqa: BLE001 - every failure means a count-only digest
        log.warning("[emergency-alert-summary] digest model route failed: %s", exc)
        return None
    return (text, "gemini") if text else None


def _coverage_note(alerts: list[dict]) -> str:
    """One line: what the written overview covers and leaves out, so it is never read as the whole picture."""
    covered = [a for a in alerts if a.get("source_key") in public_digest_route.SOURCES]
    left = [a for a in alerts if a.get("source_key") not in public_digest_route.SOURCES]
    sent = min(len(covered), public_digest_route.MAX_ALERTS)  # urgent tiers are sent first
    names = ", ".join(sorted({str(a.get("jurisdiction") or a.get("source_key")) for a in covered}))
    note = f"AI-written (Gemini). Not a national picture. It covers only {sent} alert(s) from {_esc(names)}."
    if len(covered) > sent:
        note += f" {len(covered) - sent} further lower-priority alert(s) from those feeds are not in it."
    if left:
        kinds = sorted({"BoM" if _is_bom(a) else str(a.get("source_key")) for a in left})
        note += f" It does not cover {len(left)} alert(s) from {_esc(', '.join(kinds))}."
    return f"<p><small>{note} The official warnings take precedence.</small></p>"


def _deterministic_summary(alerts: list[dict]) -> str:
    """The overview without a model: counts only, nothing about causes, effects or outlook."""
    from collections import Counter

    tiers = Counter("bom" if _is_bom(a) else str(a.get("severity") or "unknown") for a in alerts)
    return (f"Count-only overview (no AI). {len(alerts)} current alert(s): {tiers.get('emergency_warning', 0)} Emergency Warning, "
            f"{tiers.get('watch_and_act', 0)} Watch and Act, {tiers.get('advice', 0)} Advice, {tiers.get('unknown', 0)} with no "
            f"warning level, {tiers.get('bom', 0)} Bureau of Meteorology.")


_MAX_OVERVIEW_WORDS = 180


def _govern_summary(summary_text: str, provider: str, alerts: list[dict]) -> tuple[str, str, bool]:
    """The whole model text is checked against the alert rows it was written from (emergency_overview_check), always,
    whatever the platform's claim-gate mode. Anything that fails, or a text over the word limit, is replaced by the
    count-only overview. The official warnings are separate sections and are never affected."""
    reasons = emergency_overview_check.failures(summary_text, alerts)
    if len(summary_text.split()) > _MAX_OVERVIEW_WORDS:
        reasons = [*reasons, "over_word_limit"]
    log.info("[claim-gate-surface] %s", json.dumps({"surface": "emergency_alert_summary", "mode": "enforce", "passed": not reasons,
                                                    "failure_kinds": reasons, "words": len(summary_text.split()),
                                                    "published": not reasons}))
    if reasons:
        return _deterministic_summary(alerts), "deterministic", True
    return summary_text, provider, True


def _exclude_silenced(alerts: list[dict]) -> list[dict]:
    """Drops any alert currently covered by an active alert_silences rule
    (migration 0205) before this hourly digest does anything else with the
    active set — fingerprinting, the urgent-tier check, the LLM prompt, and
    the verbatim official-wording section all only ever see what's left.
    A planned hazard-reduction burn silenced for a jurisdiction should stop
    showing up in the hourly email the same way it stops triggering its own
    per-alert emergency-warning email (emergency_alerts.py's
    _send_emergency_warning_emails) — otherwise "mute this" would still
    leave it narrated in the digest an hour later.

    Never raises: a silence-lookup failure degrades to "nothing silenced"
    rather than blocking a real hourly summary — same posture as
    emergency_alerts.py's own silence check."""
    try:
        active_silences = alert_silences.list_active_silences()
    except Exception as exc:  # noqa: BLE001 - a silence-lookup failure must never block the hourly digest; degrade to "no active silences"
        log.warning("[emergency-alert-summary] failed to read active silences (proceeding as if none): %s", exc)
        return alerts
    return [a for a in alerts if alert_silences.check_silence(a, active_silences) is None]


_ENDED_LIMIT = 50
_CHANGE_LIMIT = 25
# What the last digest that was sent showed, to compare with (runtime state, gitignored).
_SNAPSHOT = Path(__file__).resolve().parent.parent / "data" / "alert_state" / "digest_snapshot.json"


def _levelled(alert: dict) -> bool:
    """Changes are tracked for alerts with a warning level and BoM warnings; incidents with no level churn all day."""
    return _is_bom(alert) or alert.get("severity") in ("emergency_warning", "watch_and_act", "advice")


def _line(row: dict) -> str:
    level = "BoM" if _is_bom(row) else emergency_overview_check.LEVELS.get(str(row.get("severity")), "")
    return f"{_esc(str(row.get('jurisdiction') or ''))} — {_esc(str(row.get('headline') or ''))}" + (f" [{_esc(level)}]" if level else "")


def _listed(title: str, lines: list[str], note: str = "") -> str:
    if not lines:
        return ""
    more = f"<li>and {len(lines) - _CHANGE_LIMIT} more</li>" if len(lines) > _CHANGE_LIMIT else ""
    items = "".join(f"<li>{line}</li>" for line in lines[:_CHANGE_LIMIT])
    return f"<p><strong>{title} ({len(lines)})</strong>{note}</p><ul>{items}{more}</ul>"


def _snapshot_of(alerts: list[dict]) -> dict:
    return {str(a["id"]): {"severity": a.get("severity"), "jurisdiction": a.get("jurisdiction"), "headline": a.get("headline"),
                           "source_key": a.get("source_key"), "series": _series_of(a)} for a in alerts if _levelled(a)}


def _load_snapshot() -> dict | None:
    try:
        held = json.loads(_SNAPSHOT.read_text(encoding="utf-8"))
        return held if isinstance(held, dict) else None
    except (OSError, ValueError):
        return None


def _save_snapshot(alerts: list[dict]) -> None:
    try:
        _SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        temporary = _SNAPSHOT.with_suffix(".tmp")
        temporary.write_text(json.dumps(_snapshot_of(alerts)), encoding="utf-8")
        temporary.replace(_SNAPSHOT)
    except (OSError, TypeError, KeyError) as exc:
        log.warning("[emergency-alert-summary] could not keep the digest snapshot: %s", type(exc).__name__)


def _ended_rows(since: str) -> list[dict]:
    """Emailed alerts their source stopped listing since `since`."""
    rows = supabase_get(
        f"alerts?is_active=eq.false&emergency_email_lifted_at=gte.{quote(since)}&emergency_email_tier=neq.duplicate"
        f"&order=jurisdiction.asc,headline.asc&limit={_ENDED_LIMIT + 1}&select=jurisdiction,headline,source_key,emergency_email_lifted_at,description"
    )
    return [r for r in rows or [] if r.get("emergency_email_lifted_at")]


def _changes_section(since: str | None, now, alerts: list[dict]) -> str:
    """New, escalated, downgraded and ended warnings since the previous digest. An alert counts as ended only when its
    row says its source stopped listing it: one merely not seen (a failed or unreadable feed) is never reported ended.
    Never raises."""
    since = since or (now - timedelta(days=1)).isoformat()
    heading = "<h3>Changes since the previous digest</h3>"
    try:
        held = _load_snapshot()
        blocked = blocked_sources()
        live_series = {_series_of(a) for a in alerts} - {None}
        current = {str(a["id"]): a for a in alerts}
        new, up, down, reissued, unseen, note = [], [], [], [], 0, ""
        if held is None:
            note = "<p><small>Level changes are compared from the next digest.</small></p>"
            new = [a for a in alerts if _levelled(a) and str(a.get("first_seen_at") or "") > since]
            ended = _ended_rows(since)
        else:
            old_series = {r.get("series"): r for r in held.values() if r.get("series")}
            for key, a in current.items():
                before = held.get(key)
                if before is None:
                    series = _series_of(a)
                    if series in old_series:
                        if old_series[series].get("headline") != a.get("headline"):
                            reissued.append(a)
                    elif _levelled(a):
                        new.append(a)
                    continue
                was, is_now = alert_email.tier_rank(before.get("severity")), alert_email.tier_rank(a.get("severity"))
                if is_now != was:
                    (up if is_now > was else down).append(
                        f"{_line(a)} (was {_esc(emergency_overview_check.LEVELS.get(str(before.get('severity')), 'no level'))})")
            gone = [key for key in held if key not in current]
            ended = []
            if gone:
                rows = {str(r["id"]): r for r in supabase_get(
                    "alerts?id=in.(" + ",".join(quote(k, safe="-") for k in gone[:300]) + ")&select=id,is_active") or []}
                for key in gone:
                    row = rows.get(key)
                    if row is not None and row.get("is_active") is False:
                        ended.append(held[key])
                    else:
                        unseen += 1
        ended = [r for r in ended if r.get("source_key") not in blocked and (r.get("series") or _series_of(r)) not in live_series]
        new.sort(key=lambda a: (-alert_email.tier_rank(a.get("severity")), str(a.get("jurisdiction") or "")))
        body = (
            _listed("Escalated", up) + _listed("New", [_line(a) for a in new]) + _listed("Reissued by BoM", [_line(a) for a in reissued])
            + _listed("Downgraded", down)
            + _listed("No longer listed by the source", [_line(r) for r in ended], " — not an all-clear: check the official source")
        )
        if unseen:
            body += f"<p><small>{unseen} earlier warning(s) are not currently verified and are not reported as ended.</small></p>"
        return heading + (body or "<p>No warning-level changes found.</p>") + note
    except Exception as exc:  # noqa: BLE001 - this section must never block the digest
        log.warning("[emergency-alert-summary] could not work out changes: %s", type(exc).__name__)
        return heading + "<p><strong>Could not be worked out today. Do not read this as no change.</strong></p>"


def _not_collected_section() -> str:
    """Says which sources are not collected, so a quiet digest is never read as an all-clear for them."""
    blocked = blocked_sources()
    missing = [f"<strong>Not monitored:</strong> {_esc(', '.join(_NOT_MONITORED))} (NT fire and emergency alerts)."]
    if blocked:
        missing.insert(0, f"<strong>Not collected:</strong> {_esc(', '.join(sorted(blocked)))}.")
    return f"<p>{' '.join(missing)} Not an all-clear for them: use the official warning services.</p>"


def _attribution_section(alerts: list[dict]) -> str:
    """The credit lines publishers ask for, for the sources this digest shows."""
    keys = sorted({str(a.get("source_key")) for a in alerts} & set(alert_email.ATTRIBUTION))
    return "".join(f"<p><small>{_esc(alert_email.ATTRIBUTION[k])}</small></p>" for k in keys)


def run() -> dict:
    t0 = time.monotonic()
    try:
        alerts = supabase_get(
            "alerts?is_active=eq.true&order=jurisdiction.asc,alert_type.asc"
            "&select=id,jurisdiction,alert_type,severity,status,headline,location,description,issued_at,source_key,last_seen_at,first_seen_at,expiry,canonical_url"
        )
    except Exception as exc:  # noqa: BLE001 - top-level job boundary — already logged + heartbeat-recorded, surfaces error in the returned dict
        record_heartbeat(_DOMAIN_KEY, status="failed", error_message=str(exc)[:500])
        return {"error": str(exc)}

    # Never present as current: a source no longer collected (frozen rows), a passed expiry, or a row not seen recently.
    alerts, unverified = current_alerts(alerts)
    alerts = _exclude_silenced(alerts)

    fingerprint = _fingerprint(alerts)
    state = _get_state()

    # One digest a day (~8am AEST), sent even when nothing changed: urgent alerts
    # are emailed individually the moment they appear (intelligence/
    # emergency_alerts.py), so the digest no longer fires on every urgent change.
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    last_sent_at = state.get("last_sent_at")
    already_sent_today = bool(last_sent_at) and last_sent_at[:10] == now.date().isoformat()
    if now.hour < _DIGEST_HOUR_UTC or already_sent_today:
        record_heartbeat(
            _DOMAIN_KEY,
            status="ok",
            detail=f"{len(alerts)} active alert(s) - holding for the daily digest, no email sent",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )
        return {"changed": fingerprint != state.get("last_fingerprint"), "count": len(alerts), "emailed": False, "held_for_digest": True}

    # The count-only overview and official wording are always in the digest; the model text is an addition to them.
    ai_text, provider = "", "deterministic"
    try:
        # Off unless explicitly enabled: without it no alert goes to a model and the overview is count-only.
        result = _generate_summary(alerts) if os.environ.get("EMERGENCY_DIGEST_AI_OVERVIEW") == "1" else None
    except Exception as exc:  # noqa: BLE001 - the model path must never stop the digest or its official warnings
        log.warning("[emergency-alert-summary] overview not generated: %s", type(exc).__name__)
        result = None
    if result is not None:
        covered = [a for a in alerts if a.get("source_key") in public_digest_route.SOURCES]
        text, checked_by, _governed = _govern_summary(*result, covered)
        if checked_by != "deterministic":  # else the checker refused the text
            if _UNSAFE.search(text) or _PLACEHOLDER.search(text):
                log.warning("[emergency-alert-summary] model overview carried advice, all-clear or redacted wording; not used")
            else:
                ai_text, provider = text, checked_by
    subject = f"[DIGEST] Emergency Alert Hub - daily overview ({len(alerts)} active)"
    urgent_count = sum(a["severity"] in _URGENT_TIERS for a in alerts)
    html = ('<pre style="font-family:monospace;white-space:pre-wrap">Notice: DIGEST\nActive-Alerts: ' + str(len(alerts))
            + f"\nUrgent: {urgent_count}</pre>")
    # coverage limits that change how the rest is read stay at the top, in one line each
    html += _not_collected_section()
    if unverified:
        html += f"<p><strong>{_esc(unverified_text(unverified))}</strong></p>"
    html += _verbatim_urgent_section(alerts) or (
        "<h3>Urgent warnings</h3><p>No Watch and Act or Emergency Warning is held from monitored feeds. This is not an all-clear.</p>")
    html += "<h3>Overview</h3>"
    if ai_text:
        html += "<p>" + _esc(ai_text).replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>" + _coverage_note(alerts)
    else:
        html += f"<p>{_esc(_deterministic_summary(alerts))}</p>"
    html += _counts_section(alerts)
    html += _bom_section(alerts)
    html += _changes_section(last_sent_at, now, alerts)
    html += _feed_health_section()
    html += "<hr>" + _attribution_section(alerts)

    # BoM material is personal use only: while any BoM source is collected the digest has no second recipient.
    cc = _EMAIL_CC if {k for k in KNOWN_SOURCES if k.startswith("bom_")} <= blocked_sources() else None
    sent = send_email(to=_EMAIL_TO, subject=subject, html=html, cc=cc) if cc else send_email(to=_EMAIL_TO, subject=subject, html=html)
    now_iso = None
    if sent:
        from datetime import datetime, timezone
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            _save_snapshot(alerts)
            _set_state(fingerprint, now_iso)
        except Exception as exc:  # noqa: BLE001 - best-effort dedupe-state persistence, already logged as non-blocking (email already sent by this point)
            log.warning("[emergency-alert-summary] sent email but failed to persist state — may re-send next hour: %s", exc)

    detail = f"{len(alerts)} active alert(s), summary via {provider}, email {'sent' if sent else 'FAILED'}"
    record_heartbeat(_DOMAIN_KEY, status="ok" if sent else "failed", detail=detail if sent else None, error_message=None if sent else "email send failed", latency_ms=int((time.monotonic() - t0) * 1000))
    return {"changed": True, "count": len(alerts), "emailed": sent, "provider": provider}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run(), indent=2, default=str))
