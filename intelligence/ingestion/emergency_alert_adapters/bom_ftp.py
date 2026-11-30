"""Bureau of Meteorology warnings from the Bureau's anonymous FTP service (CAP-AU files).

ftp://ftp.bom.gov.au/anon/gen/fwo/ is the free service the Bureau publishes for downloading its products
(https://www.bom.gov.au/catalogue/anon-ftp.shtml; personal use, not to be supplied to others or used commercially).
It replaces the website RSS reader (bom_warnings.py): the website refuses automated requests and is not used here.

Each current warning product with a CAP version is one `ID<state letter><nnnnn>.cap.xml` file. Measured 2026-11-30:
31 CAP files, and every unexpired warning product (AMOC type W) had one. Plain FTP carries no transport integrity.

BoM has no Advice / Watch and Act / Emergency Warning tier, so severity stays 'unknown'; its CAP severity is a
different scale, kept verbatim in cap_severity and never mapped.
"""

from __future__ import annotations

import ftplib  # nosec B402 - the publisher's public anonymous FTP service; no credential or private data is sent
import json
import logging
import re
import time
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import defusedxml.ElementTree as ET  # nosec B314 - defused parser on external XML

from .base import CanonicalAlert, DropLedger, convert_items, stable_event_key
from .bom_warnings import _EXCLUDED_REASONS, _TYPE_KEYWORDS

log = logging.getLogger(__name__)

_HOST = "ftp.bom.gov.au"
_DIR = "anon/gen/fwo"
_CAP = "{urn:oasis:names:tc:emergency:cap:1.2}"
_CAP_FILE = re.compile(r"^ID[DNQSTVW]\d{5}\.cap\.xml$")
_ANY_PRODUCT = re.compile(r"^ID[DNQSTVW]\d{5}\.amoc\.xml$")
_MAX_BYTES = 1_000_000
_MAX_FILES = 500
_TTL_S = 120  # one download is shared by the eight state adapters in a run
_WARNINGS_PAGE = "https://www.bom.gov.au/australia/warnings"
_LETTER_STATE = {"D": "NT", "N": "NSW", "Q": "QLD", "S": "SA", "T": "TAS", "V": "VIC", "W": "WA"}
_STATES = ("NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA", "ACT")
_ACT = re.compile(r"Australian Capital Territory|\bACT\b|AU-ACT|^ACT_")

_cache: tuple[float, dict[str, bytes]] | None = None


def _download() -> dict[str, bytes]:
    """{file name: bytes} for every CAP warning file. Raises unless the whole set was read."""
    with ftplib.FTP(_HOST, timeout=30) as ftp:  # nosec B321 - see module docstring
        ftp.login()
        ftp.cwd(_DIR)
        names = ftp.nlst()
        if not any(_ANY_PRODUCT.match(n) for n in names):
            raise RuntimeError("BoM FTP listing holds no products: not a quiet day, a broken feed")
        wanted = sorted(n for n in names if _CAP_FILE.match(n))
        if len(wanted) > _MAX_FILES:
            raise RuntimeError(f"BoM FTP listing holds {len(wanted)} CAP files, more than expected")
        files: dict[str, bytes] = {}
        for name in wanted:
            buffer = BytesIO()

            def keep(chunk: bytes, buffer: BytesIO = buffer) -> None:
                if buffer.tell() + len(chunk) > _MAX_BYTES:
                    raise RuntimeError("BoM CAP file larger than expected")
                buffer.write(chunk)

            ftp.retrbinary(f"RETR {name}", keep)
            files[name] = buffer.getvalue()
    return files


def _files() -> dict[str, bytes]:
    global _cache
    if _cache is None or time.monotonic() - _cache[0] > _TTL_S:
        _cache = (time.monotonic(), _download())
    return _cache[1]


# Series per product, kept over restarts (runtime state, gitignored). BoM's references often name only the previous
# message, so the first reference does not identify a warning; what was seen last does.
_SERIES_FILE = Path(__file__).resolve().parents[3] / "data" / "alert_state" / "bom_series.json"
_KEEP_SEEN = 40


def _series_start(product: str, msg_type: str, references: str, sent: str) -> str:
    """The start of this warning's series. A message is the same series as the stored one when it is one already seen,
    or an Update that references one already seen; anything else starts a new series (so an unrecognised link means one
    more email, never a missed one)."""
    referenced = {parts[2] for parts in (r.split(",") for r in references.split()) if len(parts) == 3}
    try:
        held = json.loads(_SERIES_FILE.read_text(encoding="utf-8"))
        if not isinstance(held, dict):
            held = {}
    except (OSError, ValueError):
        held = {}
    entry = held.get(product)
    seen = {*entry["seen"], entry["start"]} if entry else set()  # the start is known however long the history gets
    if entry and (sent in seen or (msg_type == "Update" and referenced & seen)):
        if sent in seen:
            return entry["start"]
        entry["seen"] = [*entry["seen"], sent][-_KEEP_SEEN:]
    else:
        entry = held[product] = {"start": sent, "seen": [sent]}
    try:
        _SERIES_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = _SERIES_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(held), encoding="utf-8")
        temporary.replace(_SERIES_FILE)
    except OSError as exc:
        log.warning("[bom_ftp] could not record warning series (%s): an update may be emailed again", type(exc).__name__)
    return entry["start"]


def _series(product: str, chain_start: str) -> str:
    """One warning generation: the same file listed for two states, and its updates, share it; a later warning that
    reuses the product code does not."""
    return f"BoM series {product}-{re.sub(r'[^0-9T]', '', chain_start)}"


def _to_alert(item: tuple[str, bytes], jurisdiction: str, ledger: DropLedger, now: datetime) -> CanonicalAlert | None:
    name, raw = item
    root = ET.fromstring(raw)
    infos = root.findall(f"{_CAP}info")
    if root.tag != f"{_CAP}alert" or not infos:
        raise ValueError(f"{name} is not a CAP alert")

    def text(element, tag: str) -> str:
        return " ".join((element.findtext(f"{_CAP}{tag}") or "").split())

    areas = list(dict.fromkeys(text(area, "areaDesc") for info in infos for area in info.findall(f"{_CAP}area")))
    codes = [(v.findtext(f"{_CAP}value") or "") for info in infos for v in info.iter(f"{_CAP}geocode")]
    first = infos[0]
    headline = text(first, "headline")
    if not headline:
        raise ValueError(f"{name} has no headline")
    upper = headline.upper()
    sent = text(root, "sent")
    if sent:
        ledger.observe(datetime.fromisoformat(sent))
    if text(root, "status") != "Actual":
        ledger.exclude("not_actual", sample=headline)
        return None
    if text(root, "msgType") == "Cancel":
        ledger.exclude("cancelled", sample=headline)
        return None
    expires = max((text(i, "expires") for i in infos if text(i, "expires")), default="")
    if expires and datetime.fromisoformat(expires) <= now:
        ledger.exclude("expired", sample=headline)
        return None
    reason = next((r for kw, r in _EXCLUDED_REASONS if kw in upper), None)
    if reason is None and ("COASTAL WATERS" in upper or any("_MW" in c for c in codes)):
        reason = "marine"
    if reason:
        ledger.exclude(reason, sample=headline)
        return None
    alert_type = next((v for kw, v in _TYPE_KEYWORDS if kw in upper), None)
    if alert_type is None:
        ledger.exclude("unmatched_product", sample=headline)
        ledger.unmapped(f"product {headline.split(' for ')[0][:60]}")
        return None
    product = name.split(".")[0]
    chain_start = _series_start(product, text(root, "msgType"), text(root, "references"), sent)
    # in the description: it is how one warning listed by two states is emailed once (emergency_alerts)
    body = "\n".join(t for t in (text(first, "description"), text(first, "instruction"), _series(product, chain_start)) if t)
    return CanonicalAlert(
        source_key=f"bom_{jurisdiction.lower()}",
        jurisdiction=jurisdiction,
        headline=headline,
        # The chain start (first referenced message, else this one) separates a later warning with the same wording
        # from an update of this one; without it the stored row would be revived as already emailed.
        event_key=stable_event_key(product, jurisdiction, headline, chain_start),
        alert_type=alert_type,
        severity="unknown",
        description=body,
        location="; ".join(areas)[:500] or None,
        issued_at=sent or None,
        updated_at_src=sent or None,
        expiry=expires or None,
        canonical_url=None,  # one general warnings page serves every product
        raw_text=f"{headline}\n{product}\n{_WARNINGS_PAGE}",
        cap_event=text(first, "event") or None,
        cap_urgency=text(first, "urgency") or None,
        cap_certainty=text(first, "certainty") or None,
        cap_severity=text(first, "severity") or None,
    )


def _names_act(raw: bytes) -> bool:
    """True when a warning area or area code names the ACT. Other text (instructions, descriptions) does not count."""
    try:
        root = ET.fromstring(raw)
    except Exception:  # noqa: BLE001 - an unreadable file is counted as invalid under NSW, its issuing state
        return False
    return any(_ACT.search(el.text or "") for area in root.iter(f"{_CAP}area")
               for el in [*area.findall(f"{_CAP}areaDesc"), *area.iter(f"{_CAP}value")])


def parse_files(jurisdiction: str, files: dict[str, bytes], ledger: DropLedger | None = None,
                now: datetime | None = None) -> list[CanonicalAlert]:
    guard = ledger is not None
    ledger = ledger if ledger is not None else DropLedger()
    now = now or datetime.now(timezone.utc)
    letters = {"N"} if jurisdiction == "ACT" else {k for k, v in _LETTER_STATE.items() if v == jurisdiction}
    items = [(name, raw) for name, raw in sorted(files.items()) if name[2] in letters
             and (jurisdiction != "ACT" or _names_act(raw))]
    return convert_items(items, lambda item: _to_alert(item, jurisdiction, ledger, now), ledger, guard)


class _StateAdapter:
    def __init__(self, jurisdiction: str) -> None:
        self.jurisdiction = jurisdiction

    def fetch(self) -> list[CanonicalAlert]:
        return parse_files(self.jurisdiction, _files())

    def fetch_with_ledger(self) -> tuple[list[CanonicalAlert], DropLedger]:
        ledger = DropLedger()
        return parse_files(self.jurisdiction, _files(), ledger), ledger


nsw, nt, qld, sa, tas, vic, wa, act = (_StateAdapter(s) for s in _STATES)

SOURCE_INFO = {
    "source_key": "bom_*",
    "source_keys": [f"bom_{s.lower()}" for s in _STATES],
    "jurisdiction": "NSW, NT, QLD, SA, TAS, VIC, WA, ACT",
    "feed_urls": [f"ftp://{_HOST}/{_DIR}/ID<state letter><nnnnn>.cap.xml"],
    "format": "CAP 1.2 (CAP-AU) files on the Bureau's anonymous FTP service",
    "fixture_dir": None,
    "severity_field": "none - BoM carries no AWS tier (always 'unknown'); CAP severity kept in cap_severity",
    "severity_map": None,
    "alert_type_rule": "product name in the CAP headline, first match of the bom_warnings.py keyword list",
    "exclusions": [
        {"reason": "not_actual", "field": "status", "match": "not 'Actual'", "decided": "adapter rule 2026-11-30"},
        {"reason": "cancelled", "field": "msgType", "match": "Cancel", "decided": "adapter rule 2026-11-30"},
        {"reason": "expired", "field": "expires", "match": "in the past", "decided": "adapter rule 2026-11-30"},
        {"reason": "agricultural", "field": "headline", "match": "contains FROST or SHEEP GRAZIERS", "decided": "adapter rule 2026-08-27"},
        {"reason": "marine", "field": "headline / area code", "match": "coastal waters, MARINE or an _MW area code", "decided": "adapter rule 2026-08-27"},
        {"reason": "unmatched_product", "field": "headline", "match": "no product keyword matches", "decided": "adapter rule 2026-08-27"},
    ],
    "invalid_reasons": [],
    "stale_after_hours": None,
    "expected_fields": [],
    "known_gaps": [
        "No AWS tier exists, so every BoM row is severity 'unknown'; high-attention emails use bom_attention.",
        "Only products with a CAP file are read (every unexpired warning had one when measured 2026-11-30).",
        "ACT has no product letter: an NSW product is also listed for ACT when its areas name it.",
        "Plain FTP: no transport integrity. Personal use only under the Bureau's terms.",
    ],
    "last_verified": "2026-11-30",
}
