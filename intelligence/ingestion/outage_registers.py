"""Carriers' statutory outage registers offered as CSV (Vocus, OptiComm, Node1). Private analysis: facts with attribution.

One record per register reference. A record is dated by the outage's start, never by publication or collection, so an outage back-filled
into a register is history and not a new development. The first-published and last-rectified dates are kept in the record, so a
correction to a reference changes its content and is recorded beside the earlier version. Values are carried exactly as published; a
blank stays blank ("not stated"). A file that is not read completely raises: a parser miss must not look like a quiet register.
"""

import csv
import io
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

# registry source name -> (who it is, address collected, hosts the file may come from, seconds the host asks between requests)
REGISTERS = {
    "Vocus Historical Outage Register": ("Vocus", "https://www.vocus.com.au/help-and-support/historical-outage-register",
                                         ("ukeiyq.files.cmp.optimizely.com",), 0),
    "OptiComm Outage Register": ("OptiComm", "https://www.opticomm.com.au/api/network/register/?format=csv", ("www.opticomm.com.au",), 10),
    "Node1 Outage Register": ("Node1", "https://nodeone.com.au/wp-admin/admin-post.php?action=swoop_network_status_download",
                              ("nodeone.com.au",), 10),
}
# column in the record -> how the published header starts (headers differ slightly and carry stray invisible characters)
_COLUMNS = {
    "title": "outage title", "reference": "reference", "type": "outage type", "suburbs": "affected suburb",
    "states": "affected state", "postcodes": "affected postcode", "services": "types of service", "premises": "number of premises",
    "carrier": "carrier", "cause": "cause (high-level)", "weather": "cause (related to", "additional": "additional information",
    "published": "date entry first published", "rectified": "date entry last rectified",
}
# the two layouts count services differently (a total, or one figure per service type); premises are a separate measure in both
_COMBINED = {"number": "number of services affected", "start": "start date/time", "end": "date/time of outage resolution", "duration": "total duration"}
_SPLIT = {"number": "number of each type of service", "start_date": "start date of outage", "start_time": "start time", "end_date": "end date of outage", "end_time": "end time",
          "duration": "duration of outage"}
_OFFSETS = {"AEDT": 11, "AEST": 10, "ACDT": 10.5, "ACST": 9.5, "AWST": 8}
_DATE_RX = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_TIME_RX = re.compile(r"\b(\d{1,2}):(\d{2})\b(?:\s*([A-Z]{4}))?")


def _plain(text: str) -> str:
    return " ".join(str(text).replace("\u200b", "").replace("\ufeff", "").replace("\u2011", "-").replace("\xa0", " ").split())


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self._href, self._words = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._words = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self._href:
            self._words.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.found.append((self._href, _plain(" ".join(self._words))))
            self._href = None


def vocus_download(page: str, page_url: str) -> str:
    """The current CSV address, read from the register page each time (it changes with each file)."""
    links = _Links()
    links.feed(page)
    found = {urljoin(page_url, href) for href, words in links.found
             if words.lower().startswith("historical outage register") and ".csv" in words.lower()}
    if len(found) != 1:
        raise ValueError("the register page does not offer exactly one register file")
    url = found.pop()
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in REGISTERS["Vocus Historical Outage Register"][2]:
        raise ValueError("the register file is not where the register is published")
    return url


def _when(date_text: str, time_text: str = "") -> datetime:
    day = _DATE_RX.search(date_text)
    if not day:
        raise ValueError("unreadable outage date")
    clock = _TIME_RX.search(time_text or date_text)
    hour, minute, zone = (int(clock.group(1)), int(clock.group(2)), clock.group(3)) if clock else (0, 0, None)
    offset = timezone(timedelta(hours=_OFFSETS.get(zone, 10)))
    return datetime(int(day.group(3)), int(day.group(2)), int(day.group(1)), hour, minute, tzinfo=offset)


def rows(raw: bytes) -> list[dict]:
    try:
        table = [r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True) if any(c.strip() for c in r)]
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("not a readable register file") from exc
    if len(table) < 2:
        raise ValueError("the register file has no entries")
    published = [_plain(h) for h in table[0]]
    header = [h.lower() for h in published]

    def column(start: str):
        found = [i for i, h in enumerate(header) if h.startswith(start)]
        return found[0] if found else None

    layout = _COMBINED if column(_COMBINED["start"]) is not None else _SPLIT
    places = {name: column(start) for name, start in {**_COLUMNS, **layout}.items()}
    if missing := [name for name, at in places.items() if at is None]:
        raise ValueError(f"the register file lacks columns: {', '.join(missing)}")
    out = []
    for line in table[1:]:
        if len(line) != len(header):
            raise ValueError("a register row is incomplete")
        row = {name: _plain(line[at]) for name, at in places.items()}
        # each figure keeps the register's own heading, which says what was counted
        row["number_label"], row["premises_label"] = published[places["number"]], published[places["premises"]]
        if not row["reference"]:
            raise ValueError("a register row has no reference")
        if layout is _SPLIT:
            row["start"] = f"{row['start_date']} {row['start_time']}".strip()
            row["end"] = f"{row['end_date']} {row['end_time']}".strip()
            row["started"] = _when(row["start_date"], row["start_time"] or "00:00")
        else:
            row["started"] = _when(row["start"])
        out.append(row)
    if len({r["reference"] for r in out}) != len(out):
        raise ValueError("a register reference appears twice")
    return out


def records(source_name: str, raw: bytes) -> list[dict]:
    """Newest outage first."""
    who, page, _, _ = REGISTERS[source_name]
    out = []
    for r in rows(raw):
        def said(key, row=r):
            return row[key] or "not stated"

        out.append({
            "title": (f"{who} outage register {r['reference']}: {said('services')} outage in {said('states')} "
                      f"starting {r['started'].date().isoformat()}")[:300],
            "summary": (f"Register entry, historical. Outage type: {said('type')}. Start: {said('start')}. Resolution: {said('end')}. "
                        f"Duration as published: {said('duration')}. Services: {said('services')}. {r['number_label']}: {said('number')}. {r['premises_label']}: {said('premises')}. "
                        f"States: {said('states')}. Suburbs: {said('suburbs')}. Postcodes: {said('postcodes')}. "
                        f"Carrier: {said('carrier')}. Cause (high-level): {said('cause')}. Natural event or weather: {said('weather')}. "
                        f"Additional information: {said('additional')}. First published: {said('published')}. "
                        f"Last rectified: {said('rectified')}. Source: {who} outage register.")[:4000],
            # encoded reversibly: two different references never share an address
            "url": f"{page.split('?')[0]}#ref-{quote(r['reference'], safe='')}",
            "published_at": r["started"],
        })
    return sorted(out, key=lambda x: x["published_at"], reverse=True)
