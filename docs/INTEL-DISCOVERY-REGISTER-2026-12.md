# Intelligence Discovery Register — December 2026

Status: discovery and handover only. No platform code, sources or configuration were changed.
Date of research: 2026-12-03.

## How to read the verification tags

- **[V-page]** a page was read directly this session.
- **[V-search]** confirmed only by a search snippet. Treat as likely, not proven.
- **[A]** assumption or untested. Needs a technical check before it is relied on.

Most endpoints below were not called live. None should go into production without the validation step listed.

---

## 0. What the platform already has

Checked against `tools/intelligence/seed_source_registry.py` and `intelligence/ingestion/`. Presence in the seed registry does not prove a source is producing data today. A health check is recommended (see 3.1).

**Energy and utilities**
- AEMO Market Notices via the `MARKET_NOTICE` report endpoint (`api_adapter.py`, AU-CI-001). Active.
- AEMO NEMWeb Market Notices scraper. **Deactivated 2026-11-06 by the Captain.** The scraper kept the first 20 links of an oldest-first directory listing and ingested notices about two months stale. Reactivation needs newest-first selection.
- Geoscience Australia earthquakes (AU-EM-005).

**Telecommunications**
- Optus statutory outage register, read through Firecrawl once a day.
- Vocus, OptiComm and Node1 outage registers as CSV (`outage_registers.py`).
- Telstra network-status page. **Inactive.** Telstra's current page needs an address lookup or Telstra ID sign-in, so the platform treats it as having no public machine-readable outage feed (investigation dated 2026-07-08).
- Downdetector signal for Telstra, Optus, TPG, Vodafone, iiNet, Aussie Broadband, NBN Co and others.

**Transport**
- Live Traffic NSW hazards (`livetraffic_hazards.py`).
- TransLink South East Queensland GTFS-realtime alerts (`translink_alerts.py`).
- Google Cloud status (`incidents.json`), AWS Sydney EC2 RSS, Azure status RSS.

**Hazards and emergencies**
- BoM warning XML feeds IDZ00054 to IDZ00085 (`emergency_alert_adapters/bom_warnings.py`).
- RFS NSW, ESA ACT, Emergency Victoria, WA Emergency, Queensland bushfire feed.
- WMO CAP alerts for `au-bom-en`.
- NASA FIRMS is referenced in about 19 files. Ingestion status not checked.

**Cyber and other**
- CISA ICS advisories, MSRC exploited flags, NVD.
- ACMA media releases (`acma_media_releases.py`).
- Planned-maintenance parsers for government and critical-infrastructure status pages.
- Uptime Kuma direct probes.

---

## 1. Headline findings

1. **The largest telecom blind spot is Telstra and TPG, not the smaller carriers.** The ACMA outage-register rules took effect on 30 June 2026. They require telcos to publish registers of resolved major and significant local outages, covering outages resolved on or after 31 March 2026 [V-search: acma.gov.au]. If Telstra and TPG publish these in a machine-readable form, the same pattern used for Optus and Vocus closes the gap. Whether they do is unverified.
2. **Independent observation beats vendor self-reporting.** Every cloud and telco status feed on the platform is self-reported by the provider. Adding an observed signal, such as Cloudflare Radar traffic anomalies, gives an earlier and independent check. The token and free-tier terms are unverified.
3. **Exposure data would turn hazard feeds into cross-sector intelligence.** Geoscience Australia's Australian Exposure Information Platform (AEIP) links to an API for exposure information within a chosen area. Overlaying hazard warnings and outages on exposure data would show which infrastructure a warning touches. The API documentation was not retrieved.
4. **Trade-disruption early warning is missing and cheap.** IMF PortWatch publishes daily chokepoint transit data through a public ArcGIS endpoint. Its figures come from AIS data and are uncertain, so it is a proxy, not proof.
5. **Silent sources are a risk.** The NEMWeb failure was a source that returned valid output that was stale. This is a platform-wide risk, not an AEMO-only one.

---

## 2. Immediate opportunities

Free, low effort, and licence-clean unless marked otherwise. Priority: P1 is high intelligence value for the gap it fills.

| # | Source | Domain | Early-warning value | Access and permitted use | Priority |
|---|---|---|---|---|---|
| 2.1 | **Telstra and TPG statutory outage registers** (under ACMA rules) | Telecoms | Closes the largest telecom blind spot. Gives resolved-outage history. | Publication is required by the ACMA rules [V-search]. Each carrier's terms and format are [A]. | P1 |
| 2.2 | **Federal Register of Legislation API** (legislation.gov.au) | Regulatory change | Early sight of instruments across portfolios, including infrastructure, telecoms, energy and cyber. Extends the platform's strength in financial regulation. | No API key. JSON output. Free. Commercial reuse allowed under the Register's reuse policy. Described as live but subject to change [V-search]. Endpoint paths [A]: read the API documentation first. | P1 |
| 2.3 | **AEMO NEMWeb, newest-first reactivation** (or use the active MARKET_NOTICE API) | Energy | Market notices, dispatch and pricing signals. The energy backbone. | NEMWeb is AEMO's open bulk-data channel, no key required [V-search]. AEMO's copyright notice applies, so check it before redistributing. | P1 |
| 2.4 | **AEMO Gas Bulletin Board data** | Gas | Pipeline deliveries and 7-day forecast deliveries, which show supply stress. | Public dashboard with downloadable tables [V-search]. The claim that AEMO publishes the reports through RESTful APIs is [A]. | P2 |
| 2.5 | **BoM state warning XML feeds** (already referenced) | Physical hazards | Land and marine warnings for every state, including fire, flood, severe thunderstorm and tropical cyclone. | Free for personal and non-commercial use only. Attribution and direct link-through required. No intermediate page allowed. Not to be used as the sole source during warning events [V-page: bom.gov.au/rss]. | P1 (already in place, licence to confirm) |
| 2.6 | **IMF PortWatch** (ArcGIS FeatureServer) | Shipping, trade, chokepoints | Daily chokepoint transit counts and estimated trade volumes. Transmission pathway into Australian supply chains. | Free public access [V-search]. Returns 1,000 records per call, so pagination is needed. Confirm terms on the IMF site. Also published on HDX. | P2 |
| 2.7 | **Cloudflare Radar Outage Center API** (`/radar/annotations/outages`, traffic anomalies) | Internet and ISP outages | Observed, not self-reported, outage signal by country and autonomous system. Independent check on telco status. | Requires an API token, sent as a bearer header [V-search]. Free tier and rate limits [A]. Filter by location to isolate Australia. | P2 |
| 2.8 | **Transport for NSW GTFS-realtime alerts** (`api.transport.nsw.gov.au/v2/gtfs/alerts`) | Rail, bus, ferry, light rail | Service disruption across NSW public transport. | Open Data Hub registration and an API key [V-search]. Whether the key is free and what its quota is [A]. Check the existing Live Traffic NSW and TransLink adapters before adding this. | P2 |

**Licence note for 2.5.** The Bureau's RSS terms say the service is for personal and non-commercial use [V-page]. This platform's output (PDB and intelligence products) may not be non-commercial use. The Captain should decide how the platform treats these feeds. Until then, keep the link-through to bom.gov.au and never present the feed as the sole source.

---

## 3. Low-effort capability improvements

**3.1 Freshness monitors for "active but silent" sources.** The NEMWeb case shows that a source can return HTTP 200 and valid-looking output while being weeks old. Add a rule that flags any source whose newest item is older than its `useful_life_days` or `content_expectation`. This is a small change that prevents a repeat of the NEMWeb problem. It would also catch the Telstra page, which returns "no outages" text indistinguishable from a real quiet period.

**3.2 Add the other Australian cloud regions.** The registry covers AWS Sydney (ap-southeast-2). Add the Azure Australian regions and Google Cloud's Australian regions for Sydney and Melbourne. Region names and feed paths are [A] and need checking against each provider's status documentation.

**3.3 Pair vendor status with observed signals.** For each cloud and telco source, record two things: what the provider says, and what an independent measure shows (Downdetector, Uptime Kuma, Cloudflare Radar). Agreement or divergence between them is a useful analytical signal in itself.

**3.4 Airport disruption.** No public machine-readable disruption feed was found for Sydney or Melbourne airports [V-search]. Airservices Australia's monthly Australian Aviation Network Overview PDF is a useful reference for delay trends. It is copyrighted and needs written permission for reproduction beyond fair use, so read it by hand. Do not automate it without permission, and do not request bespoke permissions.

---

## 4. Opportunities that need technical validation

**4.1 Geoscience Australia AEIP exposure API.** Read the API documentation, then check which exposure layers are available, the licence and the request limits. Validation: take one current BoM warning polygon and count the exposed assets it intersects.

**4.2 NASA FIRMS active fire data.** Global feeds are reported with about a three-hour latency for Australia [V-search]. A free MAP_KEY is needed for area and data-availability endpoints. The platform already references FIRMS in about 19 files, so check whether it is ingested before building anything. Limits: a detection is a thermal anomaly, not an incident. Smoke and cloud cover cause misses. Validation: compare detections against an RFS incident in the same window.

**4.3 Copernicus Data Space Ecosystem (Sentinel-1 radar and Sentinel-2 optical).** Free for users with an account, with access tokens and quotas [V-search]. Sentinel-1 radar can see flood water through cloud, but it needs heavy processing. Australian coverage and any Geoscience Australia flood products are [A]. Validation: pick one flood event from the BoM warning feed and check whether a usable scene exists within 48 hours.

**4.4 Submarine cable dependency map.** The Geoscience Australia 2021 cable-locations dataset is on data.gov.au under CC BY 4.0 [V-search]. The ACMA landing map is for general advice only. No Australia-specific public fault feed was found. The TeleGeography map is free to view, but its reuse terms are [A]. Use this as a static dependency layer, not an early-warning source. The figure of 16 privately operated cables comes from one secondary source and is unverified.

**4.5 BoM space weather service** (`sws-data.sws.bom.gov.au`). It appeared in search results [V-search only]. Geomagnetic storms can affect GNSS, HF radio and grid operations. Validate the endpoint and licence before any design work.

**4.6 Carrier register parsing.** Once Telstra and TPG register formats are known (2.1), check whether the existing `outage_registers.py` pattern fits them. Validation: check whether the Telstra outage of 8 July 2026, referenced in the Triple Zero Custodian progress report, appears in Telstra's register.

---

## 5. Longer-term strategic capabilities

**5.1 Dependency and concentration graph.** Link carriers, cloud regions, substations, rail corridors and cable landings into one graph. Use it for concentration analysis and cascade scenarios. Inputs are the exposure data (4.1), the outage registers (2.1) and cable locations (4.4). Method: dependency mapping and concentration measures, not predictions.

**5.2 Hazard-to-impact chain.** Geoscience Australia's National Hazard Impact and Risk Service (NHIRS) produces impact forecasts triggered by a BoM tropical cyclone track or a ShakeMap [V-search]. If access is open, it adds a forecast-impact step between a hazard warning and infrastructure exposure. Access terms are [A].

**5.3 A base-rate incident archive.** Statutory outage registers, if they are complete, give a consistent history of outages with start and resolution dates. Over time that supports base rates and forecast evaluation, such as Brier scores on the platform's own predictions.

**5.4 Analytical methods to adopt.** These are public, widely used methods. They were not re-verified this session.
- Analysis of Competing Hypotheses, for contested judgements.
- Indicators and warnings lists, written as observable precursors for each risk.
- Horizon scanning, on a fixed review cycle.
- Explicit probability language and confidence grading in products.
- Forecast evaluation against outcomes.

---

## 6. Should not be pursued

- **The unofficial BoM API** (`api.weather.bom.gov.au`). It is reverse-engineered, and the Bureau's own header says it must not be used without express permission.
- **The AEMO dashboard JSON endpoints.** They are undocumented and described only by a third-party catalogue. They could change without notice. Use the documented NEMWeb and MARKET_NOTICE sources instead.
- **Automated ingestion of the Airservices monthly reports.** The reports are copyrighted and need written permission. The brief forbids requesting bespoke permissions, so the reports stay as reference reading.
- **Scraping Telstra's address-lookup or sign-in pages.** They require authentication or a per-address query, and they are not a permitted feed.
- **Recommending paid services.** No paid source was assessed. Any future paid source needs a stated intelligence value first.

---

## 7. Gaps not resolved this session

- Parliament of Australia bills feed or API: none found.
- data.gov.au catalogue API: not verified.
- Airport disruption feeds: none found.
- Whether Telstra and TPG have published registers under the ACMA rules: unverified.
- Cloudflare Radar free tier and limits: unverified.
- Transport for NSW key cost and quota: unverified.
- AEMO Gas Bulletin Board API: unverified.
- Sentinel and FIRMS Australian coverage and key limits: unverified beyond the summaries above.
- The Bigdata and other connector servers in this session failed to connect (proxy 403). Their coverage was not assessed.

---

## 8. Handover summary

**Immediate (P1):** 2.1 Telstra and TPG registers, 2.2 Federal Register API, 2.3 NEMWeb newest-first fix, 2.5 BoM licence decision.

**Low-effort improvements:** 3.1 freshness monitors (highest value per effort), 3.2 Australian cloud regions, 3.3 pairing vendor status with observed signals, 3.4 airport reference reading.

**Needs technical validation:** 4.1 AEIP exposure API, 4.2 FIRMS status check, 4.3 Copernicus flood scenes, 4.4 cable layer, 4.5 space weather, 4.6 carrier register format.

**Longer-term:** 5.1 dependency graph, 5.2 hazard-to-impact chain, 5.3 incident archive, 5.4 analytical methods.

**Do not pursue:** section 6.

Priority order by intelligence value: 2.1, then 3.1 (protects the existing sources), then 2.2, 2.3, 4.1, 2.7, 2.6.
