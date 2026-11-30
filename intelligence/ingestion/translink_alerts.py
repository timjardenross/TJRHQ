"""TransLink South East Queensland service alerts (GTFS-realtime, protocol buffers; published under CC BY 4.0).

Only the fields used are read, directly from the wire format, so no new dependency is needed. The alert description is not kept.
Anything that is not a readable feed raises: a parser miss must not look like a quiet network.
"""

import re
from datetime import datetime, timezone

HOST = "gtfsrt.api.translink.com.au"
ATTRIBUTION = "Source: TransLink (Queensland), CC BY 4.0."
# GTFS-realtime Alert.Effect values that stop or degrade a service; everything else is a notice.
DISRUPTION_EFFECTS = {1: "cancelled or suspended", 2: "reduced service", 3: "significant delays"}


# The effect code is also set on single cancelled trips. Only a line, mode or area-wide stoppage is reported; the rest are
# stored and kept out of reporting.
_TRIP_RX = re.compile(r"\b\d{1,2}[:.]\d{2}\b|\b\d{1,2}\s*[ap]m\b|\broutes?\s+[a-z]{0,2}\d|\bexpress\b|\bshuttle\b", re.IGNORECASE)
_WIDE_RX = re.compile(r"\blines?\b|\bnetwork\b|\ball (?:train|rail|tram|ferry|bus|services)|\b(?:trains|trams|ferries|buses|light rail)\b"
                      r"|\b(?:rail|train|tram|ferry|bus|light rail) services\b", re.IGNORECASE)
_STOPPED_RX = re.compile(r"\bsuspend\w*|\bsuspension\b|\bnot (?:be )?(?:running|operating)\b|\bno (?:(?:train|rail|tram|ferry|bus) )?services\b"
                         r"|\b(?:lines?|network) (?:is |are )?closed\b|\bhalted\b|\bstopped\b", re.IGNORECASE)
_ENDED_RX = re.compile(r"\bnot (?:suspended|closed|stopped)\b|\bresum\w+|\brestored\b|\bno longer\b|\blifted\b", re.IGNORECASE)


# "not running" and "no services" state a stoppage; any other denial, forecast or called-off wording in that clause cancels it.
_SAYS_STOPPED_RX = re.compile(r"\bnot (?:be )?(?:running|operating)\b|\bno (?:(?:train|rail|tram|ferry|bus) )?services\b", re.IGNORECASE)
_NEGATED_RX = re.compile(r"\b(?:no|not|never|may|might|could|possible|potential|proposed|cancell?ed|withdrawn|called off|averted|avoided|ruled out)\b"
                         r"|n['\u2019]t\b", re.IGNORECASE)
_CLAUSE_RX = re.compile(r"[,;:.()]|\s[-\u2013\u2014]\s|\bbut\b", re.IGNORECASE)


_FILLER_RX = re.compile(r"\b(?:now|has|have|been|was|were|is|are|will|be|being|since|today|proceeding|going ahead|happening|required)\b"
                        r"|[!?'\"]", re.IGNORECASE)


def _stands(clause: str) -> bool:
    return bool(_STOPPED_RX.search(clause)) and not _NEGATED_RX.search(_SAYS_STOPPED_RX.sub(" ", clause))


def _only_denies(clause: str) -> bool:
    left = _NEGATED_RX.sub(" ", clause)
    return left != clause and not _FILLER_RX.sub(" ", left).strip()


def _wide_stoppage(header: str) -> bool:
    if _TRIP_RX.search(header) or _ENDED_RX.search(header) or not _WIDE_RX.search(header):
        return False
    clauses = _CLAUSE_RX.split(header)
    # a clause that is nothing but a denial ("Line suspension - ruled out") applies to the stoppage named beside it
    if any(_only_denies(c) for c in clauses):
        return False
    return any(_stands(c) for c in clauses)


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if at >= len(data) or shift > 63:
            raise ValueError("truncated feed")
        byte = data[at]
        value |= (byte & 0x7F) << shift
        at, shift = at + 1, shift + 7
        if not byte & 0x80:
            return value, at


def _fields(data: bytes):
    if not isinstance(data, bytes):
        raise ValueError("unreadable feed: a message was expected")  # noqa: TRY004 - a damaged feed, one error type
    at = 0
    while at < len(data):
        key, at = _varint(data, at)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, at = _varint(data, at)
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            value, at = data[at:at + size], at + size
        elif wire == 2:
            size, at = _varint(data, at)
            value, at = data[at:at + size], at + size
            if len(value) != size:
                raise ValueError("truncated feed")
        else:
            raise ValueError(f"unreadable wire type {wire}")
        if at > len(data):
            raise ValueError("truncated feed")
        yield number, value


def _first(data: bytes, number: int, default=None):
    # the whole message is read, so a damaged tail cannot hide behind an early field
    return next((value for n, value in list(_fields(data)) if n == number), default)


def _text(translated: bytes | None) -> str:
    """TranslatedString: the English translation, else the first."""
    found = [(str(_first(t, 2, b""), "utf-8", "replace"), str(_first(t, 1, b""), "utf-8", "replace"))
             for n, t in _fields(translated or b"") if n == 1]
    chosen = next((text for language, text in found if language.startswith("en")), found[0][1] if found else "")
    return " ".join(chosen.split())


def alerts(raw: bytes) -> list[dict]:
    """Every alert: id, header, url, effect and active periods [(start, end)] as aware datetimes or None."""
    top = list(_fields(raw))
    header = next((value for n, value in top if n == 1), None)
    version = _first(header, 1) if isinstance(header, bytes) else None
    if not isinstance(version, bytes) or not version.strip():
        raise ValueError("not a GTFS-realtime feed")

    def when(seconds):
        if not seconds:
            return None
        if not isinstance(seconds, int) or seconds >= 2**33:
            raise ValueError("unreadable feed: bad alert period")
        return datetime.fromtimestamp(seconds, tz=timezone.utc)

    out = []
    for number, entity in top:
        if number != 2 or (alert := _first(entity, 5)) is None or alert == b"":
            continue
        out.append({"id": str(_first(entity, 1, b""), "utf-8", "replace"), "header": _text(_first(alert, 10)), "url": _text(_first(alert, 8)),
                    "effect": _first(alert, 7, 8),
                    "periods": [(when(_first(p, 1)), when(_first(p, 2))) for n, p in _fields(alert) if n == 1]})
    return out


def records(raw: bytes, now: datetime, fallback_url: str) -> list[dict]:
    """Alerts in effect now, disruption first then newest. One not yet started is left for the run after it starts."""
    out = []
    for a in alerts(raw):
        current = [(s, e) for s, e in a["periods"] if (not s or s <= now) and (not e or e > now)]
        if not a["header"] or (a["periods"] and not current):
            continue
        start = current[0][0] if current else None
        grade = DISRUPTION_EFFECTS.get(a["effect"])
        kind = f"transport service disruption ({grade})" if grade else "transport notice"
        dated = f"Alert period starts {start.date().isoformat()}; this is not a publication date." if start else "No alert period stated."
        material = bool(grade) and _wide_stoppage(a["header"])
        out.append({"title": f"South East Queensland {kind}: {a['header']}"[:300], "published_at": start, "disruption": material,
                    # the existing low-impact rule keeps a minor notice stored and out of reporting
                    "summary": f"{'' if material else '[Impact: minor] '}{dated} {ATTRIBUTION}",
                    "url": a["url"] if a["url"].startswith("https://") else fallback_url})
    return sorted(out, key=lambda r: (r["disruption"], r["published_at"] or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
