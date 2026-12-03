# Extended Intelligence Collection Research Programme: Report, Revision 2 (3 December 2026)

> **Read first (added 4 December 2026).** This is the historical record. `INTEL-EXTENDED-PROGRAMME-FINAL-2026-12.md` is the current position and the maturity ceiling: nothing reached "intelligence demonstrated". Superseded statements are marked in place; do not quote them. The status line below is also superseded (FINAL: final for this programme).

Status: **active, not complete.** Revision 1 was accepted as an interim record. This revision adds six domain workstreams, reconciles the register and records what remains. The programme is not concluded.

Maturity levels used throughout (per the Captain's direction):

- **Discovered**: the source or method exists and its basic nature is known.
- **Validated**: it can be reached or read, and a dated sample was seen. Snippet-level evidence is labelled as such.
- **Intelligence demonstrated**: an actual development was shown to be detectable from the source, with timing evidence.
- **Intelligence advantage demonstrated**: the source detected it earlier than the existing platform or mainstream reporting, measured against a pre-event window.

**No item in this report has reached "intelligence demonstrated" or "intelligence advantage demonstrated".** No experiment measured lead time against a pre-event comparison window. Items marked Validated were often confirmed only from search snippets.

Boundaries: research only. No production systems, platform code, production source configuration or scheduled jobs were changed. No publisher was contacted. No accounts, credentials or paid services were created. No access controls were circumvented. The Guardian remains excluded. PDB was not contacted.

---

## A. Executive discovery synthesis

Guiding question: *what could this platform tell me that I would not otherwise know, discover or think about?*

1. **Feed collection is cheap and largely works for sources with stable public feeds.** Eight feeds were validated for reachability and item content (section C.1). The bottleneck is finding correct URLs and handling origins that refuse automation (CISA, Fierce Telecom).
2. **The most promising new *intelligence* pathways are structural, not incident-driven.** Examples: sanctions-list and export-control changes that reach Australian banks, cloud tenants and manufacturers through transmission channels (section 5 agent findings); procurement-award concentration as a supplier-dependency signal (AusTender); and publicly timed indicators of supplier distress (trading halts, rating-watch actions, going-concern language), which are public but not yet tested against outcomes.
3. **Warning-methodology work gives testable hypotheses using the platform's own data.** The repository's `conversion_measure.py` harness already holds a frozen reference set with material and non-material classes. Hypotheses H1–H6 (section F.3) can be tested on that set without new collection. This is the most direct route to an "intelligence advantage" test available now.
4. **Attention is not risk.** Several sources and agents found that coverage volume does not predict material events. Testable as H2.
5. **Routing and connectivity signals remain unproven as early warning for Australian carrier outages.** The Telstra and Optus BGP negative results stand. The Telstra AS1221 flat series is unresolved. The Tonga positive control returned empty data (coverage gap, not evidence either way).
6. **Several domain sources give genuinely new observation types, with real limits.** IMF PortWatch (AIS-observed port and chokepoint counts, with a documented 2024 coverage gap that would create false drops), AEMO market data (forecast reserve conditions are not declared LOR, so triggers are not events), BoM water storage (monthly, about nine days' lag), and OpenSky (ADS-B only; cannot see NOTAMs or restrictions).
7. **Historical cases show that warning signals were often public but not connected to action.** Examples include the 2016 South Australian blackout (BoM severe-weather warnings issued before the outage; see R.4 and R.9 for what AEMO did with forecasts) and the 2025 Optus triple-zero failure (repeat of a 2023 penalised breach on the same obligations). *Superseded (R.4): the earlier "Carillion ratings and covenant warnings" example is not supported; no dated rating action was found.* These are candidates for lead-time tests; no lead time has been measured.
8. **Several sources contradict each other and must be treated as contested.** PortWatch cadence (weekly vs monthly), OpenAlex key and budget rules, Semantic Scholar rate limits, and the SWIFT effective date all conflict across sources (section O). The China rare-earth suspension dates are unconfirmed against any primary text (R.10).

---

## B. Prioritised source and collection opportunity register

Priority: **P1** design and implement later after validation and a decision; **P2** focused experiment; **P3** keep and monitor; **—** not recommended now. Maturity shown in brackets.

### B.1 Event and signal streams

| # | Opportunity | Domain | Maturity | Priority |
|---|---|---|---|---|
| B1 | USGS all-day earthquake GeoJSON | Natural hazard, physical infrastructure | Validated (217 events, latest 2026-12-03 09:11 UTC) | P1 |
| B2 | Federal Reserve press releases feed | Monetary and financial policy | Validated (20 items, latest 2026-12-01) | P1 |
| B3 | Krebs on Security feed | Cyber threat | Validated (10 items, latest 2026-12-02) | P1 |
| B4 | Hugging Face blog feed | AI and technology | Validated (925 items, latest 2026-12-03); needs filtering | P2 |
| B5 | Google Cloud service-health Atom feed | Cloud | Validated (1 entry; feed last updated 2026-11-05) | P1, with staleness check |
| B6 | NYT World feed | International journalism | Validated (53 items) | P2 |
| B7 | ABC News feed (51120) | Australian journalism | Validated (25 items) | P1 |
| B8 | SBS News feed | Australian journalism | Validated (25 items) | P1 |
| B9 | ASX market announcements (halts, suspensions, disclosures) | Corporate distress | Validated (ASX Guidance Note 8 and terms read in snippets); terms restrict automated copying | P1 for manual or licensed use; no scraping |
| B10 | AusTender contract notices and OCDS export | Supplier concentration, procurement | Validated (CC BY 3.0 AU licence per data.gov.au; data not downloaded) | P1 |
| B11 | Credit-rating agency releases (DBRS, S&P, Moody's) | Credit stress | Discovered; partial snippet validation | P2 |
| B12 | Insolvency practitioner creditor pages | Corporate distress (confirmation after appointment) | Discovered | P3 |
| B13 | Commercial credit-default services (e.g. CreditorWatch) | Supplier distress | Discovered; terms and privacy not verified; paid | — unless a decision is made |
| B14 | Product-safety recall notices (productsafety.gov.au) | Supplier withdrawal | Discovered; quick ACCC notification duty | P2 |
| B15 | Company going-concern and covenant disclosures (ASX announcements) | Corporate distress | Discovered; not tested against cases | P2 |
| B16 | Sanctions lists (OFAC; EU consolidated) | Sanctions and payments | OFAC: Validated (SDN list dated 2 Dec 2026); EU: Discovered | P2 |
| B17 | BIS and Federal Register export-control rules | Technology access, cloud compute | Validated (remote-access rule published 19 Nov 2026, snippet) | P2 |
| B18 | RNZ Pacific | Pacific perspective | Validated (snippets, daily) | P2 |
| B19 | Lowy Interpreter, UTS and ANU NSC commentary | Australian policy and minerals | Validated (snippets) | P2 |
| B20 | IMF PortWatch (port and chokepoint AIS counts) | Shipping, chokepoints | Validated (public API; cadence conflict noted) | P2 |
| B21 | AEMO NEM dashboard (5-minute prices, PASA reserve forecasts) | Energy | Validated | P2 |
| B22 | AEMO Gas Bulletin Board | Gas supply | Discovered | P3 |
| B23 | BoM drought and water storage data | Water | Validated (302 storages; October figure issued 9 November) | P2 |
| B24 | Transport for NSW Open Data Hub (GTFS-realtime, alerts) | Public transport | Discovered | P3 |
| B25 | OpenSky Network (ADS-B) | Aviation | Validated (terms only; research and non-commercial conditions) | P3 |
| B26 | EUROCONTROL DDR and AIU | Aviation (Europe) | Discovered; login required | — for now |
| B27 | Copernicus Sentinel-1 / -2 / -5P | Ports, infrastructure, atmosphere | Validated (licence and revisit only) | P3 |
| B28 | ReliefWeb, UCDP, ACLED, FIRMS | Humanitarian, conflict, fire | Reachable but unvalidated (see section D) | P2 once keys are decided |

### B.2 Research and measurement

| # | Opportunity | Domain | Maturity | Priority |
|---|---|---|---|---|
| B29 | OpenAlex (topic queries, post-2026 filters) | Research discovery | Validated (live query returned 28 results for "systemic risk insurance") | P2 |
| B30 | Crossref REST | Research metadata, retractions | Discovered; live attempts returned 429 from this environment (unresolved) | P2 |
| B31 | arXiv (OAI-PMH recommended) | Research | Discovered; unreachable from environment (000) | P2 |
| B32 | Semantic Scholar | Research | Discovered; key needed for reliable use | P2 once key decided |
| B33 | Retraction and correction data (Retraction Watch, Crossref) | Contradiction detection | Discovered; not queried | P2 |
| B34 | RIPE Stat announced-prefixes per ASN | Routing | Validated (AS4637: 784 prefixes) | P2 (baseline design needed) |
| B35 | IODA raw signals | Connectivity | Partly validated; Tonga empty | P2 (coverage unresolved) |
| B36 | Swiss Re Institute / sigma | Insurance and systemic risk | Discovered (secondary coverage of 2026 AI and concentration work) | P2 |

---

## C. Validated RSS and syndication catalogue

### C.1 Validated feeds (3 December 2026 probes)

| Source | URL | Result | Items | Latest item |
|---|---|---|---|---|
| NYT World | https://rss.nytimes.com/services/xml/rss/nyt/World.xml | 200 XML | 53 | not extracted |
| ABC News (51120) | https://www.abc.net.au/news/feed/51120/rss.xml | 200 RSS | 25 | not extracted |
| SBS News | https://www.sbs.com.au/news/feed | 200 XML | 25 | not extracted |
| Krebs on Security | https://krebsonsecurity.com/feed/ | 200 RSS | 10 | 2026-12-02 |
| Federal Reserve press | https://www.federalreserve.gov/feeds/press_all.xml | 200 XML | 20 | 2026-12-01 |
| Hugging Face blog | https://huggingface.co/blog/feed.xml | 200 RSS | 925 | 2026-12-03 |
| Google Cloud status | https://status.cloud.google.com/en/feed.atom | 200 Atom | 1 entry | feed updated 2026-11-05 |
| USGS all-day quakes (GeoJSON) | https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson | 200 JSON | 217 events | 2026-12-03 09:11 UTC |

### C.2 Carried from the register (earlier validation; not re-tested)

BleepingComputer (15), The Record (5), ASPI Strategist (10), arXiv cs.CR (55), BBC World (29), RBA Financial Stability Review (latest 2026-03-19; stale for this purpose). Source of record: register 10.1.

### C.3 Not validated

| Source | Result | Next step |
|---|---|---|
| ESRB publications (guessed URL) | 404 | Find correct URL |
| Telecompaper `/rss` | HTML, not a feed | Find correct URL |
| FTC press (guessed URL) | 404 | Find correct URL |
| Light Reading `rss_simple.asp` | 404 | Find correct URL |
| CISA advisories | 403, origin refused | Not circumvented; gap accepted |
| Fierce Telecom | 403, origin refused | Not circumvented |
| Cyber.gov.au alerts (guessed URL) | Tunnel failure (000) | Retry with correct URL |
| Guardian | Not allowlisted | Excluded by decision |
| GA earthquakes | HTML only | Use USGS instead |

### C.4 Permission to automate

Feed availability does not establish permission to automate. Check each publisher's terms before wiring in. ASX terms restrict copying and automated use; that restriction applies to B9 regardless of feed availability.

---

## D. Intelligence ecosystem comparison

| Ecosystem | What it offers | Access tested | Maturity | Limits |
|---|---|---|---|---|
| GDELT data host | Global event index files | `lastupdate.txt` 200 | Validated (reachability) | Content not parsed |
| GDELT DOC 2.0 | Keyword news search | Earlier: 429 above one request per five seconds | Validated (limit) | Pace requests; GDELT suggests Web NGrams for heavy use |
| Media Cloud | News discovery | Landing page 200; API untested; earlier `api.mediacloud.org` did not resolve | Discovered | Terms prohibit reselling key or access |
| ReliefWeb | Humanitarian reports | 400; needs approved app name | Discovered | Registration decision needed |
| UCDP | Conflict events | 401 | Discovered | Auth or version path unresolved |
| ACLED | Conflict events | Proxy 502 twice | Discovered | Not reachable |
| FIRMS | Fire and thermal anomalies | 400 on endpoint tried | Discovered | Key requirement not verified |
| OpenAlex | Scholarly works | Live query returned results without key; key now recommended | Validated | Budget figures conflict across sources |
| Crossref | Scholarly metadata | 429 on every attempt from this environment | Discovered | Unresolved; may be environment-specific |
| Semantic Scholar | Scholarly search | 429 without key (earlier); key needed | Discovered | Official and third-party rate figures conflict |
| IODA | Connectivity | AU and AS1221 data; Tonga empty | Partly validated | Empty is not evidence of no outage |
| RIPE Stat | Routing per ASN | AS4637: 784 prefixes | Validated | Low-visibility routes excluded |
| bgp.tools | BGP | Earlier: 403 default UA; works with descriptive UA | Partly validated | — |
| Cloudflare Radar | Measurement | Earlier: error 9106, needs token | Discovered | Token not created |
| USGS earthquakes | Seismic events | Live | Validated | Global, near real time |
| IMF PortWatch | Port and chokepoint AIS counts | Public API documented by agent | Validated (documentation) | Cadence conflict (weekly vs monthly); 2024 coverage gap; AIS spoofing and dark ships |
| AEMO dashboard | Electricity market and reserve forecasts | Documented by agent | Validated | Forecast LOR not declared; rooftop PV excluded |
| BoM water storage | Public storage levels | Documented by agent | Validated | Monthly; public storages only |
| OpenSky | ADS-B positions | Terms read | Validated (terms) | Positions only |
| Copernicus | Earth observation | Terms and revisit read | Validated (terms) | Cloud-blocked optical; SAR not identity |

---

## E. Failure-mode observability matrix

Key: **Y** observable; **P** partial; **N** not observable; **?** untested.

| Failure mode | BGP / routing | Feeds and news | Seismic | Cloud status | Port / shipping (PortWatch) | Power (AEMO) | Water (BoM) |
|---|---|---|---|---|---|---|---|
| Carrier backbone outage | P (negative for Telstra, Optus) | Y if reported | N | N | N | N | N |
| Cloud region outage | ? | P | N | Y (once posted) | N | N | N |
| Cyber incident | N | Y | N | N | N | N | N |
| Port or chokepoint disruption | N | Y | N | N | P (artefacts; spoofing) | N | N |
| Grid event | N | Y | N | N | N | P (reserve forecasts, not declared LOR) | N |
| Severe weather affecting infrastructure | N | Y | N | N | N | P | P |
| Drought or water stress | N | Y | N | N | N | N | Y (monthly) |
| Corporate distress | N | P (announcements) | N | N | N | N | N |
| Policy or sanctions action | N | Y | N | N | N | N | N |

---

## F. Experimental findings

Domain experiments were run by six research agents on 3 December 2026. Their outputs were not independently re-run; each is labelled with the maturity it reached.

### F.1 Historical cases (no case reached "intelligence demonstrated")

| Case | Domain | Earliest public signal found | Evidence grade | What it shows |
|---|---|---|---|---|
| CrowdStrike Falcon update (19 Jul 2024) | Cloud and technology | Update live 04:09 UTC; revert 05:27 (RCA summary). No precursor found | Partly timestamped | Detection only after push; a vendor-incident feed would surface it within hours, not before |
| AWS us-east-1 DynamoDB DNS failure (19–20 Oct 2025) | Cloud | Start 23:48 PDT; impact ended 14:20 PDT (AWS summary via snippet) | Partly timestamped | Symptom versus latent cause: the visible symptom is detectable, the underlying failing layer is not |
| Cloudflare feature-file failure (18 Nov 2025) | Cloud | Failures from 11:20 UTC (secondary summary) | Partly timestamped | Early public narrative blamed a DDoS attack, which was wrong. A contradiction case |
| Iberian blackout (28 Apr 2025) | Energy | Expert panel 12 May 2025; factual report 3 Oct 2025; event hour not verified | Partly timestamped | Pre-event indicators would need grid-operator or regulator publications on voltage control; not tested |
| Optus triple-zero outage (18 Sep 2025) | Telecom | Start 00:17 on 18 Sep (Optus submission); impact known to department about 15:30 on 19 Sep; same obligations breached in 2023 with a $12M penalty | Partly timestamped | Repeat-failure signal existed in public enforcement records; start times differ by source |
| Colonial Pipeline ransomware (May 2021) | Cyber and energy | Public statement 7 May; intrusion 6 May not public at the time | Day-level only | Leak-site and threat-intel feeds about energy targeting untested |
| Silicon Valley Bank failure (Mar 2023) | Banking | Fed review published 28 Apr 2023; capital-raise announcement 8 Mar not verified in this session | Partly timestamped | Securities-loss and capital-raise disclosures were public; speed of deposit run is the constraint |
| Ever Given grounding (23 Mar 2021) | Transport | Grounding 05:40 UTC (BSM statement via gCaptain); AIS images same day | Partly timestamped | Live AIS would show a stationary, sideways ship within minutes. Aftermath, not pre-event |
| EU SWIFT exclusion of seven Russian banks (2 Mar 2022) | Sanctions and payments | Council release 2 Mar 2022; effective date sources conflict (12 vs 22 Mar) | Documented (official dates, not opened) | Publication-day notice is feasible; pre-adoption signals not tested |
| Jaguar Land Rover cyberattack (31 Aug 2025) | Corporate and manufacturing | Production halt; restart extended to 1 Oct by JLR statement (23 Sep) | Partly timestamped | Supplier-notice feeds would show halt within hours; no pre-event signal found |
| South Australia statewide blackout (28 Sep 2016) | Energy and weather | BoM severe-weather warning issued 28 Sep, before outage; Black System 16:18 local (AEMO final report); wholesale market suspended 13 days (AER, not re-checked). *Superseded: the earlier "about 15:50" cut time and "around 80,000 lightning strikes" (AEMO: lightning unlikely to have caused the faults; R.4)* | Partly timestamped (agent summary of AER and AEMO sources) | Public weather warnings preceded the event; no specific electricity-system warning found (R.9). Lead time not demonstrated |
| Heathrow North Hyde substation fire (20–21 Mar 2025) | Aviation | Fire late 20 Mar; power lost hours before 6 AM opening; over 1,000 flights affected | Partly timestamped | *Superseded (R.4): no public pre-event warning found.* An airline representative's warning of 15 Mar 2025 was private; it became public in committee evidence on 2 Apr 2025, after the fire |
| CrowdStrike aviation impact (19 Jul 2024) | Aviation | Ground stops the morning of 19 Jul; 16,896 cancellations over 72 hours (Cirium) | Partly timestamped | No aviation indicator preceded it |
| Red Sea shipping disruption (from mid-Nov 2023) | Shipping | 45 attacks counted to 18 Mar 2024 (OECD/ITF); Australian freight cost effects reported | Partly timestamped | Structural rerouting; cost-of-living effect contested |
| US advanced-semiconductor export controls (Oct 2022 onward) | Technology access | Sept 2022 "four pillars" statement; BIS rules Oct 2022, Oct 2023 | Documented (official dates) | Downstream Australian effects not established |
| China rare-earth controls (9 Oct 2025) | Critical minerals | Paused 30 Oct; suspended from 7 Nov 2025 (secondary sources, dates inconsistent). End date unresolved (R.10) | Discovered (primary) / Validated (secondary) | *Superseded: "to 10 Nov 2026, expiry passed".* A reported extension to 10 Jan 2027 is also unconfirmed |

**Comparison periods:** *superseded in part by R.9*, which searched some for the SA storm and corporate cases; none gives a usable false-alarm rate. No case shows the signal was specific to the event.

**Cases with no timestamp to the hour:** Colonial Pipeline, Silicon Valley Bank, Iberian blackout, SWIFT effective date.

### F.2 Live experiments (Revision 1, retained)

| # | Experiment | Result | Interpretation |
|---|---|---|---|
| L1 | Reachability, 24 endpoints | 10 usable; 5 wrong URL or HTML; 2 origin-refused; 6 API, key or proxy failures; 1 landing page | Feed URL discovery and keys are the bottlenecks |
| L2 | IODA AU and AS1221 | Data returned; AS1221 flat over 96 points | Data-quality question, unresolved |
| L3 | RIPE Stat AS4637 | 784 prefixes | Routing per ASN available |
| L4 | Tonga positive control (IODA) | Empty | Coverage gap; inconclusive |
| L5 | USGS live quake feed | 217 events | Timestamped, usable seismic stream |

L1–L5 are endpoint or data checks. They do not, by themselves, demonstrate intelligence value. Section F.3 sets out tests that would.

### F.3 Testable hypotheses on existing platform data (not yet run)

These use the repository's `tools/intelligence/conversion_measure.py` harness and its frozen reference set (material and non-material classes), so no new collection is needed. They are proposed by the warnings-methodology agent and have not been run.

- **H1:** Immediate alerts backed by two or more independent origins have lower false-urgency rates than single-origin immediate alerts. Test: stratify alert replay by distinct origin count.
- **H2:** Coverage spikes do not predict material events. Test: lift of material-record rate in high-volume windows against baseline; expect near 1.0 if true.
- **H3:** Priority bands are miscalibrated. Test: reliability diagram and Brier score by band. If WATCH-band items resolve as material more often than VERIFY-band items, the bands are inverted.
- **H4:** Restoration claims resting on one source produce more false restorations than those with two. Test: false-restoration rate by source count.
- **H5:** Upstream dependency degradation precedes first public reports. Test: for material dependency-caused records, hours from earliest upstream status change to first public report. Requires an upstream status series; check availability first.
- **H6:** An explicit "alternative explanation" field reduces false urgency. Test: check whether the field would have been non-empty for records where the first disposition was wrong.

Maturity of all six: **Hypothesis**. Expected cost: H1, H2, H4 need only grouping changes; H3 needs a scoring script; H5 may need a data source that does not yet exist.

### F.4 Domain-specific findings from research agents

**Corporate and supplier distress.** A candidate composite signal (trading halt, rating-watch action, covenant language, payment-default alert, procurement share drop) is a hypothesis. Two historical cases could test it: Carillion (2017–18) and Dick Smith Holdings (2015–16). *Superseded (R.4): the claims that Carillion ratings and covenant warnings were public for about six months, and that Dick Smith supplier payment delays were reported before administration, are not supported.* For current dated facts and open conflicts see R.4, R.9 and FINAL, "Review of corrections, 4 December 2026". **Maturity: Discovered.** The supplier-side signal (payment delays, forward-funding requests) is absent from ASX data and is worth testing.

**Geopolitical transmission into Australia.** Transmission channels identified: sanctions and export controls into banking correspondence and cloud compute (BIS remote-access rule, 19 Nov 2026; primary record in R.10); critical minerals via China's rare-earth regime (suspension end date unresolved, R.10); freight via the Red Sea; Pacific framing diverging from Australian coverage (RNZ on the Israel PIF partnership). Competing interpretations were recorded: the BIS remote-access rule sits in tension with a December 2025 licensing liberalisation for China chip exports; Lowy-linked commentary and UTS disagree on whether forced divestment reduces supply risk. **Maturity: Validated (snippets).**

**Energy, water, transport, shipping and aviation.** Strongest candidate: the 2016 South Australian blackout. Public BoM severe-weather warnings preceded the outage. Second: the Heathrow 2025 substation fire. *Superseded (R.4): the airline warning was private before the event, so it was not a public signal.* PortWatch's 2024 coverage gap (Bosporus and South East Asia, backfilled later) would create false transit drops, a concrete artefact to test for. AIS dark or spoofed vessels can lower counts without closure. **Maturity: Validated (documentation) for sources; Discovered for lead-time claims.**

**Insurance, systemic risk, emerging technology and academic research.** The OpenAlex live query returned 28 results for "systemic risk insurance" with a 2026 start date, including a 2026 Journal of Financial Stability article on European insurance systemic risk. A theme-convergence example: Swiss Re Institute's January 2026 AI report and an ESRB concentration finding both point at cloud and AI provider concentration. Which came first was not established. Contradiction examples: the Toner-Rodgers arXiv preprint (Nov 2024) was disavowed by MIT after integrity concerns and remained online as of the snippet; a 2025 ChatGPT-and-learning meta-analysis was retracted after critique. **Maturity: Validated (OpenAlex query) / Discovered (others).**

**Tradecraft and warning methodology.** Methods identified: ICD 203 analytic standards (separate likelihood and confidence fields); Analysis of Competing Hypotheses (Heuer, 1999); forecast scoring with Brier scores and reliability diagrams; source-independence counting. Warning-methodology examples with dates: Pearl Harbor (warnings judged against expected attack forms); Yom Kippur War (an unexamined concept assumption); the 2001 PDB priority label (priority only as good as the evidence); the 2002 Iraq NIE (assumptions treated as findings). Primary texts were not read; standard names and dates are secondary and must be checked before citing. **Maturity: Discovered.**

**Unconventional methods.** Procurement and tender notices as institutional-behaviour signals (U1); snapshot diffing of institutional pages (U2, hypothesis, requires permitted archive copies); court and tribunal filings as structured event records (U4). **Maturity: Discovered / Hypothesis.**

---

## G. Collection blind-spot assessment

**Closable with available sources:** timestamped event streams (USGS, Fed, Krebs, cloud status); AEMO market and reserve data; procurement award data (AusTender); ASX announcements for manual or licensed use.

**Partly mitigable:**
- Connectivity outages: BGP and IODA have not detected the tested carrier outages. A second independent measure (service status, government notices, regulator penalty records) is needed.
- Corporate distress: announcements and ratings actions are public but lag the underlying stress; supplier-side signals (payment delays) are not in any public feed.
- Conflict and humanitarian events: ACLED, UCDP, ReliefWeb are the obvious sources and none is yet usable.
- Port and chokepoint events: PortWatch counts are affected by AIS coverage gaps and spoofing.
- Origin refusals (CISA, Fierce Telecom): real gaps, not to be worked around.

**Not currently addressable:** non-English regional press (translation not tested); source-independence measurement on real samples; anything needing paid data or unapproved accounts; Chinese-language primary sources (MOFCOM text not fetched); Australian government primary sources (DFAT, Treasury, Home Affairs, Critical Infrastructure Centre) not searched.

**Under-represented sectors (still):** water and environmental infrastructure beyond BoM storage; insurance and systemic risk beyond one OpenAlex query; Pacific Island affairs beyond RNZ snippets; aviation outside ADS-B and Heathrow.

**Source-independence blind spot:** wire and syndicated copies inflate apparent independence. No measured sample yet.

---

## H. Recommended continuous collection operating model (proposed, untested)

| Layer | Cadence | Method | Notes |
|---|---|---|---|
| Event feeds (USGS, Fed, Krebs, cloud status) | 15–30 min | Conditional GET (ETag, Last-Modified) | First-seen timestamp stored separately from publication time |
| News feeds (NYT, ABC, SBS, BBC) | 30–60 min | Conditional GET; dedupe on canonical URL | Headlines and descriptions only until investigated |
| Archives (Hugging Face) | A few hours | Incremental by last-seen GUID | Filter before storing |
| Market and policy (ASX, sanctions, BIS, AusTender) | Daily or on notice | Licensed or manual use per terms | No automated copying of ASX content |
| Energy and water (AEMO, BoM) | 5 min to monthly per source | Native cadence | Keep each source's own lag |
| Shipping (PortWatch) | Weekly | Use the published cadence; flag revisions | Guard against coverage-gap artefacts |
| Research (OpenAlex, Crossref) | Daily | Topic-based incremental queries | No model call per record |
| Analysis and briefs | Morning and evening | Synthesis of already-scored items | Model calls only for escalated items |

**Source health:** track last fetch, item-count change, and latest-item age. Flag silent sources against their expected cadence. The Google Cloud feed (last updated 5 Nov 2026) shows why.

---

## I. Signal prioritisation and selective investigation

1. **Deterministic first pass:** deduplicate on canonical URL and normalised title; cluster by entity and time window. No model calls.
2. **Independent-origin counting:** count originating sources, not syndicated copies. The platform already has a provenance module and a duplicate-representation measure; the test is whether duplicate-like items are collapsed. **Not yet measured on a real sample.**
3. **Novelty against the entity's own history:** a first-time entity is not automatically important.
4. **Consequence as well as volume:** a credible high-consequence signal (e.g. a seismic event above a magnitude threshold in a population centre, or a multi-customer cloud incident) may warrant immediate investigation even with one origin.
5. **Expire and reopen:** signals without corroboration expire within a defined window and reopen on new evidence.
6. **Silent sources are not calm:** flag them.
7. **Distinguish a reserve forecast from a declared event** (AEMO LOR), and a count drop from a closure (PortWatch, AIS dark ships).

Test status: these rules are untested. H1–H4 (section F.3) are the first tests.

---

## J. Collection economics and resource estimates (estimates, not measurements)

Assumption: 50 feeds at 30-minute polling with conditional GET.

- **Requests:** about 2,400 per day, most returning not-modified. Low volume per host.
- **Model calls:** zero for collection; only escalated items. Rate unmeasured.
- **Storage:** metadata-dominated; the largest single archive seen (925 items) is small.
- **Paid services:** none recommended in this pass. Commercial credit-default (B13) and licensed AIS feeds would need separate decisions.
- **Spending:** none incurred; no limits changed.

---

## K. Immediate implementation opportunities

Candidates for a later decision by the Captain. Nothing has been sent to PDB.

1. USGS all-day earthquake feed as an event stream (B1).
2. Federal Reserve press, Krebs and ABC/SBS feeds, after terms review.
3. AusTender procurement export for supplier-concentration analysis (B10), under CC BY 3.0 AU.
4. Source-health "silent source" check.
5. H1–H4 replay on the existing reference set (no new collection).

---

## L. Opportunities requiring further experimentation

1. **Comparison periods** for each historical case in F.1 (*superseded in part by R.9*).
2. **Lead-time test** for the 2016 SA blackout against BoM warnings and any operational notices.
3. **Lead-time test** for Carillion and Dick Smith using ASX announcements and rating releases, after opening primary PDFs.
4. **PortWatch artefact test:** reproduce the 2024 coverage gap signature and confirm a naive monitor would false-alarm.
5. **Independent-origin test** on a real wire-duplicated sample.
6. **Tonga IODA:** test an ASN-level series for the cable operator and an alternative datasource.
7. **AS1221 flatness:** determine whether it is a fill value.
8. **Sanctions and export-control lead time:** check whether a pre-adoption signal exists for the BIS rule or the EU SWIFT regulation.
9. **Registration-dependent sources** (ReliefWeb, UCDP, FIRMS, Semantic Scholar, Cloudflare Radar) once keys are approved.
10. **Crossref and arXiv** retried from an unrestricted path, or the blocker recorded.

---

## M. Longer-term strategic opportunities

- A second independent measure for connectivity events (regulator penalty records and government notices).
- Source-independence graph linking feeds by origin.
- A structured supplier-distress indicator set, backtested on known corporate failures.
- A calibration log recording each signal, its outcome, and whether it was early, late or missed.
- Retraction-aware literature tracking: monitor status changes, not only first appearances.

---

## N. Rejected opportunities and reasons

| Opportunity | Reason |
|---|---|
| Guardian feed | Not allowlisted; excluded by the Captain's decision |
| CISA and Fierce Telecom | Origins refused automated access; not circumvented |
| BGP-only outage detection | Negative results (Telstra, Optus); AS1221 flatness unresolved |
| Scraping ASX content | ASX terms restrict automated copying |
| Using Cloudflare Radar without a token | Requires authorisation; not created |
| Coverage volume as a risk proxy | Attention is not risk; H2 tests this |
| Credit-default services for individuals | Privacy and credit-reporting constraints; not appropriate for personal research |

---

## O. Unresolved questions, limitations and decisions

**Decisions and actions for the Captain** (consolidated; none is performed without the Captain's participation):

1. **Registrations and keys.** The Captain approved standard free access and API registration for ReliefWeb, UCDP, NASA FIRMS, Semantic Scholar and Cloudflare Radar. The following steps require the Captain personally, because they involve identity, terms acceptance or account creation:
   - **ReliefWeb:** register an approved app name (requires an account and possibly terms acceptance).
   - **UCDP:** obtain access per UCDP's API page (requirements not yet verified).
   - **NASA FIRMS:** create a NASA Earthdata login and request a MAP_KEY (requires personal account).
   - **Semantic Scholar:** request an API key through its form (requires an account).
   - **Cloudflare Radar:** create an API token in a Cloudflare account (requires an account and a scoped token).
   
   Once issued, credentials should go through the existing secure credential mechanism (`request_credential` with the host), not into chat or repository files. Registration and terms verification are not yet done; the exact requirements should be confirmed on each provider's page before the Captain acts.
2. **Commit and PR:** confirm that this revision and the register reconciliation may be pushed to PR #890 (already pushed once to the same branch).
3. **ACLED and Crossref/arXiv paths:** decide whether to keep these as blockers or pursue alternative legitimate routes.

**Limitations:**
- Eight feeds were validated for reachability and content; the directive's target was 75–150. Breadth of candidate discovery is larger than validation.
- Most agent findings rest on search snippets. Primary documents were not opened for: ASX announcements, DBRS and S&P releases, ICD 203, Heuer, the 2009 Primer, the BIS rule text, MOFCOM originals, and most historical post-incident reports (AWS, Cloudflare and CrowdStrike hosts did not resolve from this environment).
- No experiment has measured lead time against a pre-event window. No case has reached "intelligence demonstrated".
- Historical cases lack comparison periods.
- Several agent-reported facts conflict across sources (listed below).

**Source conflicts to resolve before use:**
- IMF PortWatch cadence: homepage says monthly with weekly revisions; FAQ says weekly on Tuesdays.
- OpenAlex keyless budget: $0.01 vs $0.10 a day; keyed $1 a day; 100k credits a day. Check the official documentation before any scheduled job.
- Semantic Scholar: official 100 requests per five minutes unkeyed; third-party sources cite 100 RPS.
- China rare-earth suspension: end date and current status unresolved (R.10). *Superseded: "10 Nov 2026 expiry passed".*
- SWIFT regulation effective date: 12 Mar vs 22 Mar 2022.
- Dick Smith and Carillion facts: press reporting; some disputed.
- Hormuz 2026 transit figures: third-party dashboards only; unverified against PortWatch.

**Blockers:**
- Crossref returned 429 on every attempt from this environment (may be environment-specific).
- arXiv unreachable from this environment (000).
- Cloudflare, AWS and CrowdStrike primary hosts did not resolve.
- Several MCP connectors (bigdata, bio-research, GitHub, others) failed to connect through the proxy; not used.
- ACLED proxy tunnel failure (502).

**Unverified technical questions:** ReliefWeb app-name rules; UCDP endpoint version; FIRMS endpoint and key; Media Cloud API resolution; GDELT DOC pacing; cyber.gov.au feed URL.

---

## P. Implementation handover for PDB (draft, not sent)

Per the Captain's direction, nothing here has been sent to PDB, and PDB was not contacted tonight. This is a draft for the Captain to review. It records what is known and undecided, not instructions.

- **Validated feeds for review (after terms check):** USGS all-day GeoJSON; Federal Reserve press; Krebs on Security; ABC News 51120; SBS News; Hugging Face blog (with filter); Google Cloud status (with staleness check).
- **Structured data for review:** AusTender procurement export (CC BY 3.0 AU); AEMO dashboard data; BoM water storage (monthly).
- **Testable on existing data, no new collection:** H1–H6 on the reference set in `conversion_measure.py`.
- **Design only:** silent-source monitor; first-seen versus publication timestamps; conditional GET with ETag and Last-Modified.
- **Do not build yet:** BGP-only outage detection; anything depending on an unapproved key or registration; anything that copies ASX content; any collection from origins that refused access.
- **Decisions pending:** section O.

Evidence for each item is in sections B–F.

---

# Revision 3 (3 December 2026, later): experiments, corrections and revised maturity definitions

PR #890 was marked ready and squash-merged to `main` (`b58f225`) on the Captain's approval. This revision records the experiment results from the parallel workstreams and the H1–H6 replay. It also corrects several earlier claims.

## R.1 Revised maturity and value definitions (per the Captain's direction)

Maturity stages, in order: **Discovered** (source or method exists and its nature is known) → **Validated** (reachable or readable, with a dated sample seen; snippet-only evidence is labelled) → **Intelligence demonstrated** (a specific, checkable output was produced from the source and shown to be correct against a dated record) → **Intelligence advantage demonstrated** (that output was earlier, broader, or changed an assessment compared with the existing platform or mainstream reporting, measured against a pre-event window).

Value dimensions an item is assessed against: timeliness; breadth; understanding (mechanism or structure); anticipation; cross-domain connection; contradictory evidence; intellectual development; collection efficiency.

A new concept, a credible alternative perspective or a clearer mechanism can be **demonstrated** value without any lead-time advantage, provided the output is specific and checkable. Demonstrated and hypothetical value are kept separate throughout.

*Added 4 December 2026:* FINAL is the ceiling. No item reached "intelligence demonstrated"; where later sections once said "demonstrated", the wording has been corrected.

## R.2 Existing-data replay: H1–H6 (v3 reference set, 53 scored records, 33 material)

Scope: records measured in the v3 set with at least one event, excluding unresolved. The material share (62%) is inflated because the set was built from known incidents, so false-alarm rates here are **not** representative of live operation. Samples are very small. Detection fields are final-state counts, not a time-ordered replay of alerts.

| Hypothesis | Required fields present? | Result | Maturity |
|---|---|---|---|
| H1 origins vs false urgency | Partly (distinct-source count per record; not per-alert time) | Single origin: 1/1 material. ≥2 origins: 3/4 material (one negative, RS-023). One record per stratum at the single-origin level | Inconclusive |
| H2 volume vs material | Yes (events per record) | High-volume records 16/22 material (73%); low-volume 17/31 (55%). Direction is opposite to H2, but confounded by how the set was built | Inconclusive; H2 not supported on this data |
| H3 band discrimination | Partly (escalate and brief counts, not stored bands or probabilities) | Immediate 4/5 material (80%); briefed without immediate 10/20 (50%); none briefed 19/28 (68%). Not monotonic. The "none briefed" group outranks the briefed-only group | Miscalibration signal, small n. Brier scoring not applicable: no probability estimates exist in the data |
| H4 false restoration | No restoration field; one wording match only | One record (RS-008) has restoration-worded events from one source | Not testable on this data |
| H5 upstream dependency precedes public report | No upstream status series in the repository | — | Not testable; needs a data source that does not yet exist |
| H6 alternative explanation improves disposition | No alternative-explanation field; no replay that generates alternatives | — | Not testable without a new replay protocol |

**Collection-efficiency observation (observed on this set only; narrow):** two non-material records generated 163 events; 161 (99%) were suppressed. Suppression on high-volume routine traffic is working on this set. The records' content was not reviewed for this revision.

**Conclusion:** the replay does not support or refute H1–H4 at useful strength. It shows that the set cannot answer H5 or H6, and that the H3 band ordering needs a stored-band replay before any change is recommended.

## R.3 Live signal sample (12 validated feeds, one snapshot)

- Raw items: 1,175. Hugging Face archive capped at its 50 newest, giving 300 items. Historical archive volume was distorting the uncapped run.
- Distinct developments (title clustering): 293 at Jaccard 0.3; 297 at 0.4 and 0.5. Cross-source clusters: 3 at 0.3; 1 at 0.4. Three cross-source pairs were genuine same-story coverage (Nobel committee; North Korea–China; Nepal floods). Independent-origin evidence is therefore thin in this sample.
- Australia-relevant items: 20 of 300 (ABC, SBS, NYT, ASPI).
- Uncapped run: 206 of 1,059 clusters (19%) carried an Australia or topical keyword. The capped run was not recomputed. Keyword flagging is a crude proxy for "needs model reasoning", so this figure is an upper-bound indicator, not a measured rate.
- Genuinely novel and challenging items: the ASPI pieces (e.g. on intelligence-watchdog staffing and on AI in successor-building) are examples of specialist framing, not incident coverage. Assessing novelty properly needs a second snapshot over time, which has not been taken.

**Maturity:** Validated (snapshot). Not demonstrated: no output has been checked against an outcome.

## R.4 Historical cases: primary evidence and corrections

Primary documents were read where accessible (BoM outbreak report, AEMO integrated final report, AER release, Hansard, NESO review, ASX announcements, Parliamentary committee reports). Several points **correct earlier statements in this report and the register**.

**South Australia blackout, 28 Sep 2016 (Validated for public warnings; no lead time demonstrated).**
- Public before the event: BoM severe-thunderstorm warnings for SA on 28 Sep (10:10 to 17:22; a 15:23 Adelaide warning about 50 minutes before the first voltage dips at about 16:16). [Primary: BoM outbreak report, dated after the event; the warnings' own timestamps are the pre-event record. Only warnings timed before about 16:16 are pre-event; the 17:22 end of the range is after the event.]
- AEMO's final report (March 2017, primary) says the lightning risk was assessed and judged not to warrant reclassification of any SA transmission line, and that AEMO's weather warnings were not routed to control rooms directly until after the event. This is a **post-event disclosure** of an internal assessment, not a pre-event public signal.
- **Correction:** the earlier F.1 line citing "about 80,000 lightning strikes" is not supported. AEMO's final report says lightning-caused faults were unlikely. The lightning count is unverified and should not be used as a cause.
- Comparison periods: none found with public warnings and no outage. False-alarm rate cannot be estimated.

**Heathrow North Hyde fire, 20–21 Mar 2025 (Discovered; pre-event evidence weaker than stated earlier).**
- **Correction:** the earlier claim that "airlines had warned Heathrow days earlier" was publicly known before the event is not supported. An airline representative said in committee evidence on 2 Apr 2025 (after the fire) that he had warned Heathrow on 15 Mar 2025. That warning was private at the time. Heathrow's CEO cited a 2014 Jacobs report, whose public status is unverified.
- Primary post-event: NESO North Hyde Review (2 Jul 2025) attributes the fire to a bushing failure, most likely moisture ingress. A secondary summary says risk assessment was siloed; unverified.
- **Lesson for the platform:** the signal existed in a private channel and surfaced in public only through parliamentary evidence after the event. A feed monitoring committee transcripts could capture this class of disclosure, with a lag.

**Carillion plc, 2017 (Discovered; pre-event public signals exist, but the timeline in earlier text was wrong).**
- Pre-event public (primary, via parliamentary report and Commons Library): the 2016 accounts (1 Mar 2017) reported a record dividend while dividends exceeded cash over 2012–2016 by £63m; other creditors rose to £761m at end-2016. The Work and Pensions and BEIS committees described the accounts as presenting "a rosy picture". The FCA later found three announcements (7 Dec 2016, 1 Mar 2017, 3 May 2017) were misleading, a **retrospective characterisation** of statements that were public at the time.
- **Correction:** the first public profit warning was 10 Jul 2017. The H1 2017 interim statement was published 29 Sep 2017, not before July. Earlier text that treated it as pre-event was wrong. The earlier "six months of ratings warnings" claim is **not supported**: no dated DBRS, S&P or Moody's action was found for Carillion. The S&P case study's probability-of-default text conflicts with its own table and is not reliable.
- Comparison: Balfour Beatty issued contract-loss warnings and survived (its 2018 results are primary).

**Dick Smith Holdings, 2015–16 (Discovered; several earlier points corrected).**
- Pre-event public (primary, ASX FY2015 annual report, 18 Aug 2015): net debt $41.0m at June 2015, attributed to inventory timing, with a new $135m facility. **Unresolved:** this section earlier gave $70.5m drawn (against nil a year earlier), but R.9 says that figure was not found in the ASX text read and does not use it. Do not quote the drawn amount. This is a genuine pre-event public signal of working-capital stress.
- Later updates (primary; labelled "post-event" although they precede the 4 Jan 2016 administration, so the event definition is unresolved against R.9): 28 Oct 2015 AGM trading update cut guidance; 30 Nov 2015 ASX announcement of a $60m pre-tax impairment and that November trading was below expectations; 4 Jan 2016 voluntary administration.
- **Correction:** the earlier statement that supplier payment concern was reported **before** the event is **not supported**. The supplier-side reporting found (ARN, ABC) is post-event.
- Comparison: Myer's March 2015 guidance downgrade was followed by a later finding of misleading forecasts, but no administration. Warnings existed without failure.

**Net effect on the case series:** of four cases, only Dick Smith and Carillion had clear pre-event public financial signals; the South Australia case had public meteorological warnings; Heathrow had none public before the event. None has a comparison-period false-alarm estimate.

## R.5 Geopolitical transmission (secondary-heavy; primary sources unreachable)

Primary hosts (federalregister.gov, ofac.treasury.gov, portwatch.imf.org, mofcom.gov.cn) failed DNS resolution from this environment. Every fact below is **Secondary** unless stated.

- **E1 China rare earths:** the suspension was reported extended to 10 Jan 2027 (MOFCOM Announcement No. 70). **Unconfirmed (R.10):** neither the announcement nor the date was found in primary text, and the end date is unresolved. Scope reports conflict. Pathway to Australia: critical-minerals offtake, project finance and NdPr pricing. Status: **plausible**; no dated Australian before/after data obtained.
- **E2 BIS remote-access rule:** existence is secondary (multiple law-firm alerts; RIN 0694-AK50). *Superseded (R.10):* published and effective 19 Nov 2026, document 2026-23529; the earlier date conflict and unconfirmed citation are resolved. The rule's reach to Australian-hosted tenants is **unsupported** on current evidence; it depends on the end user and data-centre location.
- **E3 2026 sanctions:** OFAC actions in April and July 2026 targeted Iran-linked shipping and shadow-banking networks. *Refuted (R.10): "and one Turkish bank"; the 28 April action lists no Turkish bank.* No named Australian entity was found. Pathway via correspondent banking and de-risking: **plausible**, generic; Australia-specific: **unsupported**.
- **E4 Strait of Hormuz:** PortWatch figures reported by a third party show about 89 transits/day in February 2026 falling to about 5/day in March (secondary; primary unreached). Definitions across dashboards are not comparable, so only matching-definition comparisons should be used. ACCC reported petrol and diesel up about 50 cents/litre between 20 Feb and 11 Mar 2026 (secondary). Status: **plausible** for fuel price pass-through, on secondary dated sources only; LNG pathway **unverified**.

## R.6 Corporate and supplier, ACLED/Crossref/arXiv, registrations, OpenAlex

- **Corporate:** the composite-distress approach can be tested on Carillion and Dick Smith. The Dick Smith FY2015 report is a genuine pre-event composite-type signal (rising net debt, facility drawdown). Carillion's pre-event signals are real (dividend versus cash, creditor growth) but not ratings-based. Alternative explanations include inventory timing (Dick Smith) and an accounting restatement that was not foreseeable (Carillion). **Maturity: Validated (checkable dated facts for two cases); not "intelligence demonstrated" and not a predictive tool.**
- **ACLED:** licence (EULA §3.1, §7.1) limits use to non-commercial purposes; dashboards that serve raw or near-raw rows and any LLM or training use need written consent or a Research licence. **This is a blocker for those uses, not just an endpoint problem.**
- **Crossref:** the 429 responses are documented as public-pool behaviour. The documented fix is the polite pool with a contact address, which needs the Captain's approval before any address is used. Metadata is CC0; the Retraction Watch database is free through the REST API.
- **arXiv:** OAI-PMH is the documented route (one request every three seconds; metadata CC0; per-paper licence in the record). No account is needed.
- **Registrations (documented):** ReliefWeb needs an approved appname (reuse governed by its terms); UCDP downloads are free under CC BY 4.0, with the API token requirement unresolved; FIRMS needs an emailed MAP_KEY (5,000 transactions per 10 minutes); Semantic Scholar licence is CC BY-NC or ODC-BY with no redistribution, and a key is optional; Cloudflare Radar data is CC BY-NC 4.0 and needs an account and a custom token. **None has been requested.**
- **OpenAlex developmental sample:** the Scheffer 2009 early-warning framework is being challenged at title level (2025 *Nature Climate Change* paper; abstract unread). A systemic-risk paper flagged as retracted in 2024 still has 28 citing works (16 in 2025, 10 in 2026). Both are checkable outputs (maturity: **Validated**, as examples only), not evidence of value until tested.

## R.7 Revised status of the programme

| Workstream | Status |
|---|---|
| H1–H6 replay | Done; H1–H4 inconclusive on this data, H5–H6 not testable |
| Live signal sample | One snapshot; deduplication works; novelty not measured |
| Historical cases | Primary evidence read; several earlier claims corrected |
| Geopolitical transmission | Secondary-heavy; primary hosts unreachable |
| Registrations and alternatives | Documented; nothing requested |
| Developmental intelligence | Sample done; retraction and citation examples |

**Still open:** a second live snapshot for novelty; a stored-band replay for H3; primary access to the four unreachable hosts (requires allowlisting, which the Captain would need to decide); a comparison-period search for each historical case; and the ACLED consent question.

## R.8 Revision 4 additions (3 December 2026, partial)

Revision 4 adds three completed workstreams. Two workstreams (primary verification of 2026 transmission claims; historical comparison periods) and the sustained collection run are still in progress and are not reported here.

### R.8.1 H3 on stored per-event dispositions (replay, no threshold tuning)

Replayed on the stored dispositions in `events_export_v3-2026-11-24.json`, not on re-scored thresholds. 18 scored records. Counts as recorded in the replay: ESCALATE 1 of 1; WATCH 9 of 12; BRIEF 1 of 3; REFERENCE 1 of 1; SUPPRESS 0 of 1.

Reading: WATCH outperformed BRIEF, the inversion pattern H3 tests for. The sample is far too small to act on. Maturity: Discovered (replay only). No production threshold or disposition was changed.

### R.8.2 Conflict and humanitarian sources without ACLED

Scope: no accounts, keys or tokens created; no contact made. ucdp.uu.se and developers.cloudflare.com do not resolve from this session, so licence statements for those pages come from search snippets and are marked unverified.

| Source | Licence (private, non-commercial) | Access from this session | Assessment |
|---|---|---|---|
| UCDP GED | Secondary snippet says CC BY 4.0 (unverified on ucdp.uu.se) | API returns 401 (token required); bulk download host not allowlisted | Most useful non-ACLED event source, blocked by access. Needs a Captain decision on a token and on allowlisting ucdp.uu.se |
| GDELT 2.0 | Its About page states unlimited and unrestricted use with credit; no named open licence | Raw files reachable without an account; DOC API throttled (429) | Cheapest to test next; measures media attention, not ground truth |
| ReliefWeb API | Reuse follows third-party rights in reports (ToS not read) | Requires an approved appname; unregistered names disabled since 1 Nov 2025 | Registration needs an account, out of scope |
| CrisisWatch | No reuse licence found; contact Crisis Group before republishing | Public web, monthly trend arrows | Useful for calibration, not event counts |
| Uppsala/PRIO datasets, OSINT aggregators | Not checked | Not checked | Not assessed |

Cloudflare Radar (value assessment, documentation only): unauthenticated probe returned error 9106 (missing auth header). Radar API data is CC BY-NC 4.0 on the English About page; the French page says CC BY 4.0, which conflicts and needs checking. Value: government-directed shutdown labels that separate shutdowns from failures, device and protocol mix, AI-crawler share. It would not resolve the Telstra/Optus BGP blind spot. Rating: P2 candidate, needs a token the Captain must approve.

Recommendation: GDELT is the cheapest next test; UCDP GED is the strongest but needs the Captain's decisions on allowlisting and a token.

### R.8.3 Developmental intelligence examples (OpenAlex, 12 requests, unauthenticated)

Five examples, each with an abstract read. Strength is the agent's own rating; citations were not used as a quality signal.

1. **Distress versus default contagion** (systemic risk; OpenAlex W2978992061, Mathematical Finance, 2020). Contagion starting at distress, not default, can change stress-test results; the risk depends strongly on recovery-rate assumptions. Strength: moderate (analytic results, one dataset). Validated (abstract read).
2. **Robust Decision Making and scenario neutrality** (foresight; W4306852593, Environmental Modelling & Software, 2022). Changing the probability weighting of futures changes which option ranks first. Strength: transparent method, one flood case. Validated (abstract read).
3. **Insurance pricing for resilient power distribution** (complex systems; W4361799694, CSEE JPES, 2023). Premiums depend on how the network responds to failures. Strength: illustrative (simulation on a benchmark network, no empirical loss data). Validated (abstract read).
4. **Safety culture in Spanish nuclear plants** (organisational resilience; W3120007575, Applied Sciences, 2020). Plants plan better than they adapt. Strength: broad cross-sectional survey data, self-reported, no causal claims. Validated (abstract read).
5. **Operationalising anticipatory governance** (emerging technology; W319866176, a 2010 doctoral dissertation, no DOI). Conceptual argument with two narrow nanotechnology cases. Strength: limited. Validated (abstract read).

Gaps: the early-warning-indicator critique (W4415980018) was read only as a truncated abstract and is recorded as Discovered only. No outcome study on emerging-technology foresight was found. Method limits: keyword search, six results per query, no citation-graph expansion.

Maturity of all five: Validated. None reached "intelligence demonstrated": each is a single abstract read with no test against outcomes.

### R.9 Historical comparison periods (SA storm warnings and corporate distress)

Source: research agent, 3 December 2026, primary and contemporaneous sources where retrieved (AEMO final report, ASX filings, SmartCompany, ABC, InDaily, The New Daily, House of Commons Library). Labels: **Contemporaneous** = record dated before the comparison event; **Retrospective** = written afterwards. Figures below are as reported by the agent and have not been independently re-read in this revision, except where marked.

**Part A: storm periods and electricity-system warnings**

| Period | Storm warnings before event | Pre-event electricity notice | System failure | Statewide outage |
|---|---|---|---|---|
| 28 Sep 2016, SA (blackout) | BoM severe weather warnings from 27 Sep; severe thunderstorm warnings at 10:40, 12:57, 14:40, 15:54 (AEMO; a further 17:52 warning was after the event) | None. Earliest AEMO notice 16:25, after the event | Yes: 275 kV lines faulted about 16:17; Black System 16:18 | Yes, about 850,000 customers |
| 27–28 Dec 2016, SA | Not retrieved | Not found | Mostly distribution: 300+ powerlines damaged | No: about 155,000 properties at peak |
| 12 Nov 2016, Mildura, Vic (not SA) | Not retrieved before event | Not found | Outages only | No, local |
| 19 Nov 2026, Eyre Peninsula, SA | SES relayed severe thunderstorm warnings; BoM issue times not retrieved | None found | Two major towers down, a third damaged; cause under investigation | No: about 24,000 properties |

Findings:
- No specific electricity-system warning existed before the 2016 blackout. The only pre-event signal was the storm warning.
- Warning-only rule (flag any SA day with a damaging-wind warning): AEMO reports damaging-wind warnings on 617 days since 1 January 2006 (Retrospective, footnote 10 of the AEMO report; re-read 4 December 2026). The count does not include thunderstorm-only days. It catches the blackout but produces about 616 non-blackout flags, precision about 1 in 617.
- Specific-electricity-warning rule: 0 of 1 on the blackout, 0 false alarms. Silent before failure in all four periods as far as public sources show.
- Lesson at face value is operational (AEMO's recommendation to monitor forecast changes), not a public alert. Recorded as a historical lesson, not a validated detection rule.
- Date check: the Nov 2026 storm is dated 19 Nov on the ABC and the InDaily metadata; the InDaily body text says 18 Nov. 19 Nov was used. AEMO's text gives the blackout time as both 16:18 and 4.18pm.

**Part B: corporate-distress comparisons**

| Company, period | Public signals (dated) | Outcome within about two years | Agent's classification |
|---|---|---|---|
| Dick Smith, FY2015 (report 18 Aug 2015) | Net debt $41.0m at 28 Jun 2015 (ASX, contemporaneous); two profit warnings in 2H2015 and a $60m stock write-down (SmartCompany; R.4 labels these "post-event", unresolved) | Voluntary administration 4 Jan 2016 | True positive |
| Carillion, 2016 accounts | Dividends above operating cash over 2012–16 (Commons Library £63m; FT figure £217m on a different basis); 2016 single-year figure not verified | First public profit warning 10 Jul 2017; collapse Jan 2018 | True positive, but the 2016 signal is weaker than the 2017 warning |
| Myer, FY2015 (results 1 Sep 2015) | Net debt up $40m to $388m; working capital outflow $56m; no final dividend; profit down about 21% (ASX results) | Still trading; no insolvency found | False alarm |
| Slater & Gordon, FY2016 (results Aug 2016) | Net debt up from A$614m to A$682m; A$1.02bn loss (ABC, ASX) | Directors' going-concern conclusion Feb 2018; still trading Aug 2018 | Classed as false alarm |
| Pacific Brands, FY2015 | Net loss $97.7m, no interim dividend | Not verified | Not counted |

Corrections and limits from my review of this table:
- **Slater & Gordon is not clearly a false alarm.** A going-concern conclusion in Feb 2018 falls within about 18 months of the August 2016 results, so it is inside a two-year window. The agent's "still trading" classification is therefore not established. Recorded as unresolved; it may be a true positive on a looser definition of distress. The February 2018 date was not confirmed on 4 December 2026 (see FINAL, "Review of corrections, 4 December 2026").
- The rule (rising net debt, profit warning, dividend or cash pressure) was chosen after the fact from companies with known outcomes. It has no denominator. Precision of 50% on four cases says nothing about how often ASX companies show the same signals without failing; that needs a full screen.
- Dick Smith's "$70.5m drawn" figure was not found in the ASX text read and is not used. This conflicts with the earlier R.4 wording and is unresolved.

**Status:** Historical comparison periods are recorded as Validated for the dated facts that were read from primary or contemporaneous sources, and as Discovered for the rule results. No rule has reached "intelligence demonstrated": there are too few cases and the cases were selected by outcome.

### R.10 Primary verification of 2026 transmission claims (3 December 2026)

Method: primary sources only where reachable (federalregister.gov API, ofac.treasury.gov recent-actions pages, mofcom.gov.cn press briefings and news index, portwatch.imf.org homepage and pages). 26 requests used. No memory consulted.

| Item | Verified result | Label | Change from earlier revisions |
|---|---|---|---|
| BIS "Addressing Remote Access to Advanced Semiconductors" (Doc 2026-23529, 91 FR 74970) | Interim final rule, published and effective 19 Nov 2026; comments close 19 Jan 2027. Covers remote compute access by overseas data centres for companies headquartered in D:5 or Macau; customer due diligence; licence requirement for Indonesia, Malaysia, Singapore, Thailand and Brazil with a US-headquartered exception; rescinds the AI Diffusion Rule | Primary (API record and abstract) | The "16 Nov" date is most likely the public-inspection date (inference) |
| BIS rule and Australia | Australia does not appear in the five named countries. A text search of the rules published 19 Nov for "Australia" returned zero hits. Full text was not retrieved: unblock.federalregister.gov returned 403 | Primary (search), full text not reached | Australia-hosted tenants fall in only through D:5 or Macau customer control; thresholds unverified |
| OFAC 24 Apr 2026 shadow-fleet designations | Confirmed. Vessels under Panama, Comoros, Marshall Islands and China/Hong Kong entities; no Australian entity | Primary | None |
| OFAC 28 Apr 2026 shadow banking | Confirmed as a shadow-banking action. **No Turkish bank is listed.** Only a Turkey link is one individual with Istanbul and Turkish nationality | Primary | **Correction:** earlier "includes a Turkish bank" is refuted |
| OFAC 14 Jul 2026 Shamkhani network | Confirmed: individuals and entities in UAE, Singapore, India, UK, Marshall Islands, St Kitts and Nevis, Hong Kong and BVI; about 20 vessels; Iran GL Z | Primary | None |
| MOFCOM rare-earth suspension "Announcement No. 70, extended to 10 Jan 2027" | **Not confirmed.** The only primary text found is a 26 Nov 2026 spokesperson reply on continuing the Kuala Lumpur consultation arrangement. It gives no announcement number, measure list or dates. The homepage's 2026 announcements run to No. 66; no No. 70 found | Primary (transcript only); announcement not located | **Correction:** "No. 70" is unresolved. An unverified recollection is that Announcement 2025 No. 70 suspended 2025 measures until 10 Nov 2026, so the number may conflate 2025 and 2026 instruments. Treat the 10 Jan 2027 date as unverified |
| PortWatch Hormuz monthly transit counts, Jan–Jun 2026 | **Not obtained.** The chokepoint and methodology pages are client-rendered with no numbers. Data sits on an ArcGIS Hub host (imf-dataviz.maps.arcgis.com) that is not on the allowlist. Both monthly and weekly cadences are stated on the site | Primary (text), data not accessed | Cadence unresolved for this series |

Decision needed from the Captain (not requested by the agent): whether to allowlist the ArcGIS Hub host for PortWatch CSV download. This is a persistent network change, so it waits for explicit approval. The federalregister.gov full text host (unblock.federalregister.gov) is also refused and would need the same decision if full BIS text is wanted.

Status: items above are Validated where primary text was read, and Discovered where unresolved. No item reached "intelligence demonstrated".

### R.11 UCDP licence confirmed on the primary page (3 December 2026)

After the Captain's go-ahead, ucdp.uu.se was added to the environment allowlist (one exact host, saved via the approval prompt). The downloads page (https://ucdp.uu.se/downloads/) was then read directly, with no account and no token.

- States that all UCDP datasets are free of charge and licensed under CC BY 4.0, with the requirement to cite the publications listed with each dataset. This confirms the licence that R.8.2 had marked unverified.
- The Georeferenced Event Dataset (GED) is listed as Global version 26.1. The API still needs a token (unchanged from R.8.2), so bulk download is through the downloads page, not the API.
- The GED file itself was not downloaded in this revision. Its size and column list are not yet verified.
- Status: UCDP GED licence is Validated (primary). Its use for this platform's research is permitted under CC BY 4.0 with citation. Its data values are not yet tested.

No UCDP or Cloudflare token has been created. Both remain Captain decisions.

### R.12 UCDP GED v26.1 scoping (single download, 3 December 2026)

One download of `ged261-csv.zip` (39 MB, HTTP 200) from the UCDP downloads page, to a scratch directory. Scoped by streaming the archive; nothing was extracted to disk or executed.

- Archive holds one file, `GEDEvent_v26_1.csv` (274 MB uncompressed).
- 49 columns, including `year`, `type_of_violence`, `country`, `region`, `latitude`, `longitude`, `where_prec`, `date_prec`, `event_clarity`, `best`, `high`, `low`, `deaths_civilians`, `source_article`, `source_date`.
- 417,968 event rows, years 1989–2025, 126 distinct countries.
- Rows per year rise sharply: 17,316 in 2021, 21,013 in 2022, 27,422 in 2023, 30,066 in 2024, 25,770 in 2025. Part of the rise may reflect coverage growth, not only violence; not tested here.
- Coverage ends in 2025, so it does not cover the 2026 storm or distress periods. It is a structural baseline only.
- Licence: CC BY 4.0 on the downloads page (R.11). Cite UCDP on any use.

Status: dataset structure is Validated (direct read of the file header and counts). Whether its trends are useful as an early-warning signal is not tested. No token used.
