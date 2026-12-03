# Extended Intelligence Collection Research Programme: Report (3 December 2026)

Status: **first-pass report, partially complete.** It records what was validated, what failed, and what remains. It does not meet the directive's indicative quantities (75–150 feeds, 10–15 ecosystems, 10–15 historical experiments, 5–10 live experiments). The reasons are in section O.

Scope and boundaries: research only. No production systems, platform code, production source configuration or scheduled jobs were changed. No publisher was contacted. No credentials, accounts or paid services were created or purchased. The discovery register (`docs/INTEL-DISCOVERY-REGISTER-2026-12.md`) is **not** edited, because the Captain asked for a new report rather than a continuation. Reconciliation of the register is listed in section O.

Environment changes made under the Captain's authority (environment `tjrhq`, personal, limited network):

| Batch | Hosts | Result |
|---|---|---|
| Earlier: feed hosts (9) | krebsonsecurity.com, www.bleepingcomputer.com, therecord.media, www.aspistrategist.org.au, rss.arxiv.org, feeds.bbci.co.uk, www.esrb.europa.eu, www.federalreserve.gov, www.telecompaper.com | Saved |
| Earlier: research hosts (10) | api.gdeltproject.org, api.openalex.org, api.crossref.org, api.semanticscholar.org, stat.ripe.net, www.ripe.net, api.ioda.inetintel.cc.gatech.edu, api.mediacloud.org, api.cloudflare.com, bgp.tools | Saved |
| Widened (6) | api.reliefweb.int, ucdpapi.pcr.uu.se, api.acleddata.com, firms.modaps.eosdis.nasa.gov, search.mediacloud.org, data.gdeltproject.org | Saved |
| Widened (news, government, trade) | rss.nytimes.com, www.abc.net.au, www.sbs.com.au, www.cisa.gov, www.ftc.gov, www.fiercetelecom.com, www.lightreading.com | Saved |
| Widened, rejected | www.theguardian.com | **Rejected by the environments service on two attempts. Not in the allowlist.** |

Probe outputs are in `/tmp/claude-0/-workspace-TJRHQ/f06abba1-f9cb-5195-b1f3-5029af52f7cd/scratchpad/probe2/` and `.../probe3/`. Probes were one request per endpoint, except for one ACLED retry. Requests used a descriptive user agent and no personal details.

---

## A. Executive discovery synthesis

Guiding question: *what could this platform tell me that I would not otherwise know, discover or think about?*

1. **Feed-level collection is cheap and mostly works for the sources tested.** Of the RSS and Atom endpoints tested in this pass, the ones that loaded and returned items were: NYT World, ABC News (feed 51120), SBS News, Krebs on Security, Federal Reserve press releases, Hugging Face blog and Google Cloud status. Each returned 10 to 925 items on one request. Several earlier feeds were already validated (section C.2). The main obstacle is finding the correct URL, not access. Four guessed feed URLs were wrong (ESRB, FTC, Light Reading, Telecompaper), and two origins refused automated access (CISA, Fierce Telecom).
2. **Two sources are structurally useful for early detection, with caveats.** The USGS all-day earthquake feed returned 217 events with the latest at 2026-12-03 09:11 UTC. That shows a live, timestamped, machine-readable event stream. Krebs and the Federal Reserve feed show timestamp lag from publication to the platform, which can be measured on each poll.
3. **Measurement ecosystems are reachable but hard to interpret.** IODA and RIPE Stat respond, but the Tonga positive control returned empty data and the Telstra AS1221 series was flat for 96 points (see F.2). Until those are resolved, BGP-based detection of Australian carrier outages should be treated as unproven, not as a working early-warning channel. The Telstra and Optus BGP findings in the register (negative results) stand.
4. **The large aggregators are mostly blocked by keys, quotas or the proxy, not by the platform.** ReliefWeb returned 400 (needs a registered app name), UCDP returned 401, FIRMS returned 400, and ACLED failed at the proxy tunnel (502) even after allowlisting. Each needs a decision (section O) before further probing is worthwhile.
5. **Earlier evidence still holds.** OpenAlex answers without a key, GDELT DOC is rate limited to one request every five seconds, Semantic Scholar needs a key for reliable use, Cloudflare Radar needs an authorisation token, and bgp.tools needs a descriptive user agent.
6. **Biggest gap remains unchanged:** no source in this pass measures corporate or supplier distress directly (section G). Feeds of announcements exist, but no tested source yet provides an independent distress signal.

---

## B. Prioritised source and collection opportunity register

Priority key: **P1** implement later once validated and decided; **P2** worth a focused experiment; **P3** keep for later; **—** not recommended now.

| # | Opportunity | Domain | Verification status | Priority |
|---|---|---|---|---|
| B1 | USGS all-day earthquake GeoJSON | Natural hazard, physical infrastructure | Live-validated (200, 217 features, latest 2026-12-03 09:11 UTC) | P1 |
| B2 | Federal Reserve press releases feed | Monetary and financial policy | Live-validated (200, 20 items, latest 2026-12-01) | P1 |
| B3 | Krebs on Security feed | Cyber threat | Live-validated (200, 10 items, latest 2026-12-02) | P1 |
| B4 | Hugging Face blog feed | AI and technology | Live-validated (200, 925 items, latest 2026-12-03) | P2 (high volume; needs filtering) |
| B5 | Google Cloud service health Atom feed | Cloud and digital infrastructure | Live-validated (200, 1 entry, feed last updated 2026-11-05) | P1 (verify it stays current before relying on it) |
| B6 | NYT World feed | International journalism | Live-validated (200, 53 items) | P2 |
| B7 | ABC News feed (ID 51120) | Australian journalism | Live-validated (200, 25 items) | P1 |
| B8 | SBS News feed | Australian journalism | Live-validated (200, 25 items) | P1 |
| B9 | RIPE Stat announced-prefixes (per ASN) | Routing | Live-validated (200, AS4637: 784 prefixes, status ok) | P2 (needs baseline design) |
| B10 | IODA raw signals (country and ASN) | Connectivity | Live-validated for AU and ASN1221; empty for Tonga | P2 (coverage unresolved) |
| B11 | OpenAlex | Research discovery | Live-validated earlier (200, no key) | P2 |
| B12 | GDELT data host (`lastupdate.txt`) | Global events index | Live-validated (200, 319 bytes; content not parsed) | P2 |
| B13 | ReliefWeb | Humanitarian | Reachable, 400 (app name needed) | P3 until decided |
| B14 | UCDP | Conflict | Reachable, 401 | P3 until decided |
| B15 | ACLED | Conflict | Proxy tunnel 502, two attempts | — until proxy path resolves |
| B16 | FIRMS | Fire and thermal anomalies | Reachable, 400 on the endpoint tried | P3 until a key is decided |
| B17 | Media Cloud search | News discovery | Landing page 200; API untested | P3 |
| B18 | Cyber.gov.au advisories feed | National cyber threat | Tunnel failure (000) on guessed feed URL | P2 once the correct URL is found |
| B19 | Telstra, Optus, ACMA and AEMO outage/notice feeds | Telecom and energy | Not tested in this pass | P2 (earlier register notes apply) |
| B20 | Guardian | International journalism | Not allowlisted; rejected | — |

---

## C. Validated RSS and syndication catalogue

### C.1 Validated in this pass (3 December 2026)

| Source | URL | HTTP / type | Items | Latest item | Notes |
|---|---|---|---|---|---|
| NYT World | https://rss.nytimes.com/services/xml/rss/nyt/World.xml | 200 / XML | 53 | not extracted | Validated |
| ABC News (51120) | https://www.abc.net.au/news/feed/51120/rss.xml | 200 / RSS | 25 | not extracted | Validated; check feed title before wiring |
| SBS News | https://www.sbs.com.au/news/feed | 200 / XML | 25 | not extracted | Validated |
| Krebs on Security | https://krebsonsecurity.com/feed/ | 200 / RSS | 10 | 2026-12-02 15:17 UTC | Validated; the register's redirect question is resolved (direct URL works) |
| Federal Reserve press | https://www.federalreserve.gov/feeds/press_all.xml | 200 / XML | 20 | 2026-12-01 21:00 UTC | Validated |
| Hugging Face blog | https://huggingface.co/blog/feed.xml | 200 / RSS | 925 | 2026-12-03 05:01 UTC | Validated; large archive, dedupe required |
| Google Cloud status | https://status.cloud.google.com/en/feed.atom | 200 / Atom | 1 entry | feed updated 2026-11-05 | Validated; sparse, see section I |
| USGS all-day quakes | https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson | 200 / GeoJSON | 217 events | 2026-12-03 09:11 UTC | Validated; GeoJSON, not RSS |

### C.2 Carried from the register (validated earlier, not re-tested here)

| Source | URL | Items | Latest | Source of record |
|---|---|---|---|---|
| BleepingComputer | https://www.bleepingcomputer.com/feed/ | 15 | not recorded | Register 10.1 |
| The Record | https://therecord.media/feed | 5 | not recorded | Register 10.1 |
| ASPI Strategist | https://www.aspistrategist.org.au/rssfeed/ | 10 | not recorded | Register 10.1 |
| arXiv cs.CR | https://rss.arxiv.org/rss/cs.CR | 55 | not recorded | Register 10.1 |
| BBC World | https://feeds.bbci.co.uk/news/world/rss.xml | 29 | not recorded | Register 10.1 |
| RBA Financial Stability Review | https://www.rba.gov.au/rss/rss-cb-fsr.xml | not recorded | 2026-03-19 (stale for this purpose) | Register 10.1 |

### C.3 Not validated (failed or wrong URL)

| Source | Result | Next step |
|---|---|---|
| ESRB publications feed (guessed URL) | 404 | Find the correct URL from the ESRB site before retrying |
| Telecompaper `/rss` | Returns HTML, not a feed | Find the real feed URL |
| FTC press feed (guessed URL) | 404 | Find the correct URL |
| Light Reading `rss_simple.asp` | 404 | Find the correct URL |
| CISA advisories `all.xml` | 403 (origin refused) | Not circumvented. Use an alternative source or accept a gap |
| Fierce Telecom `/rss/xml` | 403 (origin refused) | Not circumvented |
| Cyber.gov.au alerts feed (guessed URL) | Tunnel failure (000) | Retry later with the correct URL |
| Guardian `/world/rss` | Not allowlisted; blocked | Remains excluded |
| GA earthquakes (homepage) | HTML only, no feed found | Look for an official feed or use USGS (B1) |

### C.4 Permission to automate

Feed availability does not establish permission to automate collection. Before wiring any feed in, check the publisher's terms. Several feeds here are general-purpose syndication (Krebs, Fed, Hugging Face). Origin refusals (CISA, Fierce Telecom) must be respected and not worked around.

---

## D. Intelligence ecosystem comparison

| Ecosystem | What it offers | Access tested this pass | Status and evidence | Limits |
|---|---|---|---|---|
| GDELT (data host) | Global event and news index files | `lastupdate.txt` 200 | Live-validated (reachability) | Content not parsed in this pass |
| GDELT DOC 2.0 API | Keyword search over news | Earlier session | 429 when called faster than one request per five seconds | Requires request pacing; GDELT suggests Web NGrams for heavy use |
| Media Cloud | News discovery | Landing page 200; API not tested | Earlier observation: `api.mediacloud.org` did not resolve; re-test needed | Terms prohibit reselling the key or access |
| ReliefWeb | Humanitarian reports and disasters | 400 (needs app name) | Reachable, not validated | Requires registered app name |
| UCDP | Conflict event data | 401 | Reachable, not validated | Auth or version path to confirm |
| ACLED | Conflict event data | Proxy 502, twice | Not reachable | Blocked at proxy |
| FIRMS | Fire and thermal anomalies | 400 | Reachable, not validated | Area-based API key likely required (not verified) |
| OpenAlex | Scholarly works | Earlier session: 200 without a key | Live-validated (earlier) | 297,681,520 works in the index (earlier observation) |
| Crossref | Scholarly metadata | Earlier session | Used earlier; see register | — |
| Semantic Scholar | Scholarly search | Earlier session: 429 without a key | Needs a key | Key decision needed |
| IODA | Internet connectivity signals | AU and ASN1221: data; Tonga: empty | Partly validated | Empty results are not evidence of no outage (see F.2) |
| RIPE Stat | Routing data per ASN | AS4637: 784 prefixes | Live-validated | Low-visibility routes excluded (per API message) |
| bgp.tools | BGP data | Earlier: 403 with default UA; works with descriptive UA after a 307 | Partly validated | — |
| Cloudflare Radar | Internet measurement | Earlier: error 9106 (needs authorisation) | Not usable without a token | Token not created; needs `request_credential` if wanted |
| USGS earthquakes | Seismic events | Live | Validated | Global, near real time |

---

## E. Failure-mode observability matrix

Key: **Y** observable with this source; **P** partially; **N** not observable; **?** unknown, needs test.

| Failure mode | BGP / routing (RIPE Stat, IODA) | Feed / news | Seismic (USGS) | Cloud status feeds | Notes |
|---|---|---|---|---|---|
| Carrier backbone outage | P (unproven; negative results for Telstra and Optus) | Y (if reported) | N | N | Negative BGP result stands |
| Regional connectivity loss | P | Y if reported | N | N | Tonga control inconclusive |
| Cloud region degradation | ? | P | N | Y (when posted) | Feed sparse in this pass |
| Public service disruption | ? | Y if reported | N | N | Usually reported after onset |
| Cyber incident | N | Y (Krebs, BleepingComputer) | N | N | Feeds lag publication |
| Seismic event | N | P | Y | N | USGS timestamps reliable |
| Corporate distress | N | P (announcements only) | N | N | No independent measure tested |
| Policy action | N | Y (Fed) | N | N | — |

---

## F. Historical and live experimental findings

### F.1 Historical (carried from the register; no new historical experiments this pass)

- **Telstra outage (8 July 2026) and Optus outage (September 2025): BGP visibility at country and ASN level did not show the events.** This is a retained negative result. It shows BGP is not a sufficient detector for these failure types.
- **Telstra AS1221 IODA series: exactly constant across 96 points.** Unresolved data-quality question. It may be a fill value or a sensor artefact, not evidence of normal operation.
- **Tonga undersea cable cut (January 2022): IODA returned empty data** for the event window (`from=1642161600&until=1642420800`), the control window (`from=1640995200&until=1641254400`) and `ping-slash24`. This is a coverage gap. It is **not** evidence of a real outage or of no outage.

The directive asks for 10–15 historical experiments. Only three were available with usable evidence this pass. The rest need timestamped publication records and are listed for the next session (section L).

### F.2 Live experiments

| # | Experiment | Method | Result | Interpretation |
|---|---|---|---|---|
| L1 | Reachability across 24 candidate endpoints | One request each (plus one ACLED retry) | 10 usable (8 feeds, GDELT data host, RIPE Stat); 5 wrong URL or HTML; 2 origin-refused (CISA, Fierce Telecom); 6 API, key or proxy failures; 1 landing page only | Feed URL discovery and API keys are the bottlenecks |
| L2 | IODA AU and ASN1221 raw series | API calls | Data returned; AS1221 flat | Data-quality question |
| L3 | RIPE Stat AS4637 | API call | 784 prefixes, status ok | Routing data is available per ASN |
| L4 | Positive control (Tonga) | IODA country and ping | Empty | Coverage gap, inconclusive |
| L5 | Live quake feed | USGS GeoJSON | 217 events, latest 09:11 UTC | Timestamped, usable for early seismic signals |

The directive asks for 5–10 live experiments. Five were run, but two of them (L2 and L4) are inconclusive and do not produce intelligence yet. Experiments that answer the guiding question (cross-sector, supplier and transmission-pathway experiments) were not run.

---

## G. Collection blind-spot assessment

**Closable gaps (with available sources):**
- Timestamped machine-readable event feeds (USGS, Fed, Krebs, Google Cloud status) are now confirmed.
- Routing data per ASN is confirmed reachable (RIPE Stat).

**Partially mitigable gaps:**
- Connectivity outages: BGP and IODA coverage exists but has not detected the tested Australian carrier outages. Mitigation needs a second independent measure (service status, news, user reports), not more BGP.
- Corporate and supplier distress: announcements and regulatory notices can be collected, but there is no tested independent distress indicator.
- Conflict and humanitarian events: ACLED, UCDP and ReliefWeb are the obvious sources but are not usable yet (sections C.3 and D).
- Origin refusals (CISA, Fierce Telecom) create real gaps. They should not be worked around.

**Not currently addressable:**
- Non-English regional press beyond the feeds already identified (no translation pipeline has been tested).
- Source-independence checks: no test in this pass measured whether multiple feeds share one origin.
- Anything that requires paid data, an account or a token not yet approved.

**Under-represented sectors in this pass:** energy and utilities, water, transport and logistics, shipping and maritime, aviation, insurance and systemic risk, and Pacific Island affairs. No validated feed was found for these in this pass.

---

## H. Recommended continuous collection operating model (proposed, not tested)

This is a hypothesis to test, not a verified design. It separates collection frequency from analysis frequency, consistent with the directive.

| Layer | Cadence (proposed) | Method | Notes |
|---|---|---|---|
| Event feeds (USGS, Fed, Krebs, Google Cloud status) | Every 15–30 min | Conditional HTTP GET (ETag, Last-Modified) | Store first-seen timestamps separately from publication timestamps |
| News feeds (NYT, ABC, SBS, BBC) | Every 30–60 min | Conditional GET, dedupe on canonical URL | Headlines and descriptions only at first; full article retrieval only when investigated |
| Large archives (Hugging Face blog) | Every few hours | Incremental by last-seen GUID | Filter before storing |
| Routing and connectivity (RIPE Stat, IODA) | Hourly | Fixed ASN list, compare with rolling baseline | Needs baseline and gap handling; Tonga gap must be handled as unknown |
| Research (OpenAlex, Crossref) | Daily | Query by topic, incremental | No model calls per record |
| Analysis and briefings | Morning and evening | Synthesis of already-collected, already-scored items | Model calls only for escalated items |

**Source health:** track last successful fetch, item count change, and latest-item age. A source that stays "active but silent" for longer than its expected update interval should be flagged. The Google Cloud feed (last updated 2026-11-05) is an example of why this check is needed.

---

## I. Signal prioritisation and selective investigation (recommendations)

1. **Deterministic first pass.** Deduplicate on canonical URL and normalised title. Cluster by shared entities and time window. No model calls.
2. **Independent-origin counting.** Count distinct origins, not publications. Several outlets often republish one wire story. This was not tested in this pass and is a priority experiment (L-list).
3. **Novelty against a historical baseline.** A first-time entity is not automatically important. Score novelty against the entity's own history.
4. **Escalate on consequence as well as volume.** A credible, high-consequence signal (for example, a seismic event above a magnitude threshold in a population centre, or a cloud status incident) may warrant immediate investigation even with a single origin.
5. **Expire signals.** Signals that do not gain corroboration within a defined window should expire. Reopen when new evidence appears.
6. **Stale-source suppression.** Do not treat a silent source as evidence of calm. Flag it instead.

These rules were not measured against a real collection sample in this pass. Measurement (volume, duplication, false positives, missed developments, processing cost) remains outstanding.

---

## J. Intelligence collection economics and resource estimates (estimates, not measurements)

Assumptions: 50 feeds at 30-minute polling, conditional GET, average response a few kilobytes when unchanged.

- **Requests per day:** 50 feeds × 48 polls ≈ 2,400 requests. Most return 304 (not modified). This is low volume for any single host.
- **Model calls:** zero for collection. Model calls only for escalated items. The rate depends on how many items pass the deterministic filter, which has not been measured.
- **Storage:** dominated by item metadata. The Hugging Face archive (925 items) alone is small. Full-text storage is not needed for the first stage.
- **Paid services:** none recommended. Cloudflare Radar, Semantic Scholar keys and FIRMS keys each require a decision and an account, which is outside this pass.
- **Spending:** no purchases made, no existing spending limits changed.

---

## K. Immediate implementation opportunities

These are candidates for a later decision by the Captain, not instructions. Nothing has been sent to PDB.

1. Add USGS all-day earthquake GeoJSON as an event-stream source (B1).
2. Add the Federal Reserve press feed (B2) and Krebs on Security feed (B3) as validated feeds.
3. Add the ABC News (B7) and SBS News (B8) feeds as Australian journalism sources, after checking each feed's terms.
4. Add a source-health check for "active but silent" feeds, using the Google Cloud example.

---

## L. Opportunities requiring further experimentation

1. Resolve the Tonga IODA gap: test an ASN-level series for the cable operator's ASN and an alternative datasource.
2. Resolve the Telstra AS1221 flat series: determine whether it is a fill value.
3. Find the correct feed URLs for ESRB, FTC, Light Reading, Telecompaper, and Cyber.gov.au; retry the Cyber.gov.au host once more.
4. Test independent-origin counting on a real collection sample (duplicate wire stories across outlets).
5. Measure signal-tier behaviour (volume, duplication, false positives) on a fixed sample.
6. Test ReliefWeb and UCDP once the Captain decides on app name and key handling.
7. Historical experiments (10–15 required): candidate cases with publishable timestamps across telecoms, cloud, banking, energy, transport, supplier distress, and regulatory action.
8. Retest Media Cloud API resolution and GDELT DOC pacing with a 5-second spacing.

---

## M. Longer-term strategic opportunities

- A second independent measurement for connectivity events (service status pages, user-report aggregates where legally usable).
- Source-independence graph: link feeds by shared origin to reduce false confidence from duplication.
- Structured corporate and supplier monitoring using announcement and regulatory notices, with an explicit distress-indicator design.
- A calibration log: record each signal, its eventual outcome, and whether it was early, late or missed, to measure the platform's own performance.

---

## N. Rejected opportunities and reasons

| Opportunity | Reason |
|---|---|
| Guardian feed | Not allowlisted; the environment service rejected it twice. Not pursued further without a decision |
| CISA and Fierce Telecom feeds | Origins refused automated access. Not circumvented |
| Using Cloudflare Radar without a token | Requires authorisation. Not created |
| Treating BGP visibility as early warning for carrier outages | Negative results (Telstra, Optus) and an unresolved flat series make it unsuitable as a sole detector |
| Full-article retrieval at first pass | Unnecessary for initial signal value and raises permitted-use questions |

---

## O. Unresolved questions, limitations and decisions required

**Decisions needed from the Captain:**
1. **Guardian:** keep excluded, or accept a later attempt through an alternative route (not via a circumvention)?
2. **Keys and accounts:** ReliefWeb app name, UCDP and FIRMS keys, Semantic Scholar key, and Cloudflare Radar token. Each needs approval before a request is made.
3. **Register reconciliation:** the directive says to update the register, but the Captain's latest instruction says to write a new report. Should the register be updated with the corrections in section C (Krebs redirect resolved; RBA feed stale) and the new feeds, or left as the historical record?
4. **Commit and PR:** this report is an uncommitted file on the working tree. Committing it to `claude/au-intelligence-discovery-942m0s` would update the open draft PR #890. Confirm before pushing.

**Limitations:**
- The directive's quantities were not met. Eight feeds were validated in this pass (plus two data endpoints), against a target of 75–150.
- Ecosystem coverage in section D is partly from earlier sessions. Those observations have not been re-tested under the current allowlist.
- No historical experiments were run beyond three carried from the register.
- The Hugging Face and Google Cloud feeds were validated for reachability and item counts, not for content relevance.
- Absence of data (IODA Tonga) and flat data (AS1221) are not treated as evidence either way.

**Unresolved technical questions:** ReliefWeb app-name requirement; UCDP endpoint version; FIRMS endpoint and key; ACLED proxy path; cyber.gov.au feed URL; Media Cloud API resolution; GDELT DOC pacing under the current limit.

---

## P. Implementation handover for PDB (draft, not sent)

Per the Captain's constraints, nothing in this section has been sent to PDB, and PDB was not interrupted. This is a draft for the Captain to review first. It records what is known and what is decided, not instructions.

- **Validated feeds ready for review (subject to terms check):** USGS all-day GeoJSON; Federal Reserve press; Krebs on Security; ABC News 51120; SBS News; Hugging Face blog (with filter); Google Cloud status (with staleness check).
- **Ready to design, not to wire:** source-health ("active but silent") monitor; first-seen versus publication timestamps; conditional GET with ETag and Last-Modified.
- **Do not build yet:** BGP-only outage detection; anything depending on an unapproved key; any collection from origins that refused access.
- **Decisions pending:** items in section O.

Evidence for each item is in sections C and F. Probe outputs are in the scratchpad folder named in the header.
