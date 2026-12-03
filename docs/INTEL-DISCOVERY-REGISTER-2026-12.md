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

---

## 9. Phase 2: broader intelligence universe (2026-12-03, progressive)

Captain's direction: the platform is for private, personal, non-commercial intelligence, education and awareness. Bureau of Meteorology feeds are within that boundary, subject to their attribution and direct-link conditions. The register was too weighted towards government and infrastructure. This section starts the broader scope. It is progressive, so later batches will extend it rather than start a new document.

Tags are the same as before. Feed URLs marked [V-search] appeared in search results but were not fetched. Each needs a live check before it is wired in.

### 9.1 Feed sources

| Domain | Source | Feed or access | Frequency | Access | Signal value | Tag |
|---|---|---|---|---|---|---|
| Cyber journalism | Krebs on Security | `https://krebsonsecurity.com/feed` | Several per week | Public feed | Breach, fraud and supplier-compromise narratives with depth | [V-search] |
| Cyber journalism | BleepingComputer | `https://www.bleepingcomputer.com/feed/` | Daily | Public feed | Fast vulnerability and exploit coverage | [A] |
| Cyber journalism | The Record (Recorded Future News) | `https://therecord.media/feed` | Daily | Public feed | Government and policy angle on cyber | [A] |
| Strategy, Indo-Pacific | ASPI The Strategist | `https://www.aspistrategist.org.au/rssfeed/` | Several per week | Public feed | Australian defence and strategic commentary; alternative framing | [V-search] |
| Think tank | Lowy Institute | No official feed. A third-party tool builds one from `lowyinstitute.org/publications` | Irregular | Build-your-own would mean polling a public page. Check terms first. | Foreign policy and Australian strategy | [V-search] |
| Think tank | Chatham House | Not found | , | , | Geopolitics | Gap |
| Academic preprints | arXiv category feeds | `https://rss.arxiv.org/rss/<category>` and `/atom/`. The query API returns Atom with no auth. | Daily, midnight US Eastern | Public, under arXiv terms | Early research on systems, security, economics and complexity | [V-search] |
| General news | BBC News | `https://feeds.bbci.co.uk/news/rss.xml` and `/news/world/rss.xml` | Continuous | Public feed. BBC's own feed list page is out of date (2011). | Broad world coverage, useful as a baseline | [V-search] |
| Financial stability | RBA Financial Stability Review feed | `https://www.rba.gov.au/rss/` lists subscribe links. A third-party cites `rss-cb-fsr.xml`, which it says had not posted in seven months. | Half-yearly for FSR | Public | Australian systemic risk framing | [V-search] |
| Financial stability (EU) | ESRB | `https://www.esrb.europa.eu/rss` | Per publication | Public | Macroprudential framing, EU | [V-search] |
| Research (US) | Federal Reserve Board research feeds | `https://federalreserve.gov/feeds` (working papers, FEDS Notes) | Per publication | Public | Economic and financial research | [V-search] |
| Hazards | BoM warning feeds | Section 2.5 | Continuous | Personal, non-commercial, attribution and link-through | Unchanged | [V-page] |

**Gaps still open:** Reuters, Al Jazeera and ABC News Australia feed URLs were not found. Telecompaper appears in a feed directory, but its URL is unverified. Light Reading and Capacity Media feed URLs were not found. APRA and ECB feeds were not found. Chatham House was not found.

**Licence note for all publisher feeds.** Use headlines, summaries and links only. Do not republish full text. Keep attribution and links back to source. Check each publisher's feed terms before automated polling.

### 9.2 Signal tiers (brief item 2)

Classify every item into one of four tiers. Only the last two need model or human attention.

1. **Raw:** any item from any feed. Stored and deduplicated.
2. **Relevant:** matches a watch entity, term or source-specific rule. Deterministic matching only.
3. **Developing:** at least two independent sources, or a repeated entity within a time window.
4. **Investigation-worthy:** a contradiction between sources, a magnitude far above baseline, a first-time entity, or a regulator or supplier action.

**Signal types to watch for:**
- **Emerging development.** A new entity appears in two or more sources within 24 hours.
- **Weak signal.** A low-volume term rises against its own 30-day baseline in long-tail feeds.
- **Threat behaviour change.** Rising mention rate of a vulnerability class, exploit or threat actor, against baseline.
- **Corporate or supplier distress.** Keywords such as insolvency, administration, going concern, covenant breach, rating downgrade or delisting. Validate against ASX and ASIC sources before trusting it (not yet verified).
- **Emerging dependency.** A new vendor or platform named in several unrelated outages or breaches.
- **Cross-sector and transmission.** One event touching two sectors within a short window, such as a shipping disruption that also appears in energy or supplier coverage.
- **Contradiction.** Two credible sources disagree on the same fact. Often the most useful signal.
- **Dissent.** A think-tank or academic critique of a judgement the platform has already published. This tests existing assumptions.

### 9.3 Continuous collection (brief item 3)

- **Poll cadence.** Security and status feeds every 5 to 15 minutes. General news every 15 to 30 minutes. Research feeds once a day, or when the feed publishes. Regulatory registers hourly. Adjust after observing each feed's real update rate.
- **Conditional requests.** Use `ETag` and `If-Modified-Since` so unchanged feeds cost almost nothing. Respect the feed's own `ttl` element where present.
- **Incremental processing.** Store a hash of each item's canonical link and normalised title. Skip anything already seen.
- **Freshness.** Each source gets an expected maximum gap between items, and alarms when it is exceeded. This is section 3.1 applied to feeds.
- **Clustering.** Group items by shared entity and time window using TF-IDF or MinHash similarity. Entirely deterministic, with no model calls.
- **Correlation.** Count entity co-occurrence across sectors within 24 hours, and score each count against its 30-day baseline (for example, a Poisson surprise score).

All of this is design only. No code was written and nothing in the platform was changed.

### 9.4 Efficient escalation (brief item 5)

- **Stage 0, free and local.** Parse, deduplicate, apply keyword and entity dictionaries, and weight by source reliability. Most items should stop here.
- **Stage 1, local and cheap.** Clustering and baseline surprise scoring.
- **Stage 2, selective and metered.** Only clusters crossing a threshold get enrichment: a targeted fetch, a search, or a model summary. Set a daily budget cap.
- **Stage 3, human.** Investigation-worthy items go to the Captain's review.

Do not run a model call or a web search per article. The share of items reaching each stage is unmeasured and needs a measurement run before any budget is set.

### 9.5 Learning and challenge sources (brief item 4)

These are candidates to validate, not verified feeds.

- **Systemic risk and complex systems.** The Oxford ECI blog, where the PortWatch work comes from [A]. Santa Fe Institute news [A].
- **Foresight and horizon scanning.** UK Government Office for Science horizon-scanning guidance, a public method document [A].
- **Intelligence analysis.** CIA Center for the Study of Intelligence publications, including public tradecraft primers and Heuer's analysis of competing hypotheses [A]. Public methods, not verified this session.
- **Forecast evaluation.** Published work on scoring forecasts (Brier scores and calibration) [A]. Useful for measuring the platform's own judgements against outcomes.
- **Resilience and insurance.** Swiss Re Institute and Lloyd's publications on systemic and catastrophe risk [A].

### 9.6 Priorities (value, novelty, feasibility, cost)

- **P1.** Krebs on Security, ASPI Strategist and the RBA financial stability feed, after live checks. arXiv category feeds for two or three chosen areas. The staged escalation design in 9.4.
- **P2.** BBC world feed as a baseline, Federal Reserve research feeds, ESRB, and a Lowy build-your-own only if its terms allow.
- **P3.** Chatham House, Reuters, ABC News and Al Jazeera feed discovery. BleepingComputer and The Record once their URLs are confirmed.

### 9.7 Validation still required

- Fetch every [V-search] and [A] feed URL once, and record its format, item count and latest date.
- Confirm each publisher's feed terms before polling.
- Measure the share of items reaching each escalation stage before setting budgets.
- Verify the ASX and ASIC sources needed for the corporate-distress signal.
- Retain every outstanding validation item from sections 4 and 7.

---

## 10. Collection laboratory (2026-12-03)

Captain's direction: treat discovery as an experiment. Test collection methods against real events, and judge each channel by timeliness, originality, reliability, corroboration and cost. Hypotheses are labelled as such. The platform's production sources were not changed.

### 10.1 Live feed validation

| Feed | Result | Tag |
|---|---|---|
| RBA Financial Stability Review feed `rss-cb-fsr.xml` | HTTP 200, `text/xml`, 2 items, latest dated 2026-03-19 | [V-live] endpoint works. The feed is half-yearly, so the age is probably normal. |
| BleepingComputer `https://www.bleepingcomputer.com/feed/` | HTTP 200, `text/xml`, 15 items, latest 2026-12-03 09:06 GMT | [V-live] Live feed, high frequency |
| The Record `https://therecord.media/feed` | HTTP 200, `text/xml`, 5 items, latest 2026-12-02 21:30 GMT | [V-live] Live feed |
| ASPI Strategist `https://www.aspistrategist.org.au/rssfeed/` | HTTP 200, `application/rss+xml`, 10 items, latest 2026-12-03 04:32 +0000 | [V-live] Live feed |
| arXiv `https://rss.arxiv.org/rss/cs.CR` (cryptography and security) | HTTP 200, `application/rss+xml`, 55 items, latest 2026-12-03 00:00 -0500 | [V-live] Daily batch, as documented |
| BBC News world `https://feeds.bbci.co.uk/news/world/rss.xml` | HTTP 200, `text/xml`, 29 items, latest 2026-12-02 23:41 GMT | [V-live] Live feed |
| Krebs on Security `https://krebsonsecurity.com/feed` | HTTP 301 redirect, body empty when followed here | Not yet verified. Re-check the redirect target. |
| ESRB `https://www.esrb.europa.eu/rss` | HTTP 200, but returns an HTML page, not a feed (0 items) | Wrong endpoint. Find the feed link on the page. |
| Federal Reserve `https://federalreserve.gov/feeds` | HTTP 200, but returns an HTML page (0 items) | Wrong endpoint. The feed index page needs checking. |
| Telecompaper `https://www.telecompaper.com/rss` | HTTP 200, but returns an HTML page (0 items) | Wrong endpoint. Feed URL still unknown. |

**Earlier block:** the egress proxy refused these hosts until the allowlist change in this session (`CONNECT tunnel failed, response 403`). The change added the nine hosts to the `tjrhq` environment, applying to all future sessions on it. Production collection would need the same hosts allowlisted for each collector.

### 10.2 Experiments (desk-based, from search snippets)

The sources are search snippets, not timestamped article records. The timing below is approximate and conflicts are noted. The experiment is useful for showing where signals appear, not for exact lead times.

**Experiment A. Optus Triple Zero outage, 18 September 2025.**
- Onset: about 00:17 AEST (ACS timeline). The cause was a firewall upgrade.
- First carrier escalation: 15:17 AEST, Optus to Telstra's Triple Zero Incident Operations team. Telstra says it did not detect the outage that day (iTnews).
- First government notification: 14:45 AEST per the Department of Infrastructure. One postmortem gives a resolution time about 13:30, which conflicts with the Department's 14:52.
- Public stage: a press conference on Friday 19 September. Police were notified that evening.
- Finding: the first observable signal, call failures, existed about 14 hours before any public report. No channel in the seven-channel map gave an observed measure of Triple Zero call completion.
- Finding: the best timestamps came from institutional records. Estimates transcripts (aph.gov.au) surfaced the Optus email chain, and the Department's FOI release contained the notification record. These beat press reporting for timing.

**Experiment B. Telstra nationwide outage, 8 July 2026.**
- Onset: Telstra flagged it at about 04:30 AEST. ABC recorded a spike at about 05:00 AEST.
- Cascade within hours: rail communications, freight, EFTPOS and card payments, traffic lights, and some Triple Zero calls. Melbourne trains were affected.
- Downstream consequences appeared through transport and payments, not telco channels. Transport Victoria opened compensation for V/Line passengers.
- Secondary fault: the primary service was restored at about 16:00 on 8 July, but a Triple Zero call-routing fault was not fully resolved until 12:30 on 9 July. It only became clear that evening.
- Repetition: several aggregator pages (ground.news and similar) republished the same wire content. The consumer body ACCAN added compensation context.
- Finding: the secondary Triple Zero fault is a watch rule in its own right. A "fixed" announcement does not mean the risk has ended.

### 10.3 Channel assessment (seven channels)

| Channel | Best sources observed | What it caught | Gap |
|---|---|---|---|
| 1. Published | Carrier statements, ACCAN, wire services | Public stage, hours after onset | Heavy repetition across aggregators |
| 2. Observed | Downdetector-style crowd signal (in platform, gated). Network measurements (untested). | Not yet tested against either event | Highest-priority test. Access and terms first. |
| 3. Institutional | Estimates transcripts, FOI release, ACMA notices | Best-timestamped record of the Optus timeline | Slow. Published after the event. |
| 4. Indirect | Rail, transport and payments operators | Downstream consequences; possible early indicator | Untested as a leading indicator |
| 5. Emerging | Not tested in this round | , | , |
| 6. Historical | Outage registers, incident postmortem library | Conflicting times for the same event | Needs primary timestamps to resolve |
| 7. Developmental | ACS "behind the scenes" analysis, iTnews | Mechanism and operating-level detail, after the event | Late, so not for warning |

### 10.4 Collection combinations (hypotheses, n = 2)

These are hypotheses from two cases. They need more events before they can be relied on.

- **H1. Observed cluster.** Triple Zero or carrier crowd signal, plus transport status feeds, plus payments disruption reports. Hypothesis: this combination gives the earliest observed signal of a telco outage with cross-sector spread.
- **H2. Institutional timeline.** Estimates transcripts, FOI releases and regulator notices. Hypothesis: this is the most reliable record of who knew what and when. It is slow, and it does not give early warning.
- **H3. Mechanism after the fact.** Practitioner analysis and postmortems. Hypothesis: useful for education and for building the failure-mode library. Not for warning.

### 10.5 Experiments to run next

1. **Lead-time test.** For the 8 July 2026 event, compare the first crowd-signal spike, the first transport disruption entry and the first wire report. Requires access to the crowd signal under its existing terms.
2. **Timestamp capture.** For every feed, record both publication time and first-seen time. This is the measurement that answers "who was first" properly. It cannot be done from snippets.
3. **Transport status history.** Check the Victorian transport disruption records for 8 July, 05:00 to 08:00, if archived pages are available.
4. **Estimates record.** Check whether the platform already ingests aph.gov.au estimates transcripts. If it does not, that is an underused institutional channel.

### 10.6 Validation still required

- Timestamps for the first ABC and SBS reports on 8 July 2026, and the Department's notification record for Optus.
- The Downdetector hypothesis for both events, after confirming terms.
- Whether the collector's hosts can be allowlisted, and the approval route for that.
- Re-run section 9.7 validation for the feeds that were blocked (section 10.1).

---

## 11. Guiding question

**What could this platform tell us that we would not otherwise know, discover or think about?**

Every new source, method or finding in this register should be judged against it. Current answers, with their support:

- **Know (earlier):** the first observable signal of a telco outage (call failures, crowd reports, status changes) can precede public reporting by hours. The Optus case suggests about 14 hours. Support: one historical case, from snippets only. Needs timestamped testing.
- **Know (better):** official timelines are often inconsistent across sources, such as the Optus start time and resolution time. Reconciling them with timestamped institutional records is a real capability. Support: verified for the Optus case.
- **Discover (what conventional monitoring misses):** cross-sector cascades, such as a telco outage reaching rail communications, card payments and traffic signals. Support: observed in the Telstra case, not yet measured.
- **Discover (recovery-phase risk):** a "fixed" announcement can hide a secondary fault, as with the Triple Zero routing issue after 8 July 2026. Support: one case.
- **Think about (challenge):** dissent from think-tank and academic sources on existing judgements. Support: design only, not tested.

Gaps in the answer: the platform cannot yet show lead times, because feed timestamps are not captured. That is the first measurement to build.

---

## 12. Deep exploration batch 1 (2026-12-03)

Research-only. No platform code, source configuration or production system was changed. Sections are split into verified facts (from documentation), desk findings (from search snippets), untested opportunities and hypotheses.

### 12.0 Environment record and access limits

- **Change made earlier this session (user-requested):** nine feed hosts were added to the `tjrhq` environment allowlist: `krebsonsecurity.com`, `www.bleepingcomputer.com`, `therecord.media`, `www.aspistrategist.org.au`, `rss.arxiv.org`, `feeds.bbci.co.uk`, `www.esrb.europa.eu`, `www.federalreserve.gov`, `www.telecompaper.com`. The change applies to all future sessions on that environment.
- **Second change (user-authorised, same environment):** ten research and measurement hosts were added: `api.gdeltproject.org`, `api.openalex.org`, `api.crossref.org`, `api.semanticscholar.org`, `stat.ripe.net`, `www.ripe.net`, `api.ioda.inetintel.cc.gatech.edu`, `api.mediacloud.org`, `api.cloudflare.com`, `bgp.tools`. The change applies to all future sessions on that environment. Results are in section 12.7.
- **Probed and unreachable from this session (connection failure, not verified):** api.gdeltproject.org, api.openalex.org, api.crossref.org, api.semanticscholar.org, stat.ripe.net, api.ioda.inetintel.cc.gatech.edu, api.mediacloud.org, api.cloudflare.com (Radar), www.ripe.net, bgp.tools.
- **What unblocking would take:** each host would need adding to the allowlist. That is a persistent environment change and needs your explicit go-ahead, host by host.

### 12.1 Open-ended discovery (GDELT and Media Cloud)

- **GDELT DOC 2.0 API** (desk finding, from search snippets)
  - Needs no key, according to secondary sources.
  - Covers 2017 to present. Non-timeline output modes search only the last three months.
  - Rate limit: third-party guides report HTTP 429 with the message "limit requests to one every 5 seconds". This is unverified against GDELT's own documentation.
  - GDELT's blog points heavy users to the Web NGrams 3.0 dataset as an alternative.
  - Licence: not confirmed.
- **Media Cloud** (desk finding)
  - Open source under AGPL v3 or later. Free registration. Terms are aimed at academic, nonprofit and journalistic research.
  - Terms prohibit selling, leasing or sublicensing the platform, the API key, or access to them.
  - Terms date from 16 May 2023 and may have changed.
- **Assessment (hypothesis):** GDELT fits open-ended discovery because it needs only a query, not a predefined entity list. Its output reflects media attention, not ground truth. That makes it a detector of coverage spikes, which need a separate check against underlying risk. Its machine coding is also noisy. Testing it would need a reachable host.

### 12.2 Observed and measurement sources

- **IODA** (desk finding)
  - Combines three measurement types: BGP reachability from RouteViews and RIPE RIS, active ICMP probing of /24 blocks (Trinocular method), and unsolicited traffic ("Internet pollution").
  - Reported at 30-minute intervals, with at least a two-hour lag before a value appears through the API (APNIC, 2024).
  - **Finding:** the lag means IODA is better for confirmation than for early warning.
  - Pricing and terms for the API were not found.
- **RIPE Atlas** (desk finding)
  - New accounts get a one-time grant of 50,000 credits, enough for user-defined measurements.
  - Maps, statistics and raw results are public, and the service terms say results are published through the API.
  - **Caveat:** running measurements on Australian networks creates active traffic under your name. That is a new footprint and should need your decision, not mine.
- **BGPStream, Cloudflare Radar, bgp.tools:** not reviewed in detail this batch.
- **Hypothesis to test:** BGP route withdrawal for Australian networks is the fastest observed signal, potentially faster than any published report. Support: none yet. Test needs a reachable routing host, and the lag figures above make IODA the wrong tool for that test.

### 12.3 Research discovery (OpenAlex, Crossref, arXiv, Semantic Scholar)

- **OpenAlex** (desk finding)
  - Now requires a key. Keys are free.
  - The polite pool and the email parameter are retired. Guides that tell you to add a mailto parameter are out of date.
  - Limits are credit-based per endpoint, with a 100 requests-per-second ceiling. Sources disagree on the free daily budget ($0.01, $0.10, $1, or 100,000 credits per day).
  - Concepts and topics endpoints were not confirmed.
- **arXiv RSS** (verified this session): `https://rss.arxiv.org/rss/cs.CR` returned 55 items, daily.
- **Hypothesis:** the topic growth rate in OpenAlex or arXiv could flag emerging concepts before they reach press. Untested.

### 12.4 Corporate and geopolitical intelligence

Not explored in this batch. It is the next batch's first priority.

### 12.5 Signal-processing hypotheses (for the tiers in section 9)

- **Attention is not risk.** GDELT and news aggregators measure coverage. A spike is a reason to look, not evidence of a problem. Hypothesis to test: coverage spikes lead underlying measurements in some cases and lag them in others.
- **Syndication inflates counts.** The Telstra case showed aggregator pages repeating the same wire content, which would inflate any item count. Rule: count independent origins, not items. Test: compare item counts to origin counts across one event.
- **Source independence.** Two outlets citing one wire, or one press release, are one source. The developing-tier rule in section 9.2 must count origins.
- **Entity ambiguity.** Entity names collide across sectors, for example a company name shared by two firms. Untested.
- **Seasonality.** Storm, fire and holiday seasonality would distort baselines. Untested. The 30-day baseline in section 9.2 is too short for annual patterns.

### 12.6 Next batch

1. Corporate distress and supplier intelligence, including sources beyond ASX and ASIC announcements.
2. Geopolitical transmission pathways into Australia.
3. Test whether the GDELT and Media Cloud candidates can run from any reachable context, before any allowlist decision.
4. Re-check the Krebs redirect target and the ESRB, Federal Reserve and Telecompaper feed URLs.

### 12.7 Live results and first experiment (batch 2)

Authorised allowlist change applied (section 12.0). All results below were fetched live this session.

**Endpoint reachability (verified)**

| Endpoint | Result | What it means |
|---|---|---|
| IODA `/v2/signals/raw/country/AU` and `/asn/1221` | HTTP 200, data returned. Needs `from`, `until` and `datasource`. | Usable. Historical windows work. |
| RIPE Stat `announced-prefixes` | HTTP 200 for an ASN (AS1221, 31 KB). A bare prefix returns 400. | Usable with ASN input. |
| OpenAlex `/works`, `/concepts` | HTTP 200 without a key. 297,681,520 works. 65,026 concepts. | Usable at low anonymous budget. Key still recommended. |
| Crossref `/works` | HTTP 200 | Usable. |
| GDELT DOC 2.0 | HTTP 429. Message: one request every 5 seconds. High-traffic users are pointed to the Web NGrams dataset. | Reachable but throttled. Batch carefully. |
| Semantic Scholar | HTTP 429. Points to a key application form. | Reachable but throttled without a key. |
| Cloudflare Radar API | Error 9106: needs an authorisation header. | Needs a token. No credential was created. |
| bgp.tools | HTTP 403 for a default user agent. Asks for a descriptive user agent. With one, HTTP 307 (redirect not followed). | Needs a descriptive user agent, then re-check the redirect. |
| Media Cloud `api.mediacloud.org` | DNS does not resolve | Wrong hostname. Needs the correct host from the documentation. |
| RIPE `www.ripe.net` | HTTP 200 | Reachable. |

**Experiment 1: does country-level BGP visibility show the two telco outages?**

Method: IODA raw BGP signal for Australia, 5-minute steps. Compared each window with the median over the window, flagging values below 90% of the median. Windows: Telstra 8 July 2026, 04:00 to 12:00 AEST. Optus 18 September 2025, 00:00 to 06:00 AEST, which is 14:00 to 20:00 UTC on 17 September. Both windows were fetched from the live API.

| Window | Points | Non-null | Median | Min / max | Windows below 90% of median |
|---|---|---|---|---|---|
| Australia, Telstra window | 96 | 96 | 184,912 | 184,901 / 184,919 | 0 |
| Australia, Optus window | 72 | 72 | 184,413 | 184,403 / 184,418 | 0 |
| Telstra AS1221, Telstra window | 96 | 96 | 52,347 | 52,347 / 52,347 | 0 |

**Result (verified, negative):** neither outage moved the country-level or Telstra-ASN BGP visibility by more than about 0.01%. Both outages were caused by software, core-network or call-routing faults. Neither involved route withdrawal. BGP visibility is therefore blind to this failure mode.

**Data-quality question (open):** the Telstra AS1221 series is exactly constant across 96 points. That may be real, or it may be interpolated or stale. It must be checked before any use. It is not evidence that nothing happened.

**Learning for the laboratory:** match each observable channel to the failure modes it can see. BGP sees route withdrawal. It does not see a software fault that keeps routes announced while calls or payments fail. The Telstra and Optus outages therefore need a channel that measures service completion, such as crowd reports or transport disruption, not routing.

**Hypotheses (untested):**
- H-BGP-1: route-withdrawal events (cable cut, major routing error) would show in this signal within minutes of onset. Needs a historical event to test.
- H-BGP-2: a flat per-ASN series over a multi-day window may indicate a stale feed rather than a stable network. Test by comparing with a known event.

**Next experiments:**
1. Find a historical Australian route-withdrawal event, such as a cable fault, and test H-BGP-1.
2. Resolve the flat AS1221 series.
3. Re-check bgp.tools with a descriptive user agent, then follow its redirect.
4. Find Media Cloud's correct API host from its documentation.

## 13. Reconciliation, 3 December 2026

Appended per the Captain's direction. Earlier sections are retained as the historical record. Where this section differs from an earlier one, this section supersedes it and the earlier text is kept.

### 13.1 Corrections and superseded assumptions

| Earlier statement | Status | Reconciled position |
|---|---|---|
| Krebs feed redirect target unknown (section 10 / 12) | Superseded | `https://krebsonsecurity.com/feed/` returns 200 with 10 items (latest 2026-12-02) |
| ESRB, Federal Reserve and Telecompaper feed URLs unknown (section 10) | Partly superseded | Federal Reserve press feed validated at `https://www.federalreserve.gov/feeds/press_all.xml`. ESRB and Telecompaper: guessed URLs failed; correct URLs still unknown |
| RBA FSR feed validated (section 10.1) | Retained, stale | Latest item 2026-03-19; not current for monitoring |
| BGP visibility as a candidate detector for carrier outages (section 12.7) | Retained, reinforced | Negative results for Telstra (8 Jul 2026) and Optus (Sep 2025) stand. AS1221 flat series unresolved |
| Telstra AS1221 flatness as a data-quality question (section 12.7) | Unresolved | Still open; no fill-value test yet |
| Tonga IODA control inconclusive (section 12.7) | Retained | Empty data; coverage gap, not evidence either way |
| OpenAlex "works without a key" (section 12) | Partly superseded | Live queries returned results without a key; key now recommended and budget figures conflict across sources |
| GDELT DOC 2.0 429 (section 12) | Retained | Pacing required; GDELT suggests Web NGrams for heavy use |
| Media Cloud `api.mediacloud.org` does not resolve (section 12) | Unresolved | Allowlisted since; re-test not yet done |
| Cloudflare Radar requires an authorisation header (section 12) | Retained | Token needed; not created |
| bgp.tools needs a descriptive user agent (section 12) | Retained | Confirmed in earlier session |

### 13.2 New findings since section 12

- **Feeds validated (3 Dec 2026):** NYT World (53 items), ABC News 51120 (25), SBS News (25), Krebs on Security (10), Federal Reserve press (20), Hugging Face blog (925), Google Cloud status Atom (1 entry; last updated 2026-11-05), USGS all-day GeoJSON (217 events, latest 2026-12-03 09:11 UTC).
- **Blocked or not usable:** ReliefWeb (400, app name needed); UCDP (401); FIRMS (400); ACLED (proxy 502); Cyber.gov.au (tunnel failure, retry needed); CISA and Fierce Telecom (origin refused, not circumvented); FTC, Light Reading and ESRB guessed URLs (404); Telecompaper (HTML); Guardian (excluded by decision).
- **Research-only findings (maturity: Discovered or Validated on snippets; none reached "intelligence demonstrated"):** ASX announcements (terms restrict automated copying); AusTender procurement data (CC BY 3.0 AU); DBRS and S&P releases on Carillion; OFAC SDN list (updated 2 Dec 2026); BIS remote-access rule (19 Nov 2026, snippet); IMF PortWatch (2024 coverage gap); AEMO dashboard; BoM water storage (monthly); OpenSky (research terms); Copernicus (revisit and licence).
- **Historical cases added:** 2016 SA blackout (public BoM warning before outage), Heathrow 2025 substation fire (*superseded, section 14: the airline warning was private before the event*), Carillion 2017 and Dick Smith 2015–16 (supplier-distress candidates), plus the cloud, telecom, cyber and banking cases listed in the extended report F.1.

### 13.3 Source conflicts to resolve before any automation

- PortWatch update cadence (homepage monthly vs FAQ weekly)
- OpenAlex keyless and keyed budget figures
- Semantic Scholar unkeyed rate limit (official vs third-party)
- China rare-earth suspension status and end date (unresolved; see 15.2)
- SWIFT regulation effective date (12 vs 22 Mar 2022)

### 13.4 Environment blockers observed

Crossref returned 429 on every attempt from this environment; arXiv was unreachable (000); AWS, Cloudflare and CrowdStrike primary hosts did not resolve; several MCP connectors failed through the proxy.

### 13.5 Status

The register remains the historical record. The extended programme report (`docs/INTEL-EXTENDED-PROGRAMME-REPORT-2026-12.md`, revision 2) holds the current findings and maturity labels. No item in this section has reached "intelligence demonstrated".

## 14. Reconciliation, 3 December 2026 (later)

Corrections to section 13 and to the extended report, based on primary evidence read this session. Earlier text is kept as the record.

| Earlier statement | Status | Reconciled position |
|---|---|---|
| Lightning caused about 80,000 strikes at the SA blackout (extended report F.1) | Superseded | AEMO's final report says lightning-caused faults were unlikely; the strike count is unverified |
| Airline warning to Heathrow was public before the 2025 fire (section 13; report F.1) | Superseded | The warning was private (15 Mar 2025); it became public in committee evidence on 2 Apr 2025 |
| Carillion H1 2017 statement was pre-event; six months of ratings warnings (section 13) | Superseded | First public warning 10 Jul 2017; H1 statement 29 Sep 2017; no dated rating action found |
| Dick Smith supplier payment concern was pre-event (section 13) | Superseded | Supplier-side reporting found is post-event only |
| China rare-earth suspension expired 10 Nov 2026 (section 13) | Superseded (secondary) | Reported extended to 10 Jan 2027; unverified against MOFCOM text |

New, verified this session and kept at their maturity level: Dick Smith FY2015 net debt (primary, pre-event; the facility drawdown amount is unresolved, see report R.4 and R.9); SA BoM warnings on 28 Sep 2016 (pre-event). Platform-relevant: ACLED licence limits (no dashboard serving raw rows; no LLM use without consent); Crossref 429s are public-pool behaviour with a documented fix that needs the Captain's contact address; arXiv metadata CC0 via OAI-PMH.

## 15. Revision 4 additions, 3 December 2026 (partial)

Partial addition from the extended programme report, section R.8. Nothing here changes an earlier entry.

| Item | Status | Note |
|---|---|---|
| H3 stored-disposition replay (18 scored records) | Discovered | WATCH outperformed BRIEF; sample too small to act on; no thresholds changed |
| UCDP GED | Discovered (blocked) | API needs a token; ucdp.uu.se not allowlisted; licence from snippet only |
| GDELT 2.0 raw files | Validated (licence on About page) | Reachable without an account; cheapest next test |
| Cloudflare Radar | Discovered (blocked) | Needs a Captain-approved token; API data licence conflicts between pages |
| ReliefWeb, CrisisWatch | Discovered | Registration out of scope; CrisisWatch reuse terms unknown |
| OpenAlex developmental examples (5) | Validated (abstract read) | Not demonstrated; see report R.8.3 |

Still pending from the same revision: primary verification of 2026 transmission claims, historical comparison periods, and the sustained collection run.

### 15.1 Historical comparison periods (added with report R.9)

| Item | Status | Note |
|---|---|---|
| SA blackout: no specific electricity warning before failure | Validated (AEMO final report, retrospective) | Only the storm warning preceded the event |
| Warning-only SA rule (617 damaging-wind days) | Discovered | Precision about 1 in 617; damaging-wind warnings only; AEMO footnote re-read 4 December 2026 |
| Dick Smith, Myer, Carillion, Slater & Gordon distress comparisons | Validated (dated facts) / Discovered (rule) | Slater & Gordon classification unresolved (going-concern date not confirmed) |

### 15.2 Primary verification (added with report R.10)

| Item | Status | Note |
|---|---|---|
| BIS remote-access interim rule, 19 Nov 2026 | Validated (primary abstract) | Australia not among named countries; full text not reached |
| OFAC shadow-fleet, shadow-banking and Shamkhani actions (Apr and Jul 2026) | Validated (primary) | 28 Apr action has no Turkish bank; earlier claim refuted |
| MOFCOM rare-earth extension, "Announcement No. 70" | Discovered (unresolved) | Only a spokesperson reply found; number and date not confirmed |
| PortWatch Hormuz monthly transit counts | Discovered (blocked) | ArcGIS host not allowlisted; cadence unresolved |

### 15.3 UCDP GED licence (added with report R.11)

| Item | Status | Note |
|---|---|---|
| UCDP GED licence (CC BY 4.0, free, cite on use) | Validated (primary downloads page) | Confirms the snippet-only claim in 15; the GED file itself not yet downloaded |
| UCDP API | Discovered (blocked) | Still needs a token; not requested |
