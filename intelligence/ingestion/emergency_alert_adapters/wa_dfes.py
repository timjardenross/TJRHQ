"""DFES — Emergency WA Warnings & Incidents (real public RSS, found 2026-08-26).

Supersedes the earlier scrape-tier placeholder: the retired DFES-055 point
dataset was a red herring (that's a *GIS/data.wa.gov.au* dataset, not
DFES's own consumer-facing feed). DFES publishes its own public RSS
directly, confirmed live 2026-08-26:
  - Warnings (all regions): https://api.emergency.wa.gov.au/v1/rss/warnings
  - Incidents (all regions): https://api.emergency.wa.gov.au/v1/rss/incidents
Both are real RSS 2.0 with dfes:/geo:/georss: namespaced extensions
(region, incidentNumber, publicationTime, lat/long). DFES's own FAQ notes
these feeds should supplement, not replace, primary warning channels.

Title vocabulary (confirmed live against real items):
  - warnings feed: "<AlertType> <Level> <status text> - <location>", e.g.
    "Bushfire Advice STAY INFORMED - DAMPIER PENINSULA". Level is one of
    Advice / Watch and Act / Emergency Warning (WA's AWS vocabulary) or
    General Warning (non-fire hazards, e.g. Hazmat — excluded, see below).
  - incidents feed: "<Type> (<LOCATION>, ..., CAD-ID: <n>)", e.g.
    "Bushfire (ROEBUCK, SHIRE OF BROOME, KIMBERLEY, CAD-ID: 810137)".

Captain-directed exclusions (2026-08-26, same categories dropped platform-
wide): "Burn Off" (= Hazard Reduction, planned) and "Hazmat"/"Facility or
Park Closure" (= Hazardous Materials / Other) are dropped here too, using
these feeds' own type vocabulary — not re-derived heuristically.
"""

from __future__ import annotations

import fcntl
import json
import logging
import re
import time
from pathlib import Path

import defusedxml.ElementTree as ET  # nosec B314 - defused parser, safe against XXE/entity-expansion on external feed XML

from .base import (
    CanonicalAlert,
    DropLedger,
    convert_items,
    http_get,
    parse_rfc822_datetime,
    require_rss_channel,
)

log = logging.getLogger(__name__)

_WARNINGS_URL = "https://api.emergency.wa.gov.au/v1/rss/warnings"
_INCIDENTS_URL = "https://api.emergency.wa.gov.au/v1/rss/incidents"
# Emergency WA Terms of Use (https://www.emergency.wa.gov.au/about, read 2026-11-30): automated access only through the
# designated RSS / CAP-AU / SLIP feeds, one request per feed per five minutes; every other API or endpoint is prohibited.
_MIN_INTERVAL_S = 300
_last: dict[str, tuple[float, bytes | None]] = {}  # url -> (monotonic time of the attempt, body or None if it failed)
# Attempt times, shared by every process and kept over restarts (runtime state, gitignored).
_ATTEMPTS = Path(__file__).resolve().parents[3] / "data" / "alert_state" / "wa_feed_attempts.json"


def _claim_attempt(url: str) -> None:
    """Record that a request is about to be made, or raise because one was made within the last five minutes. Raises
    too when the record cannot be written: no record, no request."""
    _ATTEMPTS.parent.mkdir(parents=True, exist_ok=True)
    with open(_ATTEMPTS, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)  # released when the file closes
        handle.seek(0)
        try:
            attempts = {str(k): float(v) for k, v in json.loads(handle.read() or "{}").items()}
        except (ValueError, AttributeError, TypeError):
            attempts = {url: time.time()}  # unreadable record: assume just asked, and rewrite it
            handle.seek(0)
            handle.truncate()
            handle.write(json.dumps(attempts))
        now = time.time()
        last = attempts.get(url, 0.0)
        if now - last < _MIN_INTERVAL_S:  # including a time in the future (the clock went back): not permission to ask
            if last > now:  # hold for five minutes from now, not until the clock catches up
                attempts[url] = now
                handle.seek(0)
                handle.truncate()
                handle.write(json.dumps(attempts))
                handle.flush()
            raise RuntimeError("Emergency WA feed not requested: one request per feed per five minutes")
        attempts[url] = now
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps(attempts))


def _get(url: str) -> bytes:
    """http_get, at most one attempt per feed per five minutes, successful or not. A failure stays a failure: it is
    never answered from an older copy or as an empty feed."""
    held = _last.get(url)
    if held and time.monotonic() - held[0] < _MIN_INTERVAL_S:
        if held[1] is None:
            raise RuntimeError("Emergency WA feed failed on the last attempt, less than five minutes ago")
        return held[1]
    _claim_attempt(url)
    _last[url] = (time.monotonic(), None)
    raw = http_get(url)
    _last[url] = (time.monotonic(), raw)
    return raw

_DFES_NS = "{https://emergency.wa.gov.au/xmlns/dfes}"
_GEO_NS = "{https://www.w3.org/2003/01/geo/wgs84_pos#}"

_EXCLUDED_TYPE_KEYWORDS = ("BURN OFF", "HAZMAT", "FACILITY OR PARK CLOSURE", "PARK CLOSURE")

# keyword -> drop-ledger reason, same order as _EXCLUDED_TYPE_KEYWORDS ("Burn
# Off" is DFES's word for a Hazard Reduction burn; both park-closure phrasings
# are one reason). First match wins, so each dropped item is counted once.
_EXCLUDED_REASONS = (
    ("BURN OFF", "hazard_reduction"),
    ("HAZMAT", "hazmat"),
    ("FACILITY OR PARK CLOSURE", "park_closure"),
    ("PARK CLOSURE", "park_closure"),
)


def _excluded_reason(text_upper: str) -> str | None:
    return next((reason for kw, reason in _EXCLUDED_REASONS if kw in text_upper), None)

_SEVERITY_MAP = {
    "emergency warning": "emergency_warning",
    "watch and act": "watch_and_act",
    "advice": "advice",
}

_TAG_RE = re.compile(r"<[^>]+>")

SOURCE_INFO = {
    "source_key": "wa_dfes",
    "jurisdiction": "WA",
    "feed_urls": [_WARNINGS_URL, _INCIDENTS_URL],
    "format": "RSS 2.0 (dfes:/geo:/georss: extensions); the two designated Emergency WA feeds",
    "fixture_dir": "tests/fixtures/emergency_alerts/wa_dfes",
    "severity_field": "warnings: phrase in the item title; incidents: none of its own, enriched from a warning sharing the CAD incident number",
    "severity_map": _SEVERITY_MAP,
    "alert_type_rule": "warnings: BUSHFIRE / STORM / CYCLONE / FLOOD / HEATWAVE in the title (first match, Heatwave added 2026-11-06), anything else dropped; incidents: 'bushfire' only.",
    "exclusions": [
        {"reason": "excluded_hazard_reduction", "field": "title type (warnings and incidents)", "match": "contains 'BURN OFF'", "decided": "Captain-directed 2026-08-26 (Burn Off = Hazard Reduction)"},
        {"reason": "excluded_hazmat", "field": "title type (warnings and incidents)", "match": "contains 'HAZMAT'", "decided": "Captain-directed 2026-08-26"},
        {"reason": "excluded_park_closure", "field": "title type (warnings and incidents)", "match": "contains 'FACILITY OR PARK CLOSURE' or 'PARK CLOSURE'", "decided": "Captain-directed 2026-08-26"},
        {"reason": "excluded_other_type", "field": "warnings title", "match": "none of BUSHFIRE / STORM / CYCLONE / FLOOD / HEATWAVE (e.g. Smoke Alert)", "decided": "Captain-directed 2026-08-26 (platform-wide 'Other' exclusion)"},
        {"reason": "excluded_not_bushfire", "field": "incidents title type", "match": "does not contain 'BUSHFIRE' (e.g. Structure Fire, Vehicle Fire)", "decided": "Captain-directed 2026-08-26 (widened to bushfire only)"},
    ],
    "invalid_reasons": [],
    "stale_after_hours": 48,
    "expected_fields": ['updated_at_src', 'canonical_url', 'issued_at'],
    "known_gaps": [
        "The RSS carries no CAP data or incident status; issue time is the item's publication time. The DFES JSON API is not a designated feed and is not called (terms read 2026-11-30). The designated CAP-AU feed (/v1/capau) is not read yet. CC BY-ND 4.0: wording is shown unaltered, with attribution.",
        "Warning types outside bushfire / storm / cyclone / flood / heatwave are dropped by design, which includes real public Smoke Alert warnings (seen live 2026-11-06; Captain chose to keep dropping them while ingesting Heatwave Advice). Recorded as excluded_other_type, not as unmapped.",
        "Incidents carry no warning level; severity is only known when the CAD-ID also appears as dfes:incidentNumber on a warning.",
        "A warning title with no recognised level phrase is kept at severity 'unknown' and counted as unmapped_<label>.",
    ],
    "last_verified": "2026-11-30",
}


def _strip_html(text: str | None) -> str | None:
    if not text:
        return None
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", text)).strip() or None


def _rss_items(xml_bytes: bytes, source: str = "wa_dfes", guard: bool = False) -> list[ET.Element]:
    root = ET.fromstring(xml_bytes)
    require_rss_channel(root, source, guard)
    return root.findall(".//item")


def _geo(item: ET.Element) -> tuple[float | None, float | None]:
    lat_el = item.find(f"{_GEO_NS}lat")
    lon_el = item.find(f"{_GEO_NS}long")
    try:
        lat = float(lat_el.text) if lat_el is not None and lat_el.text else None
        lon = float(lon_el.text) if lon_el is not None and lon_el.text else None
    except ValueError:
        lat = lon = None
    return lat, lon


def parse_warnings(raw: bytes, ledger: DropLedger | None = None) -> tuple[list[CanonicalAlert], dict[str, str]]:
    """Pure parse of the warnings RSS. Returns (alerts, incident_number_to_severity)
    — the second is used by parse_incidents to enrich CAD incidents whose
    dfes:incidentNumber matches a warning already issued for the same real
    event (confirmed live 2026-08-26: WA's incidents feed has no severity
    field of its own, but some CAD-IDs do appear in the warnings feed's own
    dfes:incidentNumber, e.g. 812369/812893) — real cross-reference via a
    shared ID both feeds already carry, not an inferred value. Passing a
    ledger records every skipped item and makes one malformed item count as
    invalid_unparseable_item instead of failing the parse."""
    guard = ledger is not None
    ledger = ledger if ledger is not None else DropLedger()
    incident_severity: dict[str, str] = {}
    out = convert_items(_rss_items(raw, "wa_dfes warnings", guard), lambda item: _warning_to_alert(item, incident_severity, ledger), ledger, guard)
    return out, incident_severity


def _warning_to_alert(item: ET.Element, incident_severity: dict[str, str], ledger: DropLedger) -> CanonicalAlert | None:
    title_el = item.find("title")
    title = title_el.text.strip() if title_el is not None and title_el.text else "—"
    title_upper = title.upper()
    pubdate_for_clock = item.find("pubDate")
    ledger.observe(parse_rfc822_datetime(pubdate_for_clock.text.strip() if pubdate_for_clock is not None and pubdate_for_clock.text else None))

    reason = _excluded_reason(title_upper)
    if reason:
        ledger.exclude(reason, sample=title)
        return None

    severity = "unknown"
    for phrase, mapped in _SEVERITY_MAP.items():
        if phrase.upper() in title_upper:
            severity = mapped
            break

    alert_type = "bushfire" if "BUSHFIRE" in title_upper else (
        "storm" if "STORM" in title_upper else (
            "cyclone" if "CYCLONE" in title_upper else (
                "flood" if "FLOOD" in title_upper else (
                    "heatwave" if "HEATWAVE" in title_upper else "other"
                )
            )
        )
    )
    if alert_type == "other":
        # Not one of the categories this hub wants (matches the
        # platform-wide "Other" exclusion) — genuinely unclassifiable
        # warning type, not worth a guess. (Live 2026-11: Smoke Alert warnings
        # land here. Heatwave Advice no longer does: Captain-approved
        # 2026-11-06, ingested as 'heatwave'.)
        ledger.exclude("other_type", sample=title)
        return None

    if severity == "unknown":
        ledger.unmapped(title.split(" - ")[0])

    guid_el = item.find("guid")
    link_el = item.find("link")
    pubdate_el = item.find("pubDate")
    region_el = item.find(f"{_DFES_NS}region")
    incident_no_el = item.find(f"{_DFES_NS}incidentNumber")
    desc_el = item.find("description")
    lat, lon = _geo(item)

    location = region_el.text.strip() if region_el is not None and region_el.text else None

    if incident_no_el is not None and incident_no_el.text:
        incident_severity[incident_no_el.text.strip()] = severity

    return CanonicalAlert(
        source_key="wa_dfes",
        jurisdiction="WA",
        headline=title,
        event_key=(guid_el.text.strip() if guid_el is not None and guid_el.text else title),
        alert_type=alert_type,
        severity=severity,
        description=_strip_html(desc_el.text if desc_el is not None else None),
        location=location,
        issued_at=parse_rfc822_datetime(pubdate_el.text.strip() if pubdate_el is not None and pubdate_el.text else None),
        updated_at_src=parse_rfc822_datetime(pubdate_el.text.strip() if pubdate_el is not None and pubdate_el.text else None),
        canonical_url=link_el.text.strip() if link_el is not None and link_el.text else None,
        raw_text=_strip_html(desc_el.text if desc_el is not None else None),
        latitude=lat,
        longitude=lon,
    )


_INCIDENT_TITLE_RE = re.compile(r"^(?P<type>[^(]+?)\s*\((?P<rest>.*)\)$")


def parse_incidents(raw: bytes, incident_severity: dict[str, str], ledger: DropLedger | None = None) -> list[CanonicalAlert]:
    """Pure parse of the incidents RSS (bushfire CAD incidents only)."""
    guard = ledger is not None
    ledger = ledger if ledger is not None else DropLedger()
    return convert_items(_rss_items(raw, "wa_dfes incidents", guard), lambda item: _incident_to_alert(item, incident_severity, ledger), ledger, guard)


def _incident_to_alert(item: ET.Element, incident_severity: dict[str, str], ledger: DropLedger) -> CanonicalAlert | None:
    title_el = item.find("title")
    title = title_el.text.strip() if title_el is not None and title_el.text else "—"

    m = _INCIDENT_TITLE_RE.match(title)
    incident_type = (m.group("type").strip() if m else "").upper()
    pubdate_for_clock = item.find("pubDate")
    ledger.observe(parse_rfc822_datetime(pubdate_for_clock.text.strip() if pubdate_for_clock is not None and pubdate_for_clock.text else None))

    reason = _excluded_reason(incident_type)
    if reason:
        ledger.exclude(reason, sample=title)
        return None

    # region/incidentNumber/publicationTime are embedded as raw
    # (non-namespaced) tags inside the <description> CDATA on this
    # feed, not real sibling XML elements (confirmed live 2026-08-26 —
    # unlike the warnings feed's real dfes:region sibling) — extracted
    # from the title's own "(LOCATION, ..., CAD-ID: n)" tail instead,
    # which is real structured text either way.
    location = re.sub(r",?\s*CAD-ID:\s*\d+\s*$", "", m.group("rest")).strip() if m else None
    cad_id_match = re.search(r"CAD-ID:\s*(\d+)", title)
    cad_id = cad_id_match.group(1) if cad_id_match else None

    # Captain-directed exclusion, widened 2026-08-26 to also drop
    # Structure Fire — kept: bushfire only.
    if "BUSHFIRE" in incident_type:
        alert_type = "bushfire"
    else:
        ledger.exclude("not_bushfire", sample=title)
        return None

    guid_el = item.find("guid")
    link_el = item.find("link")
    pubdate_el = item.find("pubDate")
    lat, lon = _geo(item)

    return CanonicalAlert(
        source_key="wa_dfes",
        jurisdiction="WA",
        headline=title,
        event_key=(guid_el.text.strip() if guid_el is not None and guid_el.text else title),
        alert_type=alert_type,
        # incidents feed has no warning-level field of its own (same
        # caveat as vic_emergency.py/act_esa.py) — enriched from the
        # matching warning's real severity when this CAD-ID also has an
        # active warning (see parse_warnings' incident_severity map).
        severity=incident_severity.get(cad_id, "unknown") if cad_id else "unknown",
        description=None,
        location=location,
        issued_at=parse_rfc822_datetime(pubdate_el.text.strip() if pubdate_el is not None and pubdate_el.text else None),
        updated_at_src=parse_rfc822_datetime(pubdate_el.text.strip() if pubdate_el is not None and pubdate_el.text else None),
        canonical_url=link_el.text.strip() if link_el is not None and link_el.text else None,
        raw_text=None,
        latitude=lat,
        longitude=lon,
    )


def parse(warnings_raw: bytes, incidents_raw: bytes, ledger: DropLedger | None = None) -> list[CanonicalAlert]:
    warnings, incident_severity = parse_warnings(warnings_raw, ledger)
    return warnings + parse_incidents(incidents_raw, incident_severity, ledger)


def fetch() -> list[CanonicalAlert]:
    warnings, incident_severity = parse_warnings(_get(_WARNINGS_URL))
    return warnings + parse_incidents(_get(_INCIDENTS_URL), incident_severity)


def fetch_with_ledger() -> tuple[list[CanonicalAlert], DropLedger]:
    """fetch() plus an account of every item skipped across both feeds, and why."""
    ledger = DropLedger()
    warnings, incident_severity = parse_warnings(_get(_WARNINGS_URL), ledger)
    return warnings + parse_incidents(_get(_INCIDENTS_URL), incident_severity, ledger), ledger
