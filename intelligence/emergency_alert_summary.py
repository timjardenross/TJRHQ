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

The written overview comes from the model router's public-data digest route
(core/security/public_digest_route.py); without it the digest is count-only.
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


def _verbatim_urgent_section(alerts: list[dict]) -> str:
    """HQ V1 Integration QA §7/§9: the hourly digest's LLM prose is asked
    not to invent facts, but is not required to preserve official
    headline/jurisdiction wording verbatim — a real paraphrasing risk for
    the safety-critical tiers specifically. Appends the raw, unedited
    official fields for every watch_and_act/emergency_warning alert
    regardless of what the summary prose says, so official wording always
    survives even if the LLM's paraphrase doesn't. No-op (empty string)
    when nothing urgent is active — the common case, so this never adds
    noise to a routine Advice-only digest."""
    urgent = [a for a in alerts if a["severity"] in _URGENT_TIERS]
    if not urgent:
        return ""
    rows = "".join(
        f"<li><strong>[{_esc(str(a['severity']).upper())}] {_esc(str(a['jurisdiction']))}</strong> — {_esc(str(a['headline']))}"
        + (f" ({_esc(str(a['location']))})" if a.get("location") else "")
        + (f" — issued {_esc(str(a['issued_at']))}" if a.get("issued_at") else "")
        + _source_links(a)
        + "</li>"
        for a in urgent
    )
    return f"<hr><p><strong>Official alert wording (verbatim):</strong></p><ul>{rows}</ul>"


def _source_links(alert: dict) -> str:
    official, record, _precision = alert_email.official_links(alert)
    links = [(official, "official source"), (record, "data record")]
    return "".join(f' · <a href="{_esc(url)}">{label}</a>' for url, label in links if url and url.startswith(("https://", "http://")))


def _bom_section(alerts: list[dict]) -> str:
    """Every current Bureau of Meteorology warning in its own words. BoM has no Advice / Watch and Act / Emergency
    Warning tier, so the urgent section above never holds one. Never part of the AI overview."""
    seen: dict[tuple, dict] = {}  # one warning listed for two states (NSW and ACT) is shown once, naming both
    for a in alerts:
        if str(a.get("source_key") or "").startswith("bom_"):
            key = (a.get("headline"), a.get("location"), a.get("issued_at"))
            entry = seen.setdefault(key, {**a, "states": []})
            entry["states"].append(str(a.get("jurisdiction") or ""))
    if not seen:
        return ""
    rows = "".join(
        f"<li><strong>{_esc(', '.join(sorted(set(a['states']))))}</strong> — {_esc(str(a.get('headline') or ''))}"
        + (f" ({_esc(str(a['location']))})" if a.get("location") else "")
        + (f" — issued {_esc(str(a['issued_at']))}" if a.get("issued_at") else "")
        + "</li>"
        for a in seen.values()
    )
    return ("<hr><p><strong>Bureau of Meteorology warnings (official wording).</strong> "
            '<a href="https://www.bom.gov.au/australia/warnings">Current warnings</a></p>' f"<ul>{rows}</ul>")


_DROPPED_SAMPLES_PER_REASON = 2
_BOM_SERIES = re.compile(r"BoM series ID[A-Z]\d{5}-[0-9T]+")


def _series_of(row: dict) -> str | None:
    found = _BOM_SERIES.search(row.get("description") or "")
    return found.group(0) if found else None


_PIPELINE_FRESH_FOR = 2 * 3600  # seconds: a source "reported" if its integrity row is newer than this


def _pipeline_check(rows: list[dict]) -> str:
    """"Pipeline check: 16 of 16 sources reported in the last 2 hours; saw 214 items, kept 52."
    The dead-man's-switch line: if the hub stopped running, this is where it shows."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fresh = 0
    for row in rows:
        try:
            checked = datetime.fromisoformat(str(row.get("checked_at")).replace("Z", "+00:00"))
            if (now - checked).total_seconds() <= _PIPELINE_FRESH_FOR:
                fresh += 1
        except (TypeError, ValueError):
            pass
    seen = sum(int(row.get("items_seen") or 0) for row in rows)
    kept = sum(int(row.get("accepted") or 0) for row in rows)
    verdict = "" if fresh == len(rows) else " <strong>Some sources have not reported: the hub may not be running.</strong>"
    return f"<strong>Pipeline check:</strong> {fresh} of {len(rows)} sources reported in the last 2 hours; saw {seen} items, kept {kept}.{verdict}"


def _dropped_section() -> str:
    """Feed health and what the hub is deliberately dropping, from the latest per-source drop
    ledger (emergency_alert_source_integrity, migration 0252). Verbatim counts and public feed
    titles, no LLM: so a reviewer can SEE what is excluded (e.g. WA Smoke Alerts, a new BOM
    product) instead of it only existing as a count inside a heartbeat. Always opens with a
    one-line pipeline check (how many sources reported recently, items seen / kept), so a quiet
    digest is distinguishable from a broken pipeline. Empty string only when the table is
    unavailable or empty; never raises."""
    try:
        rows = supabase_get(
            "emergency_alert_source_integrity?order=source_key.asc"
            "&select=source_key,checked_at,status,items_seen,accepted,excluded,invalid,unmapped,samples,warnings"
        )
    except Exception as exc:  # noqa: BLE001 - optional digest section; a read failure must never block the digest
        log.warning("[emergency-alert-summary] could not read source integrity (migration 0252 not applied?): %s", exc)
        return ""
    blocked = blocked_sources()
    rows = [row for row in rows or [] if row.get("source_key") not in blocked]  # a blocked source is not a broken pipeline
    items = []
    for row in rows:
        excluded, invalid, unmapped = row.get("excluded") or {}, row.get("invalid") or {}, row.get("unmapped") or {}
        warnings = row.get("warnings") or []
        if not (sum(excluded.values()) or sum(invalid.values()) or unmapped or warnings or row.get("status") == "failed"):
            continue
        samples = row.get("samples") or {}
        parts = []
        for label, counts, prefix in (("excluded", excluded, "excluded_"), ("invalid", invalid, "invalid_")):
            bits = []
            for reason, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
                shown = samples.get(f"{prefix}{reason}", [])[:_DROPPED_SAMPLES_PER_REASON]
                example = " (e.g. " + "; ".join(f"“{_esc(s)}”" for s in shown) + ")" if shown else ""
                bits.append(f"{_esc(reason)} {n}{example}")
            if bits:
                parts.append(f"{label}: " + ", ".join(bits))
        if unmapped:
            parts.append("unrecognised: " + ", ".join(f"{_esc(k)} {v}" for k, v in sorted(unmapped.items(), key=lambda kv: (-kv[1], kv[0]))[:3]))
        flags = "".join(f" <strong>{_esc(str(w))}</strong>" for w in warnings)
        failed = " <strong>FAILED</strong>" if row.get("status") == "failed" else ""
        items.append(
            f"<li><strong>{_esc(str(row['source_key']))}</strong>{failed}: saw {row.get('items_seen', 0)}, kept {row.get('accepted', 0)}"
            + ("; " + "; ".join(parts) if parts else "") + flags + "</li>"
        )
    if not rows:
        return ""
    return (
        "<hr><p><strong>Feed health and what the hub is dropping (latest run per source):</strong></p>"
        f"<p>{_pipeline_check(rows)}</p>"
        + (
            "<p>Counts are deliberate exclusions, not errors. Anything flagged STALE, FIELD DRIFT or FAILED needs a look.</p>"
            f"<ul>{''.join(items)}</ul>"
            if items
            else "<p>Nothing is being dropped and nothing is flagged.</p>"
        )
    )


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
    """Says what the written overview covers and what it does not, so it is never read as the whole picture."""
    covered = [a for a in alerts if a.get("source_key") in public_digest_route.SOURCES]
    left = [a for a in alerts if a.get("source_key") not in public_digest_route.SOURCES]
    names = ", ".join(sorted({str(a.get("source_key")) for a in covered}))
    sent = min(len(covered), public_digest_route.MAX_ALERTS)  # urgent tiers are sent first
    note = f"It covers only {sent} alert(s) from {_esc(names)}."
    if len(covered) > sent:
        note += f" {len(covered) - sent} further lower-priority alert(s) from those feeds are not in it."
    if any(a.get("source_key") == "nsw_rfs" for a in covered):
        note += " NSW data: © State of New South Wales (NSW Rural Fire Service), www.rfs.nsw.gov.au."
    if any(a.get("source_key") == "wa_dfes" for a in covered):
        note += (" WA data: © State of Western Australia acting through the Department of Fire and Emergency Services; "
                 "for current information go to www.emergency.wa.gov.au.")
    if any(a.get("source_key") == "sa_cfs" for a in covered):
        note += " SA data: Alert SA, © Government of South Australia, CC BY 4.0."
    if left:
        others = ", ".join(sorted({str(a.get("source_key")) for a in left}))
        note += f" It does not cover {len(left)} alert(s) from {_esc(others)}."
    return (f"<hr><p><strong>AI-written overview (Gemini). Not a national picture.</strong> {note} It says nothing about "
            "anywhere else, including sources not collected or not monitored. The official warnings take precedence.</p>")


def _deterministic_summary(alerts: list[dict]) -> str:
    """Count-only overview built from the alert rows with no model: totals by tier and by jurisdiction. The official wording of the urgent
    tiers is appended verbatim by ``_verbatim_urgent_section``; nothing here describes causes, effects or outlook."""
    from collections import Counter
    tiers = Counter(str(a.get("severity") or "unknown") for a in alerts)
    juris = Counter(str(a.get("jurisdiction") or "unknown") for a in alerts)
    order = ["emergency_warning", "watch_and_act", "advice", "unknown"]
    tier_txt = ", ".join(f"{tiers[t]} {t.replace('_', ' ')}" for t in order if tiers.get(t)) or "none"
    jur_txt = ", ".join(f"{k} {v}" for k, v in sorted(juris.items(), key=lambda kv: (-kv[1], kv[0]))[:12]) or "none"
    return (f"Count-only overview (no AI). {len(alerts)} active alert(s). By tier: {tier_txt}. "
            f"By jurisdiction: {jur_txt}. Urgent-tier alerts are listed below in the official wording.")


def _pieces(text: str, limit: int) -> list[str]:
    """The text in order, cut at paragraph or sentence ends into pieces no longer than limit."""
    pieces: list[str] = []
    for part in (p for p in re.split(r"(?<=[.!?])\s+|\n{2,}", text) if p.strip()):
        if pieces and len(pieces[-1]) + 1 + len(part) <= limit:
            pieces[-1] = f"{pieces[-1]} {part}"
        else:
            pieces.append(part)
    return pieces or [text]


def _govern_summary(summary_text: str, provider: str, alerts: list[dict]) -> tuple[str, str, bool]:
    """BRIEF_CLAIM_GATE_V1: off = unchanged (returns governed=False). Shadow = the LLM text is checked against the alert rows and the result
    is logged, the text is still used. Enforce = the LLM text is used only if it passes; otherwise the count-only overview replaces it."""
    try:
        from intelligence import claim_gate
        mode = claim_gate.gate_mode()
    except Exception:  # noqa: BLE001 - cannot read the flag: do not publish unchecked model text
        mode = "enforce"
    if mode == "off":
        return summary_text, provider, False
    try:
        from intelligence import claim_gate
        evidence = [{"id": "A0", "title": f"{len(alerts)} active alerts in total", "summary": "", "source": "Emergency Alert Hub"}]
        for i, a in enumerate(alerts[:200], 1):
            evidence.append({"id": f"A{i}", "title": str(a.get("headline") or ""), "summary": str(a.get("description") or "")[:600],
                             "source": f"{a.get('jurisdiction') or ''} {a.get('source_key') or ''}".strip(), "published_at": str(a.get("issued_at") or "")})
        # The gate refuses any single text over MAX_STR_LEN as "unsupported_fact" without checking a sentence of it, so a long
        # overview is checked in pieces.
        results = [claim_gate.validate_text(piece, evidence, field="executive_snapshot", mode=mode, context={"alert_count": len(alerts)})
                   for piece in _pieces(summary_text, claim_gate.MAX_STR_LEN)]
        passed, kinds = all(r.passed for r in results), sorted({f.kind for r in results for f in r.failures})
    except Exception as exc:  # noqa: BLE001 - fail closed
        passed, kinds = False, [f"gate_error:{type(exc).__name__}"]
    log.info("[claim-gate-surface] %s", json.dumps({"surface": "emergency_alert_summary", "mode": mode, "passed": passed, "failure_kinds": kinds,
                                                    "published": bool(passed or mode != "enforce")}))
    if mode == "enforce" and not passed:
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


def _ended_section(since: str | None, now, alerts: list[dict] = ()) -> str:
    """Emailed alerts whose source stopped listing them since the last digest (24 hours if none was sent). Only
    Emergency Warnings get their own [LIFTED] email, so this is where the rest are reported. Never raises."""
    since = since or (now - timedelta(days=1)).isoformat()
    try:
        rows = supabase_get(
            f"alerts?is_active=eq.false&emergency_email_lifted_at=gte.{quote(since)}&emergency_email_tier=neq.duplicate"
            f"&order=jurisdiction.asc,headline.asc&limit={_ENDED_LIMIT + 1}&select=jurisdiction,headline,source_key,emergency_email_lifted_at,description"
        )
    except Exception as exc:  # noqa: BLE001 - optional digest section; a read failure must never block the digest
        log.warning("[emergency-alert-summary] could not read ended alerts: %s", exc)
        return ""
    blocked = blocked_sources()  # a source no longer collected has told us nothing about its alerts
    live = {_series_of(a) for a in alerts} - {None}  # a reworded BoM update is the same warning, still listed
    rows = [r for r in rows or [] if r.get("emergency_email_lifted_at") and r.get("source_key") not in blocked
            and _series_of(r) not in live]
    if not rows:
        return ""
    items = "".join(f"<li>{_esc(str(r.get('jurisdiction') or ''))} — {_esc(str(r.get('headline') or ''))}</li>" for r in rows[:_ENDED_LIMIT])
    more = "<p>More are not shown here.</p>" if len(rows) > _ENDED_LIMIT else ""
    return (
        "<hr><p><strong>No longer listed by the source since the last digest.</strong> This is not an all-clear: "
        f"check the official source.</p><ul>{items}</ul>{more}"
    )


def _not_collected_section() -> str:
    """Says which sources are not collected, so a quiet digest is never read as an all-clear for them."""
    blocked = blocked_sources()
    missing = [f"<strong>Not monitored:</strong> {_esc(', '.join(_NOT_MONITORED))} (NT fire and emergency alerts)."]
    if blocked:
        missing.insert(0, f"<strong>Not collected:</strong> {_esc(', '.join(sorted(blocked)))}.")
    return (
        f"<p>{' '.join(missing)} This digest says nothing about their warnings and is not an all-clear for them: "
        "use the official warning services.</p>"
    )


def _attribution_section(alerts: list[dict]) -> str:
    """The credit lines publishers ask for, for the sources this digest shows."""
    keys = sorted({str(a.get("source_key")) for a in alerts} & set(alert_email.ATTRIBUTION))
    return "".join(f"<p><small>{_esc(alert_email.ATTRIBUTION[k])}</small></p>" for k in keys)


def run() -> dict:
    t0 = time.monotonic()
    try:
        alerts = supabase_get(
            "alerts?is_active=eq.true&order=jurisdiction.asc,alert_type.asc"
            "&select=id,jurisdiction,alert_type,severity,status,headline,location,description,issued_at,source_key,last_seen_at,expiry,canonical_url"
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
    result = _generate_summary(alerts)
    if result is not None:
        covered = [a for a in alerts if a.get("source_key") in public_digest_route.SOURCES]
        text, checked_by, _governed = _govern_summary(*result, covered)
        if checked_by != "deterministic":  # else the claim gate refused the text
            if _UNSAFE.search(text) or _PLACEHOLDER.search(text):
                log.warning("[emergency-alert-summary] model overview carried advice, all-clear or redacted wording; not used")
            else:
                ai_text, provider = text, checked_by
    subject = f"[DIGEST] Emergency Alert Hub - daily overview ({len(alerts)} active)"
    html = '<pre style="font-family:monospace;white-space:pre-wrap">Notice: DIGEST\nActive-Alerts: ' + str(len(alerts)) + "</pre>"
    html += _not_collected_section()
    if unverified:
        html += f"<p><strong>{_esc(unverified_text(unverified))}</strong></p>"
    html += f"<p>{_esc(_deterministic_summary(alerts))}</p>"
    if ai_text:
        html += _coverage_note(alerts)
        html += "<p>" + _esc(ai_text).replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>"
    html += _verbatim_urgent_section(alerts)
    html += _bom_section(alerts)
    html += _ended_section(last_sent_at, now, alerts)
    html += _dropped_section()
    html += _attribution_section(alerts)

    # BoM material is personal use only: while any BoM source is collected the digest has no second recipient.
    cc = _EMAIL_CC if {k for k in KNOWN_SOURCES if k.startswith("bom_")} <= blocked_sources() else None
    sent = send_email(to=_EMAIL_TO, subject=subject, html=html, cc=cc) if cc else send_email(to=_EMAIL_TO, subject=subject, html=html)
    now_iso = None
    if sent:
        from datetime import datetime, timezone
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            _set_state(fingerprint, now_iso)
        except Exception as exc:  # noqa: BLE001 - best-effort dedupe-state persistence, already logged as non-blocking (email already sent by this point)
            log.warning("[emergency-alert-summary] sent email but failed to persist state — may re-send next hour: %s", exc)

    detail = f"{len(alerts)} active alert(s), summary via {provider}, email {'sent' if sent else 'FAILED'}"
    record_heartbeat(_DOMAIN_KEY, status="ok" if sent else "failed", detail=detail if sent else None, error_message=None if sent else "email send failed", latency_ms=int((time.monotonic() - t0) * 1000))
    return {"changed": True, "count": len(alerts), "emailed": sent, "provider": provider}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run(), indent=2, default=str))
