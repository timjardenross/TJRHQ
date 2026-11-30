"""TransLink South East Queensland service alerts (GTFS-realtime, protocol buffers; published under CC BY 4.0).

Only the fields used are read, directly from the wire format, so no new dependency is needed. The alert description is not kept.
Anything that is not a readable feed raises: a parser miss must not look like a quiet network.
"""

from datetime import datetime, timezone

HOST = "gtfsrt.api.translink.com.au"
ATTRIBUTION = "Source: TransLink (Queensland), CC BY 4.0."
# GTFS-realtime Alert.Effect values that stop or degrade a service; everything else is a notice.
DISRUPTION_EFFECTS = {1: "cancelled or suspended", 2: "reduced service", 3: "significant delays"}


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
    return next((value for n, value in _fields(data) if n == number), default)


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
    if not isinstance(header, bytes) or _first(header, 1) is None:
        raise ValueError("not a GTFS-realtime feed")
    when = lambda seconds: datetime.fromtimestamp(seconds, tz=timezone.utc) if seconds else None
    out = []
    for number, entity in top:
        if number != 2 or not (alert := _first(entity, 5)):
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
        out.append({"title": f"South East Queensland {kind}: {a['header']}"[:300], "published_at": start, "disruption": bool(grade),
                    # the existing low-impact rule keeps a minor notice stored and out of reporting
                    "summary": f"{'' if grade else '[Impact: minor] '}{dated} {ATTRIBUTION}",
                    "url": a["url"] if a["url"].startswith("https://") else fallback_url})
    return sorted(out, key=lambda r: (r["disruption"], r["published_at"] or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
