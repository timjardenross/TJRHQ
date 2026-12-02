"""Live Traffic NSW hazard feeds (Transport for NSW; Creative Commons Attribution, https://opendata.transport.nsw.gov.au/dataset/live-traffic-hazards).

GeoJSON, one feed per hazard kind. Only the fields used are read; geometry, polylines and the free-text advice are not kept. Ended hazards and
planned works are left out (the feeds also carry every hazard closed in recent days). Anything that is not a readable feed raises: a parser
miss must not look like a quiet road network.
"""

import json
from datetime import datetime, timezone

HOST = "www.livetraffic.com"
PATH_PREFIX = "/traffic/hazards/"
ATTRIBUTION = "Source: Transport for NSW (Live Traffic NSW), CC BY."
PAGE = "https://www.livetraffic.com/"


def _ms(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _place(properties: dict) -> str:
    for road in properties.get("roads") or []:
        street = " ".join(str(road.get("mainStreet") or "").split())
        suburb = " ".join(str(road.get("suburb") or "").split())
        region = " ".join(str(road.get("region") or "").split())
        where = ", ".join(part for part in (street, suburb or region) if part)
        if where:
            return where
    return ""


def _extent(properties: dict) -> str:
    for road in properties.get("roads") or []:
        for lane in road.get("impactedLanes") or []:
            if lane.get("extent"):
                return str(lane["extent"]).strip()
    return ""


def records(raw: bytes | str) -> list[dict]:
    """Current hazards, newest update first: title, summary, url, published_at."""
    try:
        data = json.loads(raw)
        features = data["features"]
        if data.get("type") != "FeatureCollection" or not isinstance(features, list):
            raise TypeError("not a feature collection")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"unreadable Live Traffic NSW feed: {exc}") from exc
    found = []
    for feature in features:
        p = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(p, dict) or p.get("ended") or str(p.get("incidentKind") or "").lower() == "planned":
            continue
        category = " ".join(str(p.get("mainCategory") or "").split()).title()
        sub = " ".join(str(p.get("subCategoryA") or "").split())
        sub = "" if sub.lower() == "null" else sub
        place = _place(p)
        headline = " ".join(str(p.get("headline") or "").split())
        if not (category or headline):
            continue
        what = headline or " - ".join(x for x in (category, sub) if x)
        extent = _extent(p)
        title = f"{what}: {place}" if place else what
        summary = ", ".join(x for x in (f"Road {extent.lower()}" if extent else "", "major incident" if p.get("isMajor") else "",
                                        ATTRIBUTION) if x)
        found.append({"title": title[:300], "summary": summary, "url": f"{PAGE}#hazard-{feature.get('id')}",
                      "published_at": _ms(p.get("lastUpdated")) or _ms(p.get("created")), "id": feature.get("id")})
    found.sort(key=lambda r: r["published_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return found
