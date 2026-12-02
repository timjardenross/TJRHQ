"""
API adapter — handles sources with structured JSON endpoints.
Per-source logic is configured via the source registry notes field
or the api_endpoint field.

Supported sources (by source_id prefix):
  TECH-004  Salesforce Trust     https://status.salesforce.com/api/v1/incidents
  TECH-005  ServiceNow Status    https://status.servicenow.com/api/v2/status.json
  AU-CI-001 AEMO Market Notices  https://www.aemo.com.au/aemo/apps/api/report/MARKET_NOTICE
  AU-EM-005 Geoscience Australia https://earthquakes.ga.gov.au/
  (by name)
  Google Cloud Status            https://status.cloud.google.com/incidents.json (custom shape, not Statuspage.io)
  Any Statuspage.io `/api/v2/incidents.json` source (Cloudflare, Akamai,
  GitHub, Atlassian, Canva, DocuSign, Zoom, Miro, ...) — matched by endpoint
  suffix, routed through _parse_statuspage_incidents.

Each source has a _parse_<source_id> method.
Unknown sources fall back to generic JSON extraction.
"""

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from intelligence import collection_permissions as permissions
from intelligence import provenance as prov
from intelligence.config import (
    HTTP_TIMEOUT_SECONDS,
    MAX_FEED_ITEMS_PER_SOURCE,
    NVD_MAX_ITEMS_PER_RUN,
    NVD_MAX_PAGES,
    NVD_WINDOW_HOURS,
)
from intelligence.ingestion import (
    forward_dates,
    livetraffic_hazards,
    msrc_exploited,
    outage_registers,
)
from intelligence.ingestion import translink_alerts as translink
from intelligence.ingestion.base_adapter import BaseSourceAdapter
from intelligence.models import IntelligenceItem

log = logging.getLogger(__name__)

_UA = "USS-TJR-Intelligence-Agent/1.0"
_LEGISLATION_HOST = "api.prod.legislation.gov.au"
_LEGISLATION_DAYS = 30                       # versions that came into force this recently
_TITLE_ID = re.compile(r"[A-Z0-9]{5,20}")
_CANBERRA = ZoneInfo("Australia/Canberra")     # the register states its times without a zone
# unfiltered, one page covers only a few days of all legislation: the register is asked for these sector words in the title
_SECTOR_WORDS = ("Critical Infrastructure", "Prudential", "Banking", "Payment", "Telecommunications", "Privacy", "Cyber",
                 "Electricity", "Energy", "Transport", "Aviation", "Maritime")


def _legislation_query(endpoint: str) -> str:
    """Versions registered within the window (including those not yet commenced) or that came into force within it. The register
    rejects a time zone in the date literals."""
    now = datetime.now(timezone.utc)
    words = " or ".join(f"contains(name,'{word}')" for word in _SECTOR_WORDS)
    since = f"{now - timedelta(days=_LEGISLATION_DAYS):%Y-%m-%d}T00:00:00"
    query = {"$filter": f"(registeredAt ge {since} or (start ge {since} and start le {now:%Y-%m-%d}T23:59:59)) and ({words})",
             "$orderby": "start desc", "$top": "100", "$count": "true"}
    return f"{endpoint}?{urllib.parse.urlencode(query, quote_via=urllib.parse.quote, safe='$(),')}"


class APIAdapter(BaseSourceAdapter):

    def _make_item(self, raw_title, raw_summary=None, canonical_url=None, published_at=None, provenance=None):
        """Attach provenance: a structured API timestamp is the source's own ('feed'); a date-only field (CISA KEV dateAdded) is
        passed in explicitly as day precision by its parser. Behaviour of the item is otherwise unchanged."""
        if provenance is None:
            provenance = prov.api_provenance(published=published_at, endpoint=self.source.api_endpoint or self.source.url)
        return super()._make_item(raw_title, raw_summary, canonical_url, published_at, provenance=provenance)

    def collect(self) -> list[IntelligenceItem]:
        endpoint = self.source.api_endpoint or self.source.url
        name = self.source.source_name.lower()

        # NVD returns results oldest-first with no server-side sort option — unbounded
        # fetch + MAX_ITEMS_PER_SOURCE would always return the same ~20 CVEs from 1999.
        # Window the query to recent publications instead.
        if "nvd" in name or "nist cve" in name:
            end = datetime.now(timezone.utc).replace(microsecond=0)
            start = end - timedelta(hours=NVD_WINDOW_HOURS)
            fmt = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S.000")
            endpoint = f"{endpoint}?pubStartDate={fmt(start)}&pubEndDate={fmt(end)}"

        if urllib.parse.urlsplit(str(endpoint)).hostname == _LEGISLATION_HOST:
            endpoint = _legislation_query(endpoint)

        if urllib.parse.urlsplit(str(endpoint)).hostname == translink.HOST:
            return self._collect_translink(str(endpoint))

        if urllib.parse.urlsplit(str(endpoint)).hostname == livetraffic_hazards.HOST:
            return self._collect_livetraffic(str(endpoint))

        if "endoflife" in name:
            return self._collect_endoflife(endpoint)
        if self.source.source_name in outage_registers.REGISTERS:
            return self._collect_outage_register(str(endpoint))
        if name == "microsoft exploited vulnerabilities":
            if endpoint != msrc_exploited.UPDATES_URL:
                raise RuntimeError("unexpected address for this source")
            return self._collect_msrc_exploited(endpoint)

        data = self._fetch_json(endpoint)
        if data is None:
            raise RuntimeError(f"No data returned from {endpoint}")

        # NVD pages results (oldest first). Without following the pages, a window with more CVEs than one
        # page silently drops the newest. Follow up to NVD_MAX_PAGES pages so a catch-up after an outage
        # inside the window is complete.
        if ("nvd" in name or "nist cve" in name) and isinstance(data, dict):
            total = int(data.get("totalResults") or 0)
            got = list(data.get("vulnerabilities") or [])
            pages = 1
            while len(got) < total and pages < NVD_MAX_PAGES:
                page = self._fetch_json(f"{endpoint}&startIndex={len(got)}")
                more = (page or {}).get("vulnerabilities") if isinstance(page, dict) else None
                if not more:
                    break
                got.extend(more)
                pages += 1
            data["vulnerabilities"] = got
            if len(got) < total:
                log.warning("NVD: collected %d of %d CVEs in window (page cap %d)", len(got), total, NVD_MAX_PAGES)

        # RSS/Atom detected inline — already parsed, return directly
        if isinstance(data, dict) and "__feed_items__" in data:
            return data["__feed_items__"]

        # Dispatch to source-specific parser
        source_id = self.source.source_id
        if "TECH-004" in source_id or "salesforce" in name:
            return self._parse_salesforce(data)
        if "TECH-005" in source_id or "servicenow" in name:
            return self._parse_servicenow(data)
        if "google cloud status" in name:
            # Must be checked before the generic `/incidents.json` dispatch below —
            # GCP's endpoint also ends in `/incidents.json` but is NOT Statuspage.io
            # format (confirmed live 2026-08-10: bare JSON array, no `impact` field,
            # no `incidents` wrapper key). Routing it through
            # _parse_statuspage_incidents would silently mis-parse every item.
            return self._parse_gcp_incidents(data)
        if "AU-CI-001" in source_id or "aemo" in name:
            return self._parse_aemo(data)
        if "AU-EM-005" in source_id or "geoscience" in name:
            return self._parse_geoscience(data)
        if "cisa" in name and "exploited" in name:
            return self._parse_cisa_kev(data)
        if "nvd" in name or "nist cve" in name:
            return self._parse_nvd(data)
        if "msrc" in name or "microsoft security response" in name:
            return self._parse_msrc(data)
        if isinstance(endpoint, str) and endpoint.rstrip("/").endswith("/scheduled-maintenances.json"):
            # Statuspage planned maintenance (ATO osfa/osb/pls): dated windows only, see maintenance_parsers.
            return self._parse_statuspage_maintenances(data)
        if "miro" in name or (isinstance(endpoint, str) and endpoint.rstrip("/").endswith("/incidents.json")):
            # Matches by endpoint shape (any Statuspage.io `/api/v2/incidents.json`
            # source), not just Miro by name — so any source migrated from the
            # RSS/Atom variant of the same feed onto this JSON endpoint (e.g.
            # Cloudflare Status, 2026-08-10) gets the real `impact` field for
            # free without a per-source name check here.
            return self._parse_statuspage_incidents(data)
        if "vicemergency" in name:
            return self._parse_vicemergency(data)
        if urllib.parse.urlsplit(str(endpoint)).hostname == _LEGISLATION_HOST:
            return self._parse_legislation(data)

        return self._parse_generic(data)

    # ─── Fetcher ──────────────────────────────────────────────────────────────

    _RSS_CONTENT_TYPES = frozenset({
        "application/rss+xml", "application/atom+xml",
        "application/xml", "text/xml",
    })

    def _fetch_json(self, url: str) -> object | None:
        """Fetch JSON from url. If the response is RSS/XML, parse as a feed instead."""
        # Strip fragment — HTTP does not transmit fragments; feedparser may also choke on them
        clean_url = url.split("#")[0]
        req = urllib.request.Request(
            clean_url,
            headers={"User-Agent": _UA, "Accept": "application/json, application/xml;q=0.9, */*;q=0.8"},
        )
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:  # nosec B310 - generic fetch helper; url is this adapter's api_endpoint/url from the curated intelligence_sources registry, not user input - reviewed 2026-09-12
                raw = resp.read()
                ct = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ct in self._RSS_CONTENT_TYPES or raw.lstrip()[:5] in (b"<?xml", b"<rss ", b"<feed"):
                    return self._parse_feed_bytes(raw, clean_url)
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} from {clean_url}") from exc
        except Exception as exc:
            raise RuntimeError(f"Request failed: {exc}") from exc

    def _collect_msrc_exploited(self, endpoint: str) -> list[IntelligenceItem]:
        def get(url: str) -> bytes:
            if why := permissions.robots_refusal(*permissions._read_robots(url), url):
                raise RuntimeError(f"not fetched: {why}")
            request = urllib.request.Request(url, headers={"User-Agent": permissions.USER_AGENT, "Accept": "application/json"})
            try:
                with permissions.open_restricted(request, HTTP_TIMEOUT_SECONDS * 4) as resp:      # no redirect is followed
                    raw = resp.read(60_000_001)
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code} from {url}") from exc
            if len(raw) > 60_000_000:
                raise RuntimeError("Microsoft document larger than expected; not read")
            return raw

        found = [r for url in msrc_exploited.month_documents(get(endpoint)) for r in msrc_exploited.records(get(url))]
        return [self._make_item(r["title"], r["summary"], r["url"], r["published_at"]) for r in found[:MAX_FEED_ITEMS_PER_SOURCE]]

    def _collect_outage_register(self, endpoint: str) -> list[IntelligenceItem]:
        who, address, _, delay = outage_registers.REGISTERS[self.source.source_name]
        if endpoint != address:
            raise RuntimeError("unexpected address for this register")

        def get(url: str) -> bytes:
            if why := permissions.robots_refusal(*permissions._read_robots(url), url):
                raise RuntimeError(f"not fetched: {why}")
            time.sleep(delay)                                   # the delay the host asks for between requests
            request = urllib.request.Request(url, headers={"User-Agent": permissions.USER_AGENT})
            try:
                with permissions.open_restricted(request, HTTP_TIMEOUT_SECONDS) as resp:      # no redirect is followed
                    raw = resp.read(5_000_001)
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code} from {who}") from exc
            if len(raw) > 5_000_000:
                raise RuntimeError(f"{who} register larger than expected; not read")
            return raw

        if who == "Vocus":
            raw = get(outage_registers.vocus_download(get(address).decode("utf-8", "replace"), address))
        else:
            raw = get(address)
        found = outage_registers.records(self.source.source_name, raw)
        if len(found) > MAX_FEED_ITEMS_PER_SOURCE:
            self._incomplete = f"the item limit kept the newest {MAX_FEED_ITEMS_PER_SOURCE} register entries"
        return [self._make_item(r["title"], r["summary"], r["url"], r["published_at"]) for r in found[:MAX_FEED_ITEMS_PER_SOURCE]]

    def _collect_translink(self, endpoint: str) -> list[IntelligenceItem]:
        if why := permissions.robots_refusal(*permissions._read_robots(endpoint), endpoint):
            raise RuntimeError(f"not fetched: {why}")
        request = urllib.request.Request(endpoint, headers={"User-Agent": permissions.USER_AGENT})
        try:
            with permissions.open_restricted(request, HTTP_TIMEOUT_SECONDS) as resp:       # no redirect is followed
                raw = resp.read(5_000_001)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} from {endpoint}") from exc
        if len(raw) > 5_000_000:
            raise RuntimeError("TransLink feed larger than expected; not read")
        found = translink.records(raw, datetime.now(timezone.utc), self.source.url)
        if sum(r["disruption"] for r in found) > MAX_FEED_ITEMS_PER_SOURCE:
            self._incomplete = f"the item limit kept {MAX_FEED_ITEMS_PER_SOURCE} of the current disruption alerts"
        return [self._make_item(r["title"], r["summary"], r["url"], r["published_at"]) for r in found[:MAX_FEED_ITEMS_PER_SOURCE]]

    def _collect_livetraffic(self, endpoint: str) -> list[IntelligenceItem]:
        """Live Traffic NSW hazard GeoJSON: robots.txt read first, our own name, no redirect followed, one request."""
        parts = urllib.parse.urlsplit(endpoint)
        if parts.scheme != "https" or not parts.path.startswith(livetraffic_hazards.PATH_PREFIX) or not parts.path.endswith(".json"):
            raise RuntimeError("unexpected address for this source")
        if why := permissions.robots_refusal(*permissions._read_robots(endpoint), endpoint):
            raise RuntimeError(f"not fetched: {why}")
        request = urllib.request.Request(endpoint, headers={"User-Agent": permissions.USER_AGENT, "Accept": "application/json"})
        try:
            with permissions.open_restricted(request, HTTP_TIMEOUT_SECONDS) as resp:       # no redirect is followed
                raw = resp.read(5_000_001)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} from {endpoint}") from exc
        if len(raw) > 5_000_000:
            raise RuntimeError("Live Traffic NSW feed larger than expected; not read")
        found = livetraffic_hazards.records(raw)
        if len(found) > MAX_FEED_ITEMS_PER_SOURCE:
            self._incomplete = f"the item limit kept {MAX_FEED_ITEMS_PER_SOURCE} of {len(found)} current hazards"
        return [self._make_item(r["title"], r["summary"], r["url"], r["published_at"]) for r in found[:MAX_FEED_ITEMS_PER_SOURCE]]

    def _parse_feed_bytes(self, raw: bytes, url: str) -> list[IntelligenceItem]:
        """Parse raw RSS/Atom bytes directly and return IntelligenceItems (bypasses JSON path)."""
        try:
            import feedparser
        except ImportError:
            raise RuntimeError("feedparser not installed — run: pip install feedparser")
        import re

        feed = feedparser.parse(raw)
        if feed.get("bozo") and not feed.entries:
            exc = feed.get("bozo_exception")
            raise RuntimeError(f"Feed parse error: {exc}")

        from intelligence.config import MAX_FEED_ITEMS_PER_SOURCE as _MAX
        items = []
        for entry in feed.entries[:_MAX]:
            title = (entry.get("title") or "").strip()
            if not title:
                continue
            # Summary — strip HTML tags
            summary = None
            for field in ("summary", "description", "content"):
                val = entry.get(field)
                if val:
                    if isinstance(val, list):
                        val = val[0].get("value", "") if val else ""
                    val = re.sub(r"<[^>]+>", " ", str(val))
                    val = " ".join(val.split())
                    summary = val[:1000] or None
                    break
            link = entry.get("link") or entry.get("id") or url
            published = self._parse_date_from_entry(entry)
            items.append(self._make_item(title, summary, link, published, provenance=prov.rss_provenance(
                published=published, feed_url=url, entry=entry)))
        # Return sentinel so collect() knows we already have items
        return {"__feed_items__": items}

    def _parse_date_from_entry(self, entry) -> datetime | None:
        import calendar
        for field in ("published_parsed", "updated_parsed"):
            val = entry.get(field)
            if val:
                try:
                    # feedparser's *_parsed fields are UTC struct_times: timegm, not mktime (which assumes the host's local time and
                    # shifts every date by the host's UTC offset)
                    return datetime.fromtimestamp(calendar.timegm(val), tz=timezone.utc)
                except Exception as exc:  # noqa: BLE001 - best-effort multi-format date probe; a bad field just falls through to the next format
                    log.debug("[api_adapter] %s field failed timegm parse: %s", field, exc)
        from email.utils import parsedate_to_datetime
        for field in ("published", "updated"):
            val = entry.get(field)
            if val:
                try:
                    return parsedate_to_datetime(val)
                except Exception as exc:  # noqa: BLE001 - best-effort multi-format date probe; a bad field just falls through to the next format
                    log.debug("[api_adapter] %s field failed RFC822 parse: %s", field, exc)
        return None

    # ─── Source-specific parsers ──────────────────────────────────────────────

    def _parse_salesforce(self, data) -> list[IntelligenceItem]:
        incidents = data if isinstance(data, list) else data.get("incidents", [])
        items = []
        for inc in incidents[:MAX_FEED_ITEMS_PER_SOURCE]:
            # Stable incident ID used to build canonical URL and anchor the dedup hash date
            incident_id = (
                inc.get("id") or inc.get("incident_id") or
                inc.get("incidentId") or inc.get("slug") or ""
            )

            raw_title = inc.get("incident_title") or inc.get("name") or inc.get("title")
            if not raw_title and incident_id:
                svc = ", ".join(inc.get("serviceKeys") or [])
                raw_title = f"Salesforce {inc.get('type', 'incident')}" + (f" — {svc}" if svc else "")
            if not raw_title:
                raw_title = f"Salesforce incident {incident_id}".strip() if incident_id else "Salesforce incident"

            # Summary — try multiple field shapes the Trust API may use.
            # NOTE: top-level `message` is a structured object ({rootCause, actionPlan,
            # pathToResolution}) in the live API, not text — narrative text lives in
            # IncidentEvents[].message. Only accept string values here.
            summary = None
            events = inc.get("IncidentEvents") or inc.get("incident_updates")
            if events:
                update = events[0]
                summary = update.get("body") or update.get("message")
            if not isinstance(summary, str) or not summary:
                summary = None
                for key in ("description", "body", "summary"):
                    val = inc.get(key)
                    if isinstance(val, str) and val:
                        summary = val
                        break

            # Canonical URL — prefer explicit field, else construct from incident ID
            url = (
                inc.get("incidentUrl") or inc.get("shortlink") or
                inc.get("url") or inc.get("link")
            )
            if not url and incident_id:
                url = f"https://status.salesforce.com/incidents/{incident_id}"

            # Stable published date anchors the dedup hash so re-runs don't create duplicates
            created = self._parse_iso(
                inc.get("created_at") or inc.get("startTime") or
                inc.get("started_at") or inc.get("createdAt")
            )

            items.append(self._make_item(raw_title, summary, url, created))
        return items

    def _parse_servicenow(self, data) -> list[IntelligenceItem]:
        page = data.get("page", {})
        status = page.get("description", "")
        components = data.get("components", [])
        items = []
        # Create one item per degraded/partial/major component
        bad_statuses = {"degraded_performance", "partial_outage", "major_outage"}
        for comp in components[:MAX_FEED_ITEMS_PER_SOURCE]:
            if comp.get("status", "operational") in bad_statuses:
                title = f"ServiceNow {comp['name']}: {comp['status'].replace('_', ' ').title()}"
                items.append(self._make_item(title, None, self.source.url, None))
        if not items and status and "All Systems Operational" not in status:
            items.append(self._make_item(f"ServiceNow Status: {status}", None, self.source.url, None))
        return items

    def _parse_aemo(self, data) -> list[IntelligenceItem]:
        # AEMO API returns list of market notices
        notices = data if isinstance(data, list) else data.get("Notices", data.get("items", []))
        items = []
        for notice in notices[:MAX_FEED_ITEMS_PER_SOURCE]:
            title = notice.get("NOTICE_TYPE") or notice.get("title", "AEMO Market Notice")
            summary = notice.get("NOTICE_CONTENT") or notice.get("body") or notice.get("description")
            url = notice.get("EXTERNAL_REFERENCE") or self.source.url
            published = self._parse_iso(notice.get("CREATION_DATE") or notice.get("published"))
            items.append(self._make_item(title, summary, url, published))
        return items

    def _parse_geoscience(self, data) -> list[IntelligenceItem]:
        features = data.get("features", [])
        items = []
        for feat in features[:MAX_FEED_ITEMS_PER_SOURCE]:
            props = feat.get("properties", {})
            mag = props.get("mag", "")
            place = props.get("place", "unknown location")
            title = f"Earthquake M{mag} — {place}"
            summary = f"Depth: {props.get('depth', '?')}km | Status: {props.get('status', '?')}"
            url = props.get("url") or self.source.url
            published = datetime.fromtimestamp(props["time"] / 1000, tz=timezone.utc) if props.get("time") else None
            items.append(self._make_item(title, summary, url, published))
        return items

    def _parse_cisa_kev(self, data) -> list[IntelligenceItem]:
        # newest additions first, so the per-source cap never keeps the oldest rows of a feed that grows at the tail
        vulns = sorted(data.get("vulnerabilities", []), key=lambda v: v.get("dateAdded") or "", reverse=True)
        items = []
        for v in vulns[:MAX_FEED_ITEMS_PER_SOURCE]:
            cve_id = v.get("cveID", "")
            title = f"{cve_id}: {v.get('vulnerabilityName', '')}".strip(": ")
            # dueDate (the remediation deadline) and the affected product used to be dropped here
            summary = forward_dates.kev_summary(v)
            url = f"https://nvd.nist.gov/vuln/detail/{cve_id}" if cve_id else self.source.url
            published = self._parse_iso(v.get("dateAdded"))
            items.append(self._make_item(title, summary, url, published, provenance=prov.api_provenance(
                published=published, endpoint=self.source.api_endpoint or self.source.url, date_only=True, explicit_publication_date=True,
                label="catalogue_addition")))   # dateAdded dates the KEV catalogue ENTRY (verified, day precision), not the CVE's disclosure
        return items

    def _parse_nvd(self, data) -> list[IntelligenceItem]:
        vulns = data.get("vulnerabilities", [])
        items = []
        # newest first: the API returns oldest-first, so slicing the head kept the same oldest rows every run
        vulns = sorted(vulns, key=lambda v: (v.get("cve", {}).get("published") or ""), reverse=True)
        for v in vulns[:NVD_MAX_ITEMS_PER_RUN]:
            cve = v.get("cve", {})
            cve_id = cve.get("id", "")
            desc = next(
                (d.get("value") for d in cve.get("descriptions", []) if d.get("lang") == "en"),
                None,
            )
            url = f"https://nvd.nist.gov/vuln/detail/{cve_id}" if cve_id else self.source.url
            published = self._parse_iso(cve.get("published"))
            if published is not None and published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)      # NVD timestamps carry no offset and are UTC
            items.append(self._make_item(cve_id or "NVD CVE", desc, url, published))
        return items

    def _parse_msrc(self, data) -> list[IntelligenceItem]:
        # The list holds CBL-Mariner release notes back to 1999 that are re-touched constantly; sorting by CurrentReleaseDate
        # surfaced those instead of the monthly security updates. Keep security updates only, newest initial release first.
        updates = [u for u in data.get("value", []) if forward_dates.msrc_is_security_update(u)]
        updates = sorted(updates, key=lambda u: u.get("InitialReleaseDate") or "", reverse=True)
        items = []
        today = datetime.now(timezone.utc).date()
        for n, u in enumerate(updates[:MAX_FEED_ITEMS_PER_SOURCE]):
            title = u.get("DocumentTitle") or u.get("Alias") or "MSRC Security Update"
            url = u.get("CvrfUrl") or self.source.url
            published = self._parse_iso(u.get("InitialReleaseDate") or u.get("CurrentReleaseDate"))
            summary = forward_dates.msrc_summary(u, next_release_from=today if n == 0 else None)
            items.append(self._make_item(title, summary or None, url, published))
        return items

    def _collect_endoflife(self, endpoint: str) -> list[IntelligenceItem]:
        """endoflife.date v1: one GET per product slug (bounded list), dated end-of-life / end-of-support milestones ahead.

        `endpoint` is the products base (https://endoflife.date/api/v1/products). Slugs come from OR_INTEL_ENDOFLIFE_PRODUCTS
        (comma separated) or forward_dates.DEFAULT_PRODUCTS. A slug that 404s is skipped; all failing is an error.
        """
        import os
        slugs = [s.strip() for s in os.getenv("OR_INTEL_ENDOFLIFE_PRODUCTS", "").split(",") if s.strip()] \
            or list(forward_dates.DEFAULT_PRODUCTS)
        today = datetime.now(timezone.utc).date()
        items, ok = [], 0
        for slug in slugs:
            try:
                payload = self._fetch_json(f"{endpoint.rstrip('/')}/{slug}")
            except RuntimeError as exc:
                log.warning("[endoflife] %s skipped: %s", slug, exc)
                continue
            if not isinstance(payload, dict):
                continue
            ok += 1
            for rec in forward_dates.endoflife_items(payload, today):
                items.append(self._make_item(rec["title"], rec["summary"], rec["url"], None))
        if not ok:
            raise RuntimeError(f"No endoflife.date product payload returned from {endpoint}")
        return items[:MAX_FEED_ITEMS_PER_SOURCE * 4]

    def _parse_statuspage_incidents(self, data) -> list[IntelligenceItem]:
        """Generic Statuspage.io `/api/v2/incidents.json` shape.

        2026-08-10 (Cloudflare Status noise fix): this JSON endpoint carries a
        genuine severity field — `impact`: none | minor | major | critical —
        that the RSS/Atom variant of the same feed (`history.atom`) discards
        entirely (confirmed by diffing the two live: the Atom feed has no
        impact/severity field anywhere, only title + free-text status-update
        prose). Captured here as a `[Impact: <level>]` tag prefixed onto
        raw_summary, plus the real affected-component names from
        incident_updates[].affected_components — both genuine feed data, not
        a guessed keyword list. filter.py's should_suppress() reads this tag
        to keep only major/critical incidents (genuinely widespread) flowing
        into scoring/the exec summary, while none/minor incidents (the
        single-component or single-region "blips" — e.g. "R2 Availability
        Issues", "Network Performance Issues in Istanbul") stay ingested for
        audit trail but suppressed=true, same convention as the scheduled-
        maintenance suppression rule above.

        Live-checked against Cloudflare's actual incidents.json 2026-08-10:
        of the 50 most recent incidents, impact was minor=40, none=8,
        major=2, critical=0.
        """
        incidents = data.get("incidents", [])
        items = []
        for inc in incidents[:MAX_FEED_ITEMS_PER_SOURCE]:
            impact = (inc.get("impact") or "unknown").strip().lower()
            title = f"{self.source.source_name}: {inc.get('name', 'Incident')} ({inc.get('status', '')})"
            updates = inc.get("incident_updates") or []
            body = updates[0].get("body") if updates else None
            components = sorted({
                c.get("name") for u in updates for c in (u.get("affected_components") or [])
                if c.get("name")
            })
            comp_note = f" Affected: {', '.join(components)}." if components else ""
            summary = f"[Impact: {impact}]{comp_note} {body or ''}".strip()
            # 2026-08-31 (GitHub Status noise investigation): was
            # inc.get("shortlink") — confirmed live against GitHub's real
            # incidents.json that `shortlink` is NOT a stable per-incident
            # identifier (a fresh stspg.io redirect, different value seen
            # across separate polls of the *same* incident). scheduler.py's
            # ingestion loop dedups on canonical_url before insert, so an
            # unstable URL here silently defeated that dedup: the same
            # incident's investigating -> monitoring -> resolved lifecycle
            # updates each landed as a brand-new, fully-scored row instead
            # of one row updating in place. `id` (e.g. "5bn0vk444m1w") is
            # the feed's genuine stable identifier - building the URL from
            # it (matching the format githubstatus.com's own permalinks
            # already use) makes canonical_url stable across polls, so
            # scheduler.py's existing dedup actually catches repeat status
            # updates of the same incident.
            url = (
                f"{self.source.url.rstrip('/')}/incidents/{inc['id']}"
                if inc.get("id") else (inc.get("shortlink") or self.source.url)
            )
            published = self._parse_iso(inc.get("created_at"))
            items.append(self._make_item(title, summary, url, published))
        return items

    def _parse_statuspage_maintenances(self, data) -> list[IntelligenceItem]:
        """Statuspage `/api/v2/scheduled-maintenances.json`: one item per not-yet-completed window, with the window written into the summary."""
        from intelligence.ingestion import maintenance_parsers
        items = []
        for r in maintenance_parsers.statuspage_maintenance_records(data, self.source.source_name, self.source.url)[:MAX_FEED_ITEMS_PER_SOURCE]:
            items.append(self._make_item(f"{self.source.source_name}: {r['raw_title']}", r["raw_summary"], r["canonical_url"], self._parse_iso(r["published_at"])))
        return items

    def _parse_gcp_incidents(self, data) -> list[IntelligenceItem]:
        """Google Cloud Status `status.cloud.google.com/incidents.json` shape.

        2026-08-10 (source-coverage expansion): NOT a Statuspage.io feed —
        Google runs its own custom status-dashboard backend, despite living
        at a similarly-named `/incidents.json` URL. Confirmed live by diffing
        the shape against Cloudflare/GitHub/Akamai/etc: the response is a
        bare JSON array (no `{"incidents": [...]}` wrapper), and each
        incident carries `severity` (low | medium | high | critical) and
        `status_impact` (SERVICE_INFORMATION | SERVICE_DISRUPTION |
        SERVICE_OUTAGE) — two independent real severity axes, not a single
        `impact` field.

        Mapped deliberately (not a blind copy of the Statuspage vocabulary)
        onto the same `[Impact: <level>]` tag filter.py already suppresses
        on, so the existing none/minor/major/critical suppression rule
        (status_page_low_impact_*, see filter.py) applies unchanged:
          - SERVICE_INFORMATION -> none      (informational notice, not a
                                               real disruption)
          - SERVICE_OUTAGE      -> critical  (a full outage is always
                                               high-signal, regardless of
                                               GCP's own severity label)
          - SERVICE_DISRUPTION  -> major if severity in (high, critical)
                                    else minor
          - unrecognized status_impact -> derived from severity alone
                                           (critical->critical, high->major,
                                            medium/low->minor, else
                                            "unknown" — fails open, i.e. not
                                            suppressed, same convention as
                                            _parse_statuspage_incidents)
        """
        incidents = data if isinstance(data, list) else data.get("incidents", [])
        items = []
        for inc in incidents[:MAX_FEED_ITEMS_PER_SOURCE]:
            severity = (inc.get("severity") or "").strip().lower()
            status_impact = (inc.get("status_impact") or "").strip().upper()

            if status_impact == "SERVICE_INFORMATION":
                impact = "none"
            elif status_impact == "SERVICE_OUTAGE":
                impact = "critical"
            elif status_impact == "SERVICE_DISRUPTION":
                impact = "major" if severity in ("high", "critical") else "minor"
            elif severity == "critical":
                impact = "critical"
            elif severity == "high":
                impact = "major"
            elif severity in ("medium", "low"):
                impact = "minor"
            else:
                impact = "unknown"

            service_name = inc.get("service_name") or "Google Cloud"
            desc = (inc.get("external_desc") or "").strip()
            status_word = "resolved" if inc.get("end") else "ongoing"
            headline = desc[:140] + ("…" if len(desc) > 140 else "")
            title = f"{self.source.source_name}: {service_name} — {headline} ({status_word})"

            products = sorted({
                p.get("title") for p in (inc.get("affected_products") or []) if p.get("title")
            })
            comp_note = f" Affected: {', '.join(products)}." if products else ""
            summary = f"[Impact: {impact}]{comp_note} {desc[:1000]}".strip()

            uri = inc.get("uri") or ""
            url = f"https://status.cloud.google.com/{uri}" if uri else self.source.url

            published = self._parse_iso(inc.get("created") or inc.get("begin"))
            items.append(self._make_item(title, summary, url, published))
        return items

    def _parse_vicemergency(self, data) -> list[IntelligenceItem]:
        """VicEmergency (Emergency Management Victoria) `getIncidentJSON` feed.

        Real shape confirmed live 2026-07-18: {"results": [{incidentNo,
        incidentType, incidentLocation, incidentStatus, incidentSize, name,
        category1, category2, agency, municipality, lastUpdatedDt (epoch ms),
        originDateTime ("DD/MM/YYYY HH:MM:SS"), ...}]}. There is no
        summary/description/url/link field anywhere in this schema — that's
        why _parse_generic() silently produced a title (matching on `name`)
        but left raw_summary/canonical_url null for every VicEmergency event.
        """
        results = data.get("results", []) if isinstance(data, dict) else []
        items = []
        for inc in results[:MAX_FEED_ITEMS_PER_SOURCE]:
            incident_type = inc.get("incidentType") or "Incident"
            location = inc.get("incidentLocation") or inc.get("name") or "unknown location"
            title = f"{incident_type.title()} — {location}"

            summary_parts = [
                f"Status: {inc['incidentStatus']}" if inc.get("incidentStatus") else None,
                f"Size: {inc['incidentSize']}" if inc.get("incidentSize") else None,
                f"Agency: {inc['agency']}" if inc.get("agency") else None,
                f"Municipality: {inc['municipality']}" if inc.get("municipality") else None,
            ]
            summary = " | ".join(p for p in summary_parts if p) or None

            # No per-incident deep link exists in this feed — fall back to the
            # source's general public page, the same pattern _parse_servicenow
            # and _parse_msrc use above when no true incident-level URL exists.
            url = self.source.url

            last_updated_ms = inc.get("lastUpdatedDt")
            if isinstance(last_updated_ms, (int, float)) and last_updated_ms > 0:
                published = datetime.fromtimestamp(last_updated_ms / 1000, tz=timezone.utc)
            else:
                published = self._parse_vicemergency_datetime(inc.get("originDateTime"))

            items.append(self._make_item(title, summary, url, published))
        return items

    def _parse_vicemergency_datetime(self, val) -> datetime | None:
        """VicEmergency timestamps are DD/MM/YYYY HH:MM:SS (Australian order), not ISO."""
        if not val:
            return None
        try:
            return datetime.strptime(val, "%d/%m/%Y %H:%M:%S").replace(tzinfo=timezone.utc)
        except Exception as exc:  # noqa: BLE001 - unparseable/unexpected timestamp format; caller treats None as "no timestamp available"
            log.debug("[api_adapter] VicEmergency timestamp %r unparseable: %s", val, exc)
            return None

    def _validate_content(self, items):
        incomplete = getattr(self, "_incomplete", None)
        return (False, incomplete) if incomplete else super()._validate_content(items)

    def _parse_legislation(self, data) -> list[IntelligenceItem]:
        """Federal Register of Legislation versions: {"value": [{titleId, name, start, registeredAt}]}. An item is dated by when it was
        registered; its commencement is stated separately and may still be ahead. Without a registration date the commencement dates
        it, as before, and one still ahead is left out."""
        now = datetime.now(timezone.utc)
        window = timedelta(days=_LEGISLATION_DAYS)
        records = (data.get("value") or []) if isinstance(data, dict) else []
        matches = data.get("@odata.count") if isinstance(data, dict) else None
        if isinstance(matches, int) and matches > len(records):
            self._incomplete = f"the register returned {len(records)} of {matches} matching versions"
        found = []
        for record in records:
            if not isinstance(record, dict):
                continue
            title_id, name = str(record.get("titleId") or ""), str(record.get("name") or "").strip()
            start, registered = self._parse_iso(record.get("start")), self._parse_iso(record.get("registeredAt"))
            if not name or not _TITLE_ID.fullmatch(title_id) or not start:
                continue
            if registered:
                registered = registered if registered.tzinfo else registered.replace(tzinfo=_CANBERRA)
            commences = start.date().isoformat()
            start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
            newly_registered = bool(registered) and timedelta(0) <= now - registered <= window
            if not newly_registered and not timedelta(0) <= now - start <= window:
                continue
            summary = (f"Register version registered {registered.date().isoformat()}; commencement {commences}." if registered
                       else f"Register version in force from {commences}.")
            found.append((registered or start, title_id, name, summary))
        if len(found) > MAX_FEED_ITEMS_PER_SOURCE and not getattr(self, "_incomplete", None):     # a lowered limit must not cut silently
            self._incomplete = f"the item limit kept {MAX_FEED_ITEMS_PER_SOURCE} of {len(found)} recent versions"
        return [self._make_item(name, summary, f"https://www.legislation.gov.au/{title_id}", published)
                for published, title_id, name, summary in sorted(found, reverse=True)[:MAX_FEED_ITEMS_PER_SOURCE]]

    def _parse_generic(self, data) -> list[IntelligenceItem]:
        """Best-effort extraction from unknown JSON shape."""
        candidates = []
        if isinstance(data, list):
            candidates = data
        elif isinstance(data, dict):
            for key in ("items", "incidents", "events", "results", "data", "entries"):
                if isinstance(data.get(key), list):
                    candidates = data[key]
                    break

        items = []
        for obj in candidates[:MAX_FEED_ITEMS_PER_SOURCE]:
            if not isinstance(obj, dict):
                continue
            title = (obj.get("title") or obj.get("name") or
                     obj.get("headline") or obj.get("subject") or "")
            if not title:
                continue
            summary = (obj.get("summary") or obj.get("description") or
                       obj.get("body") or obj.get("content") or "")
            url = obj.get("url") or obj.get("link") or obj.get("href")
            published = self._parse_iso(obj.get("published_at") or obj.get("created_at") or obj.get("date"))
            items.append(self._make_item(str(title), str(summary) or None, url, published))
        return items

    def _parse_iso(self, val) -> datetime | None:
        if not val:
            return None
        if isinstance(val, (int, float)):
            try:
                return datetime.fromtimestamp(val / 1000 if val > 1e10 else val, tz=timezone.utc)
            except Exception as exc:  # noqa: BLE001 - out-of-range/invalid numeric timestamp; caller treats None as "no timestamp available"
                log.debug("[api_adapter] Numeric timestamp %r unparseable: %s", val, exc)
                return None
        try:
            return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        except Exception as exc:  # noqa: BLE001 - unparseable/unexpected ISO-ish timestamp string; caller treats None as "no timestamp available"
            log.debug("[api_adapter] ISO-ish timestamp %r unparseable: %s", val, exc)
            return None
