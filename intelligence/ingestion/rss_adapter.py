"""
RSS/Atom adapter — uses feedparser.
Handles both RSS 2.0 and Atom 1.0.
Used for: AWS, GCP, Azure, BOM, ABC, Reuters, Bloomberg, BBC, AFR, RBA, etc.

Feed URL resolution order:
  1. source.rss_url          (preferred — explicit RSS/Atom endpoint)
  2. source.api_endpoint     (fallback — some sources store feed URL here)
  3. source.url              (last resort — home page, feedparser may still find a feed)
"""

import calendar
import contextlib
import logging
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from intelligence import collection_permissions as permissions
from intelligence import provenance as prov
from intelligence.config import HTTP_TIMEOUT_SECONDS, MAX_FEED_ITEMS_PER_SOURCE
from intelligence.ingestion import continuous
from intelligence.ingestion.base_adapter import BaseSourceAdapter
from intelligence.ingestion.scrape_adapter import _UA
from intelligence.models import IntelligenceItem, SourceRecord

log = logging.getLogger(__name__)


# arXiv's API terms: at most one request every 3 s and one connection at a time, across all machines. Requests to a throttled host are
# serialised (lock held for the whole request) with at least this many seconds between request starts; other hosts stay parallel.
_THROTTLED_HOSTS = frozenset(h.strip().lower() for h in os.getenv(
    "COLLECTOR_THROTTLED_HOSTS", "rss.arxiv.org,export.arxiv.org,arxiv.org").split(",") if h.strip())
_host_locks: dict[str, threading.Lock] = {}
_host_last_start: dict[str, float] = {}
_host_guard = threading.Lock()
_clock, _sleep = time.monotonic, time.sleep         # seams for tests


def _throttled_host(url: str) -> str | None:
    host = (urlsplit(url or "").hostname or "").lower()
    return host if host in _THROTTLED_HOSTS else None


@contextlib.contextmanager
def _host_slot(host: str | None):
    """Hold the per-host slot for one request. No-op for unthrottled hosts. Always releases, including when the request raises."""
    if host is None:
        yield
        return
    with _host_guard:
        lock = _host_locks.setdefault(host, threading.Lock())
    with lock:
        gap = float(os.getenv("COLLECTOR_HOST_MIN_INTERVAL_SECONDS", "3.5"))
        last = _host_last_start.get(host)
        if last is not None and (wait := last + gap - _clock()) > 0:
            _sleep(wait)
        _host_last_start[host] = _clock()
        yield


# The one source registered for CISA's industrial control system advisories keeps them; every other feed still drops that address path.
_ICS_SOURCE, _ICS_FEED = "CISA ICS Advisories", "https://www.cisa.gov/cybersecurity-advisories/ics-advisories.xml"


def _ics_text(entry) -> str:
    import html
    import re
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(entry.get("summary") or ""))).split())


def _ics_exploitation_reported(entry) -> bool:
    """True only for a sentence that affirms exploitation in one of CISA's affirmative forms and carries no denial or doubt. Any other
    wording, including "ruled out" or "unconfirmed", leaves the advisory as evidence without that claim."""
    import re
    affirmed = (r"\bis aware of (?:active |public )+exploitation\b|\b(?:is|are) (?:being )?actively (?:being )?exploited\b"
                r"|\b(?:is|are) being (?:actively )?exploited\b|\bhas been (?:actively )?exploited in the wild\b"
                r"|\bpublic exploitation\b[^.]{0,60}\bhas been reported\b|\bis aware (?:that )?this vulnerability is being actively exploited\b")
    doubted = (r"\b(?:no|not|none|never|without|ruled out|unconfirmed|unverified|unsubstantiated|investigating|possible|possibly|potential"
               r"(?:ly)?|may|might|could|would|successful|if|whether|denie[sd]|false|alleged(?:ly)?|reportedly)\b|n't\b")
    return any(re.search(affirmed, s, re.IGNORECASE) and not re.search(doubted, s, re.IGNORECASE)
               for s in re.split(r"(?<=\.)\s+", _ics_text(entry)))


def _ics_names_australia(entry) -> bool:
    import re
    return bool(re.search(r"(?:Countries/Areas Deployed|Company Headquarters Location):[^:]{0,160}?\bAustralia\b", _ics_text(entry)))


def _ics_facts(entry) -> str:
    """Only the affected sectors and what CISA says about exploitation, never the product detail (which the keyword classifier misreads)."""
    import re
    text = _ics_text(entry)
    facts = ["Australia is named by CISA."] if _ics_names_australia(entry) else []
    if m := re.search(r"Critical Infrastructure Sectors:?\s*(.{0,200}?)\s*(?:Countries/Areas|Company Headquarters)", text):
        facts.append(f"Sectors CISA lists: {m.group(1).strip(' ,;')}.")
    said = [s.strip() for s in re.findall(r"[^.]*\b(?:public exploitation|actively exploit\w*|exploited in the wild|being exploited)\b[^.]*\.",
                                           text, re.IGNORECASE)]
    facts.append(said[0] if said else "No exploitation statement found in the advisory text.")
    return " ".join(facts)[:600]


class RSSAdapter(BaseSourceAdapter):

    def __init__(self, source: SourceRecord):
        super().__init__(source)
        self._feed_url = permissions.feed_url(source)

    def collect(self) -> list[IntelligenceItem]:
        try:
            import feedparser
        except ImportError:
            raise RuntimeError("feedparser not installed — run: pip install feedparser")

        # Fetch ourselves, under the platform's own user agent: some feeds
        # contain illegal XML control chars that make feedparser bail.
        import re
        import urllib.error
        import urllib.request
        if not (self._feed_url or "").lower().startswith(("http://", "https://")):
            raise RuntimeError(f"Unsupported feed URL scheme: {self._feed_url!r}")
        req = urllib.request.Request(
            self._feed_url,
            headers={"User-Agent": permissions.USER_AGENT if permissions.is_metadata_only(
                self.source.source_name, self.source.source_id) else _UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
        )
        for name, value in continuous.request_headers(self.source).items():
            req.add_header(name, value)
        # Some hosts (BIS) intermittently answer with an empty stub feed; one
        # short retry recovers it without hammering the host.
        throttle_host = _throttled_host(self._feed_url)
        for attempt in (1, 2):
            opener = permissions.open_restricted if permissions.is_metadata_only(
                self.source.source_name, self.source.source_id) else urllib.request.urlopen
            try:
                with _host_slot(throttle_host), opener(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:  # nosec B310 - scheme checked above
                    raw, headers = resp.read(), getattr(resp, "headers", None)
            except urllib.error.HTTPError as exc:
                if exc.code != 304 or not continuous.is_unchanged(self.source, True):
                    raise
                self.not_modified = True
                return []
            if continuous.is_unchanged(self.source, False, headers, raw):
                self.not_modified = True
                return []
            raw = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", raw)
            feed = feedparser.parse(raw)
            if feed.entries or attempt == 2 or throttle_host:    # no fast retry against a rate-limited host
                break
            time.sleep(2)

        if feed.get("bozo") and not feed.entries:
            exc = feed.get("bozo_exception")
            raise RuntimeError(f"Feed parse error: {exc}")

        items = []
        for entry in feed.entries[:MAX_FEED_ITEMS_PER_SOURCE]:
            title = entry.get("title", "").strip()
            if not title:
                continue

            summary = self._get_summary(entry)
            # 2026-07-18: confirmed live against OAIC's real feed — some feeds
            # (e.g. oaic.gov.au/rss) only populate <title> per item, with no
            # <link>/<guid>/<description> anywhere in the item. raw_summary
            # genuinely has nothing to recover from in that case, but the
            # <channel>-level link (feed.feed.link) is a real destination —
            # falls back through it, then the source registry's own URL,
            # rather than leaving canonical_url null when a link does exist
            # one level up.
            url = entry.get("link") or entry.get("id") or feed.feed.get("link") or self.source.url
            published = self._parse_date(entry)

            # 2026-09-04: CISA's combined "all.xml" advisory feed (used by
            # the "CISA Alerts" source) mixes general cybersecurity
            # advisories with ICS-specific vendor bulletins
            # (cisa.gov/news-events/ics-advisories/*) — bare industrial
            # product names ("Rockwell Automation ArmorStart LT", "IXON VPN
            # Client") with no context. This platform has no ICS/OT
            # footprint anywhere (confirmed §2.2, LifeOS Wall Tablet scope
            # doc), so every one of these was noise, not signal — and the
            # classifier's geography substring-matching bug (see
            # classifier.py's _GEOGRAPHY_AU list matching "wa" inside
            # "Water", "sa" inside boilerplate, etc.) was additionally
            # mistagging them geography=AU and inflating
            # operational_relevance to the 1.00 cap, which is what pushed
            # them to Telegram as if they were real Captain-relevant
            # alerts. Filtered generically by URL path, not scoped to one
            # source_id, since any RSS feed surfacing this same CISA path
            # is equally irrelevant here.
            ics = self.source.source_name == _ICS_SOURCE and self._feed_url == _ICS_FEED
            if url and "/ics-advisories/" in url.lower():
                if not ics:
                    continue
                summary = _ics_facts(entry)
                if _ics_exploitation_reported(entry):
                    # the advisory's headline is a product name; what makes it material is said after it
                    title = f"{title}: CISA reports an exploited vulnerability"

            if permissions.is_metadata_only(self.source.source_name, self.source.source_id):
                summary = None                  # dropped before anything reads it, including the dating below

            # Provenance (additive; nothing downstream needs it). A Statuspage/Twilio <published> in the future is the SCHEDULED
            # maintenance start: kept as an event window, never as a publication time.
            sched_start, sched_end = prov.parse_event_window(f"{title} {summary or ''}")
            if sched_start is None:
                sched_start = self._future_scheduled_start(entry)
            items.append(self._make_item(
                raw_title=title,
                raw_summary=summary,
                canonical_url=url,
                published_at=published,
                provenance=prov.rss_provenance(published=published, feed_url=self._feed_url, entry=entry,
                                               scheduled_start=sched_start, scheduled_end=sched_end),
            ))

        return items

    def _get_summary(self, entry) -> str | None:
        for field in ("summary", "description", "content"):
            val = entry.get(field)
            if val:
                if isinstance(val, list):
                    val = val[0].get("value", "") if val else ""
                # Strip basic HTML tags
                import re
                val = re.sub(r"<[^>]+>", " ", str(val))
                val = " ".join(val.split())
                return val[:1000] if val else None
        return None

    def _future_scheduled_start(self, entry) -> datetime | None:
        """A feed date more than a day ahead of now (see _parse_date): a scheduled-event time, not a publication time."""
        horizon = datetime.now(UTC) + timedelta(days=1)
        when = self._read_date_field(entry, "published_parsed", "published")
        return when if when is not None and when > horizon else None

    def _parse_date(self, entry) -> datetime | None:
        """Publication time of a feed entry.

        Prefers ``published``, then ``updated``. A date more than a day ahead of now is not a publication
        date: Statuspage Atom feeds (Twilio) put the *scheduled maintenance start* in ``<published>`` and the
        announcement time in ``<updated>``. Such a date is skipped in favour of the next field; if every
        field is in the future the entry has no usable date (None) rather than a future one.
        """
        horizon = datetime.now(UTC) + timedelta(days=1)
        for parsed_field, text_field in (("published_parsed", "published"), ("updated_parsed", "updated")):
            when = self._read_date_field(entry, parsed_field, text_field)
            if when is not None and when <= horizon:
                return when
        return None

    @staticmethod
    def _read_date_field(entry, parsed_field: str, text_field: str) -> datetime | None:
        val = entry.get(parsed_field)
        if val:
            try:
                # feedparser's *_parsed fields are UTC struct_times: timegm, not mktime (which assumes local time)
                return datetime.fromtimestamp(calendar.timegm(val), tz=UTC)
            except Exception as exc:  # noqa: BLE001 - best-effort multi-format date probe; a bad field just falls through
                log.debug("[rss_adapter] %s field failed timegm parse: %s", parsed_field, exc)
        val = entry.get(text_field)
        if val:
            try:
                when = parsedate_to_datetime(val)
                return when if when.tzinfo else when.replace(tzinfo=UTC)
            except Exception as exc:  # noqa: BLE001 - best-effort multi-format date probe; a bad field just falls through
                log.debug("[rss_adapter] %s field failed RFC822 parse: %s", text_field, exc)
        return None
