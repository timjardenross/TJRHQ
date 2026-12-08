# Increment 5: intelligence reasoning (working record, 8 Dec 2026)

Status: development only. Production flags stay off. Nothing here is activated.

## Continuation directive (8 Dec) — state
Activation preconditions. Each must be confirmed by Prod Ops before any judgement call. No router activation by Transform.
1. Allowlist corrected: pending.
2. Bounded window authorised: pending.
3. Production state side effects (`record_outputs` digests in the production judgements state dir) isolated or controlled: pending.
4. Spend and provider controls effective: pending.

These were sent in mailbox 20261208T091155-pdb-db3ae0.

### Evidence cutoff disclosure
- **Production.** Morning briefs are generated at 06:01–06:29 local; `morning_cycle_id` is the Sydney date (Prod Ops, 8 Dec). Publication is at 07:00.
- **Replay.** Until now, the replay used 07:05 as the morning evidence cutoff. That is 36–64 minutes later than generation, so replay editions could include items the real edition could not have seen.
- **Harness.** The judgement harness defaulted to 06:30.
- **Correction.**
  - Both tools now accept per-day times: `replay_briefs.py --morning-times`, `dev_judgement_run.py --times`.
  - Runs use each day's recorded `generated_at` once Prod Ops supplies the 14 rows. Judgement runs are set a few minutes before generation.
  - Cutoff matters in practice: on 4 Dec the 06:05 and 06:30 samples differ (APRA Media Releases and APRA Publications enter at 06:05 because the ranking window shifts).
- **Analytical window.** The window is 72 hours back from the cutoff, the same as production `run_live`.

### Standalone first, cumulative later
- First runs send no standing judgements, so they test standalone contextual reasoning.
- Cumulative knowledge without hindsight needs as-of standing judgements. These are the register versions written before the cutoff, already present in the development register copy.
- The router, however, loads standing judgements from the live register by id. That gives the latest versions, which is hindsight.
- Options for later approval:
  - (a) the router reads standing judgements from a caller-named register directory;
  - (b) the caller sends as-of standing text in the request.

  Both change the route and need review. Neither has been built.

### Development drafts in the reader edition
- Judgements reach the edition only after evidence review. A development run's drafts have passed only the automatic claim checks.
- The development-only flag `PDB_DEV_UNREVIEWED_DRAFTS` (`replay_briefs.py --dev-drafts`) shows them as "DEVELOPMENT DRAFT, not evidence-reviewed" in two places:
  - the judgement section;
  - the significance edition's executive and connection lines.
- The flag is ignored for any register under /var/lib/tjrhq. Drafts that failed review are never shown.
- The harness stamps development records with their simulated run time, so replays see them at that time. Real run times and provenance go to `dev-runs.jsonl`.
- An offline end-to-end check used a drafter returning nothing: the register recorded `drafting_unavailable`, and no content was generated.

## Material control finding: allowlist inconsistent with source register (8 Dec)
- The external-processing allowlist `config/judgement_source_allowlist.json` (v2, 26 Nov) still admits Bloomberg, Financial Times, Guardian Australia and BBC News.
- The source register marked these restricted or escalate, and paused, on 29–30 Nov.
- Effect if the route had run on older evidence: material the register restricts could have been sent for external processing.
- Exposure to date: none observed.
  - The route is off.
  - The four sources produced 0 events 30 Nov–6 Dec.
  - The development harness excludes register-restricted sources.
- Owner: Prod Ops (production config). Correction is a precondition of the activation window.
- Structural cause: the two controls are maintained separately, with no consistency check. A check that fails when an allowlisted source is register-restricted is proposed, not built.

## Decision 1: development judgement runs
- Harness: `tools/intelligence/dev_judgement_run.py`. It runs the existing `judgements.run` and router task unchanged. No second reasoning authority is added.
- Isolation:
  - Evidence comes from the replay snapshot as it stood at 06:30 on each date.
  - The register is a development copy that holds only records written by that time.
  - `standing_ids` is always empty, because the router would otherwise load later versions from the live register (hindsight).
- Bounds: at most 8 candidates and 1 call per date.
- Dry run (no calls), 2–7 Dec: 12 eligible candidates per date. Between 139 and 928 per date are excluded as not on the allowlist. The sample sources are ASIC, APRA, CISA and Google Cloud bulletins.
- Blocked: the router has the judgement route switched off (`PDB_JUDGEMENT_ROUTE_ENABLED`). A bounded window was requested from Prod Ops (mailbox 20261208T090305-pdb-4393c5).
- Governance finding:
  - The allowlist (v2, 26 Nov) still lists Bloomberg, Financial Times, Guardian Australia and BBC News. The source register now marks these restricted or escalate, and they are paused.
  - The harness excludes register-restricted sources (tightening only). No 2–7 Dec sample drew on them.
  - The production allowlist needs a Prod Ops correction. I have not changed it.
- Known side effect: the route's `record_outputs` writes digests to the production state dir. Prod Ops has been asked to confirm this before any call.

## Decision 3: content-level classification
- Module: `intelligence/investigation_classification.py`.
- Each field and entry gets one class: independent reasoning, eligible public evidence, restricted publisher-derived, protected private context, uncertain, or metadata.
- Uncertain fails closed. Reasoning that shares a 4-word run with non-eligible material in the same record is downgraded to uncertain.
- Classification does not authorise disclosure.
- Investigation register copy: 72 records, 70 with withheld content. Field counts:

| Class | Fields |
|---|---|
| Independent reasoning | 345 |
| Protected private | 89 |
| Uncertain | 135 |
| Eligible | 0 |

- Why no evidence is eligible:
  - 173 entries are Federal Register of Legislation, which is not yet assessed.
  - APRA and RBA entries are recorded under variant names ("APRA", "Reserve Bank of Australia (RBA)") that do not match the allowlist. Exact matching is kept, so these fail closed.
  - The assessments under decision 2 would resolve most of this.
- Canonical identity (Captain, 8 Dec). `resolve_identity` maps a label variant to a registry `source_id` only when all of these hold:
  - the url is https;
  - the url sits under exactly one registered source url with a non-root path (bare-host registrations are ambiguous and ignored);
  - the label is one of the enumerated names of the organisation that owns that host.

  There is no similarity matching. Of 49 entries resolved, 36 resolve to allowlisted sources. Resolution does NOT change eligibility: `accept_resolved` stays off until the Captain approves.

## Decision 2: priority source assessments (register state, 8 Dec)

| Source | State | Register assessment |
|---|---|---|
| Federal Register of Legislation API | not configured | local AI yes; external not assessed |
| NSW ministerial releases | not configured | candidate; CC BY 4.0 copyright page; no feed |
| UK FCO, MoD, DESNZ; arXiv; Our World in Data | not in register | assessments needed |

- These were requested from Prod Ops individually, with collection, local processing, external processing and publication assessed separately.

## Additional acceptance considerations (Captain, 8 Dec: external benchmark)
These analytical characteristics come from the external weekly brief. Its template and its organisational-resilience scope are not adopted, and its content is not ingested or processed.
1. Contextual significance, not headline ranking.
2. Affected systems, dependencies and vulnerabilities.
3. Cascading and second-order consequences.
4. Forward indicators of deterioration and of stabilisation.
5. Practical, transferable implications. Two worked distinctions:
   - geographic diversification versus technology-dependency diversification;
   - technical restoration versus operational recovery.

The PDB must additionally show:
- cross-domain synthesis;
- cumulative understanding;
- intellectual development;
- independent reasoning;
- opportunity identification.

### Reference case: Transnet — PROVISIONAL DISCOVERY MISS
- Local replay evidence for 30 Nov–6 Dec holds 4,677 events. Results:
  - 0 mention Transnet;
  - 0 are tagged to Africa (geography is GLOBAL, AU or APAC only);
  - no collected source covers South African freight, ports or rail.
- Finding: the platform did not independently discover this development. This is a coverage gap, not a reasoning gap.
- The snapshot ends 6 Dec, so 7 Dec needs the assurance read path, which has been requested.
- Provisional gap type (to confirm against 7 Dec collection and publication timing):
  - **Not mainly an individual-source gap.** Adding one source would recover this example only, and the Captain has excluded that.
  - **Geographic coverage gap.** By publisher domain, 30 Nov–6 Dec events are US government 41%, Australian 24% and UK 5%. There are 0 African, Latin American or non-English Asian official domains.
  - **Thematic gap.** Freight, ports and logistics are thin: UK Department for Transport is the only producing source (22 events). Melbourne Airport produced 0.
  - **Structural weakness, the likely primary cause.** General international news discovery stopped with the 29–30 Nov restrictions: Bloomberg, Financial Times, Guardian Australia, BBC News and ABC News produced 0 events in the window. International developments are now found only when an AU, US, UK or EU official source reports them. No lawful general discovery channel has replaced the paused ones.
- Generalisable test. The other reference developments from the external brief, by name and date only (facts, not its text), would be checked the same way. That needs the Captain to supply the list. Its content is not ingested.
- The 7 Dec check needs text matching outside the assurance views. Prod Ops will decide whether the owner route may do it; if not, it is recorded as unassessable.

## Second continuation (8 Dec)

### Cutoff discrepancy in increments 1–4 (recorded)
- **The discrepancy.** All earlier replays (increments 1–4 and the product review packs) used a 07:05 morning cutoff. Production generates at 06:01–06:29.
- **Scale.** On 2–6 Dec, 34–276 events per day were collected between 06:00 and 07:05. Most of these arrived in the collection cycle around 06:05.
- **Morning references drawn from that interval (upper bound):**

| Run | References per morning |
|---|---|
| Increment 4 | 1–14 |
| Increment 3 | 2–12 |
| Increments 1–2 | 0–7 |

- **Effect on conclusions.**
  - Comparisons between the existing and transformed editions remain valid: both sides used the same cutoff and the same evidence.
  - Absolute content claims ("the edition showed X") may include items the real edition could not have seen.
  - Day-level findings that compared against the stored production text are unconfirmed until rerun. This includes the 4 Dec benchmark items and the 5 Dec ASIC/APRA losses.
- **Remedy.** Rerun 2–7 Dec with each day's recorded `generated_at` (`--morning-times`) once Prod Ops supplies the rows. The 72-hour production evidence window is unchanged.

### Publication integrity (principle accepted)
- **New** means published within the edition window: `eod_assessment.published_since`.
  - A date-only stamp counts from the start of its local day.
  - Undated items are never new.
- Where the rule applies:
  - the breadth view (significance edition);
  - regulator items (`policy_items`), under `EDITION_PUBLISHED_WINDOW_V1`. This is default OFF in production and on with the significance edition.
- Federal Register entries keep their own registration and commencement dates.
- Items collected since the previous edition but published earlier, and undated items, are counted separately and labelled, and are not presented as new. Presenting them as historical context is a later step.

### Identity resolution (approved)
- `accept_resolved` now defaults to on.
- A resolved entry is judged as its canonical source by the same source and content rules: register restriction, allowlist, public url and personal-health content.
- Entries in the restricted document store, or labelled restricted, never resolve.
- Investigation register copy: 22 fields are now eligible (previously 0), and 69 of 72 records still hold withheld content.

### Independent discovery: reference cases (unverified leads, Captain 8 Dec)
Local evidence covers collection from 30 Nov 03:02 to 6 Dec 05:33 UTC (16:33 Melbourne on 6 Dec). Matching is exact-term. Output is counts, ids, sources and timestamps only.

| Case | Status | Evidence |
|---|---|---|
| Gulf tanker attacks near UAE, 4–6 Dec | **Detected, suppressed by selection** | 2 gCaptain items (91e908ce, 6ab93631), collected about 2.5 h after publication, not suppressed by data rules. Neither appears in any replayed edition (existing, increment 3 or increment 4): the significance criteria found none of their stated criteria ("trade and shipping", 0 criteria). |
| Transnet Port Terminals cyberattack, 4 Dec | **Missed** | 0 events, though the date is inside the window |
| Saudi Taawanyah Tower, 3 Dec | **Missed** | 0 events |
| Riyadh Al Faisaliah Tower, 6 Dec | Missed to 16:33 on 6 Dec; remainder **unassessable** | 0 events |
| Eisenkot minority-government proposal, by 7 Dec | Missed to 6 Dec; 7 Dec **unassessable** | 0 events |
| Rotterdam Maasvlakte hydrogen pipeline fire, by 7 Dec | Missed to 6 Dec; 7 Dec **unassessable** | 0 events |
| Fed rate outlook, 8–9 Dec meeting | **Unassessable** (after the data) | US Federal Reserve Press produced 21 events in the window, none matching |

- **Detected late:** no case yet. Publication timing for the missed cases is unknown locally.
- **Reads requested:** 6–9 Dec reads for all seven cases (mailbox 20261208T092444-pdb-6c170a).
- **Increment 5 lesson.** The one detected case was lost to rule-based selection, which is exactly the gap contextual reasoning is meant to close. gCaptain is not on the external-processing allowlist, though, so the judgement route cannot reason over it until it is individually assessed. Recorded only: no source added.

### PRIORITY CAPABILITY GAP: loss of general international discovery
- **Measure.** Source register, 30-day counts to 29 Nov:
  - Sources now paused produced 1,076 of 1,177 (91%) high or medium-significance events.
  - Media alone produced 786 (67%), and all 8 media sources are paused.
  - Collecting and active sources produced 101 (9%).
- **Coverage after the suspensions** (collection 30 Nov–6 Dec):

| Dimension | Coverage |
|---|---|
| Geographic | US government domains 41%, Australian 24%, UK 5%, EU under 1%. Nothing from Africa, the Middle East, Latin America or Asia except through global or US domains. |
| Thematic | Strong in regulation, cyber advisories and cloud status. Thin in maritime and trade (gCaptain 27 events, UK Department for Transport 22). Absent in geopolitics, conflict and energy-market news beyond official releases. |
| Linguistic | 0 of 4,677 titles in non-Latin script: English only. |
| Source type | 23 collecting sources (rss 12, api 5, scrape 5, changedetection 1); 90 paused (rss 46, api 14, scrape 12, downdetector 10, uptime_kuma 6, changedetection 2). Official and specialist feeds added 3–4 Dec (UK FCDO, MOD, DESNZ, arXiv, gCaptain and others) partly restore official coverage. |

- **Consequences for the mandate:**
  - The PDB now learns of an international development only if an AU, US, UK or EU official body, or one of a few specialist feeds, reports it.
  - Events whose first public signal is news reporting (attacks, accidents, political manoeuvres, infrastructure failures abroad) are structurally undiscoverable. Five of the seven reference cases are of this kind.
  - Cross-domain synthesis and anticipation suffer most, because they depend on early, broad signals.
- **No new collection infrastructure and no source expansion.** Remedies need assessed, lawful general-discovery channels and are for Captain and Prod Ops decision.

## Third continuation (8 Dec)

### Judgement window (Prod Ops design, 20261208T092736)
- The window opens only after allowlist v3 (PR 920, with the four restricted sources removed) is reviewed and deployed.
- During the window, `PDB_JUDGEMENTS_DIR` points to a dedicated directory, so `record_outputs`, audit records and payloads stay out of production state. Production state is compared by hash when the window closes.
- Each payload is held and released by digest, and only if every publisher is allowlisted and not paused.
- The window closes automatically after 2 hours and avoids 06:00–08:00 and 17:00–19:00. Calls run one at a time, starting with 4 Dec.
- This design meets the four preconditions once PR 920 is deployed.

### Publication dates: four statuses, no assumed times
`eod_assessment.publication_status` assigns one of four statuses, from what the item itself states:

| Status | When |
|---|---|
| new | published at or after the window opened |
| published earlier | published before the window opened |
| undated | no publication date |
| same day, time not stated | a midnight-UTC stamp on the day the window opened |

- A midnight-UTC stamp is new only if its date is after the day the window opened. Such stamps can be either date-only items (51 in the snapshot) or exact timestamps that happen to fall at midnight (98).
- Correction: the earlier rule treated a midnight stamp as published from the start of its local day. That could mark as new an item published before the window opened. It was replaced the same day.
- **No hindsight:**
  - Replay availability depends on collection time alone (`Snapshot.getter`: `r["_at"] <= asof`, tested).
  - Publication status only decides labelling and whether an item is listed as new.
- All four statuses are counted separately in the edition.
- The production switch (`EDITION_PUBLISHED_WINDOW_V1`) stays off.

### Investigation classification
The 22 eligible fields do not make any record eligible as a whole. Mixed and restricted records remain undisclosed without field-level authority, and disclosure authority stays separate from classification.

### Why the significance criteria gave the Gulf tanker evidence no value (selection weakness)
This is a diagnosis only, using booleans and counts. No case-specific exception has been added.

**Item 91e908ce (5 Dec morning window):**
- 655 events, 169 breadth candidates, 108 meeting at least one criterion.
- The item met one criterion (a standing requirement match) and ranked 108th of 108. Only 8 places are shown, and the per-layer breadth guarantee needs 2 criteria.

**Item 6ab93631 (6 Dec evening window):**
- 0 criteria, so it was never eligible to be listed. Only 2 of 12 candidates had any criterion.

**Causes. These are general, not specific to this case:**
1. **Consequence is detected by vocabulary, not meaning.** Kinetic events reported with ordinary verbs ("struck", "hit") do not match the consequence terms ("attack on", "missile", "drone strike"). The criteria cannot recognise an attack on shipping as a consequence.
2. **Headline-only reporting is structurally disadvantaged.** Both items have no summary text, so there is less wording to match.
3. **Additive counting rewards verbose genres.** The top 8 were dominated by research abstracts scoring 4–5 lexical criteria (novel, strategic interest, learning, anticipation). Terse event reporting cannot compete.
4. **Strategic relevance is not modelled.** Chokepoints, energy and shipping routes, and Australia's dependence on imported fuel are not represented. A maritime attack near the UAE carries no connectivity value.
5. **Anticipatory value is not modelled.** There is no notion of an escalation sequence. Two related items 1.5 days apart were never linked, because linking is same-edition only and excludes the same domain.

**Implication.** The weakness is in rule-based significance assessment, which is the gap that contextual reasoning is meant to close. But:
- gCaptain is not on the external-processing allowlist, so the existing reasoning route cannot assess it. A gCaptain assessment has been requested from Prod Ops (20261208T094424-pdb-68ccb2).
- Local inference decisions are deferred pending Codex's workload discovery.
- Until then, the case stays **detected, suppressed by selection, and unavailable for analytical processing**.

### Discovery outcomes in four categories (reference cases, as of 8 Dec)

| Category | Cases |
|---|---|
| Never discovered | Transnet (4 Dec); Taawanyah Tower (3 Dec); Al Faisaliah, Eisenkot and Maasvlakte up to 6 Dec 16:33 |
| Discovered but suppressed | Gulf tanker attacks (2 items, selection) |
| Collected but unavailable for analytical processing | Gulf tanker attacks (gCaptain not assessed for external processing) |
| Assessed but not published | none yet (no reasoning run) |
| Unassessable | Fed outlook (after the data); 6 Dec evening to 9 Dec for all cases, pending the Prod Ops owner-run yes/no title match (requested). 7 Dec has 7 gCaptain items not yet checked. |

### Local inference
Deferred by the Captain pending Codex's AI workload discovery. No workflow has been designed around a particular model. Functional requirements and workload descriptions will be supplied if Codex asks.

## Fourth continuation (8 Dec): readiness while dependencies are resolved

### Historical availability: cutoff governs everything
- **Registers.** The judgement and investigation registers are filtered by record time (`at`).
- **Case register.** `investigations.jsonl` used to be copied unfiltered. It is now the append-only prefix written by the cutoff, with a matching mark (tested). `detail.txt`, a later output, is no longer copied.
  - Effect on increments 1–4: none. All 4 case rows date from 29 Nov, before 2 Dec.
- **Event rows.** Availability is decided by `collected_at`. Several fields may change after collection: `rank_score`, `suppressed`, `signal_status` (DUPLICATE), `published_at` and its basis, confidence and precision, `raw_summary` and `geography`.
  - The snapshot holds current values, and no as-of history is available locally.
  - Prod Ops has been asked whether these fields are write-once or have update history (20261208T095334-pdb-2c8b55).
  - Until answered, this is a **reconstruction limitation**: reconstructed editions can show the right items with today's rank, suppression and dating.

### Selection deficiencies (accepted as general capability findings)
1. Consequence recognition depends on vocabulary.
2. Concise and headline-only evidence is disadvantaged.
3. Criteria counting is biased towards verbose content.
4. Strategic and systemic context is insufficient.
5. Related developments and escalation over time are not recognised.

These apply across all domains. No keyword lists, case-specific scoring or demotion of intellectual content will be used. Each layer is to be assessed on its substantive value.

### Reference cases: separate dimensions
A case can fail at more than one stage. "Not observable" means after 6 Dec 16:33 local; this is not confirmed as a failure.

| Case | Discovery | Selection | Processing eligibility | Analytical assessment | Publication |
|---|---|---|---|---|---|
| Gulf tankers | detected (2 items, about 2.5 h after publication) | suppressed (criteria 1 and 0) | not established (gCaptain unassessed) | none (not eligible) | not published |
| Transnet | not detected (date in window) | n/a | n/a | n/a | not published |
| Taawanyah Tower | not detected (date in window) | n/a | n/a | n/a | not published |
| Al Faisaliah | not detected to 6 Dec 16:33; rest not observable | n/a | n/a | n/a | unknown after cutoff |
| Eisenkot | not detected to 6 Dec; 7 Dec not observable | n/a | n/a | n/a | unknown |
| Maasvlakte | not detected to 6 Dec; 7 Dec not observable | n/a | n/a | n/a | unknown |
| Fed outlook | not observable (8–9 Dec) | n/a | n/a | n/a | unknown |

### Gated sequence (ready; local script `/root/work/transform-out/run-increment5.sh`)
1. `reconstruct` runs once the generation times arrive: existing and increment 4 replays at those times. Then revalidate the 4 Dec benchmark, the 5 Dec ASIC/APRA omissions, selection and publication differences, and the reported gains.
2. `reason DAY` runs once Prod Ops confirms the window is open: 4 Dec first, then 2, 3, 5 and 6 Dec, one call each. Each run happens 5 minutes before that day's generation, with at most 8 candidates and no standing ids.
3. `edition` builds the replays with development drafts labelled.
4. Then: assemble the masked comparative pack, assess against the acceptance framework, and record spend from the ledger.

## Reconstruction at recorded generation cutoffs (8 Dec): revalidation of increments 1–4

### Method
- Cutoffs: each morning's recorded generation start (Prod Ops; 1–6 Dec, 06:03:16–06:06:55, to the second), with the 72-hour window. Evenings keep the replay's fixed times (no recorded evening times were supplied).
- Runs:
  - existing and increment 4 at the generation cutoffs (`edition-replay5/{existing,increment4}`);
  - a same-code control at 07:05 (`*-0705`), so cutoff effects are separated from code changes.
- The comparison works per section: bullet counts, bullet hashes and exact registry source names only.
- **Evidence status:** historically available evidence (collection time up to the cutoff), represented with present-day field values. This is NOT an exact historical reconstruction, because mutable event fields are unverified (20261208T095334). 7 Dec cannot be replayed: the metadata views hold no text.

### Cutoff effect (same code, 07:05 compared with generation start)
- **Existing edition:**
  - 4 Dec: the 07:05 replay had 5 ASIC Enforcement items and an ASIC executive line that the real edition could not have seen (collected after 06:06:33).
  - 5 Dec: the priority section goes from 6 to 4 items, and the professional section's composition changes.
  - 6 Dec: the priority section goes from 3 to 6 items and the professional section from 3 to 8. Different collection timing moves items between editions.
- **Increment 4:** 4 Dec lost the iTnews and NBN items, which were late arrivals. 2, 3, 5 and 6 Dec are unchanged apart from counts.

### Defect found and fixed during revalidation
- ASIC and APRA publish date-only stamps.
- The development publication rule excluded regulator items dated the day the window opened ("same day, time not stated"): 17 items on 3 Dec. That over-suppressed relevant regulator evidence.
- Now (`policy_items`):
  - items stated as published before the window are excluded;
  - items with no stated time, or no date, are kept and labelled "newly collected, not confirmed as newly published";
  - one confirmed report in a story clears the label.
- Tests pass (72). Increment 4 was rerun with the fix.

### Revalidated findings (existing vs increment 4, both at generation cutoffs)

| Earlier finding | Status at production-equivalent cutoffs |
|---|---|
| 4 Dec benchmark: standing assessments lead ("In our reading" executive) | **Holds.** Present in both editions at both cutoffs. Comparative finding valid. The 07:05 existing edition's ASIC content was not available to the real edition. |
| 4 Dec regulator coverage | Professional section has identical source composition (FRL 5, APRA 1). No loss. |
| 5 Dec ASIC/APRA omission | **Revised.** No ASIC or APRA item was collected in the morning window. The 6 ASIC Enforcement items the existing edition shows were collected in the previous 24 h and published before the window opened, so increment 4 omits them under the accepted "new" rule. APRA (1 item, 2 mentions) is retained. The earlier "lost to UK items" reading was partly a cutoff artefact. The UK, arXiv and Record items still lead the significance section: that is a selection finding, not a loss of new regulator evidence. |
| 6 Dec reduction (existing 6 priority and 8 professional items; increment 4 shows 3) | Same mechanism: the ASIC items were published before the window. Not new intelligence; whether the previous evening edition covered them is unconfirmed. |
| 3 Dec | With the fix, regulator coverage matches existing (ASIC 6, APRA 4 mentions), and the dated-not-timed items are labelled. |
| Reported gains: cross-domain significance section and forward horizons on every day | **Hold** at both cutoffs (13–16 horizon bullets per morning). These are structural gains in presentation. Their intelligence value is not yet assessed: no reasoning has run. |

- **Comparative findings:** valid within the disclosed limitations, because both editions use identical evidence.
- **Claims about what real editions held:** only those at generation cutoffs stand. The 07:05 runs are superseded for that purpose.

## Reconstruction accepted (Captain, 8 Dec): record and readiness

### Superseded finding, kept for the record
- **Original (increment 4 review, 07:05 replays):** on 5 Dec, increment 4 lost 4 ASIC/APRA regulator items to unassessed UK items carrying keyword consequence.
- **Revision (generation-start cutoffs):**
  - No ASIC or APRA item was collected in that morning's window.
  - The ASIC items in the existing edition were collected in the previous 24 hours and published before the window opened.
  - The 07:05 cutoff admitted later collection that the real edition never had.
- **Status:** superseded. What remains valid is the selection finding: UK and research items still lead the 5 Dec significance list by keyword and criteria count. That does not justify reducing international or intellectual coverage.

### What the replays are
- Generation-time replays are reconstructions from historically available evidence, represented with current field values.
- They are **not the delivered editions** and not exact historical reconstructions.
- **7 Dec is unassessable** through the current evidence interface (the metadata views hold no text). No other access mechanism will be introduced.

### Publication status, one rule in every domain
- Stated as published before the window: not listed as a development; counted.
- Time or date not stated: listed, labelled "newly collected, not confirmed as newly published".
  - This now applies to the significance breadth view (all domains) as well as regulator items.
  - The label never changes the ranking (tested).
  - The previous breadth behaviour (uncertain items counted and not listed) is removed.
- Publication status is an editorial label, not a significance proxy.
- Previously published material that adds new evidence or context is a matter for reasoning, not for a date rule.

### Release-gate alignment for the reasoning window
- Prod Ops' per-payload gate sends a payload only if every publisher has full use under live restrictions: 16 sources under allowlist v3.
- The harness takes `--sendable` (list in `/root/work/transform-out/SENDABLE`) and leaves out any candidate with another source, so no call is withheld. This only tightens selection.
- Dry run at the real reasoning cutoffs (generation start minus 5 minutes): 8 candidates sampled on each of 2–6 Dec. 2 candidates on each of 2 and 3 Dec fall outside the 16.

### Five-minute offset
- Reasoning sees evidence up to generation start minus 5 minutes; the edition sees evidence up to generation start.
- Items collected in those 5 minutes can appear in the edition without reasoning.
- The assessment will report, per day, how many edition items were collected in that interval. Differences they cause will not be attributed to reasoning.

## Development freeze (Captain, 8 Dec, at bfea8bf7f)
- **Frozen.** No further development, selection, ranking or architecture changes before the reasoning evaluation.
- **Mutable event fields (Prod Ops, 20261208T103358):**
  - Fields that may have changed after collection: `raw_summary`, `published_at` and its provenance, `geography`, `rank_score`, `suppressed`, `signal_status` and `disposition`. `brief_id` is re-pointed on every run.
  - There is no `updated_at`, audit or as-of view. Earlier values exist only in backups, and restoring one is not authorised.
  - The reconstructions use current values. `rank_score` and `suppressed` are the most likely to differ from the historical values.
- **Content gate.** The window's release gate also refuses any payload containing a wire or syndication marker. The planned samples for 2–6 Dec (8 candidates and 8 evidence records each) contain 0 such markers (count only).
- **Eligibility boundary.**
  - The 16-source list is an upper boundary only.
  - Item-level eligibility (`judgements.public_source`: public url, personal-health content) and provenance checks still apply to every item.
  - The router guard and the release gate apply their own checks on top.
- **Reporting categories for the evaluation:**
  - capability demonstrated;
  - capability not demonstrated;
  - capability not assessable (restricted evidence, such as the Gulf tanker case, or missing evidence, such as 7 Dec).

  Results over the permitted subset will not be presented as comprehensive effectiveness.

## Active transformation slice (Captain, 8 Dec: resume, simplification)
Three changes on this branch. Each sits behind a flag that is off by default. None is deployed, none touches the judgement-window path, and none adds a model call, service or store.

### 1. Indicator ledger (`14e673ec3`, flag `BRIEF_INDICATOR_LEDGER_V1`)
- **What it is.** A deterministic ledger derived from the existing `register.jsonl`. The only new thing is an append-only record type, `indicator_outcome`. `Register.state()` ignores that type, so judgements, evidence, uncertainty and revisions are unchanged (tested).
- **Accountability.** Indicators are collected from every judgement version, so a later revision that drops an indicator does not remove it from the record. Entries are open, due (3-day grace), overdue or resolved; an unreadable date is treated as overdue.
- **Outcomes.** Outcomes are recorded through the CLI (`tools/intelligence/indicator_ledger.py record`) and need an actor and a note; "occurred" also needs a reference.
- **Reader output.** Edition section "Indicators": due or overdue, falling due within 7 days, recent outcomes, and a forecast record. It covers reviewed-pass judgements only.
- **Doctrine.** It supports cumulative judgement and calibration (the "what would change our view" standard): what earlier judgements said to watch is now carried forward and scored, rather than lost at the next edition.

### 2. Omission assurance (`0f4840c90`), replacing the AI-13 model second opinion
- **What it is.** Deterministic. It lists suppressed items that would still qualify on the edition's own tests: breadth criteria (`BREADTH_MIN_CRITERIA`), a strong PIR match, or operational relevance where that column exists. Its output is event IDs, source names and counts only.
- **Not a new pathway.** It creates no publication or inference pathway. `challenge_refs()` returns IDs for a future T2 challenge pack.
- **Reference windows** (24 h before each recorded generation time; local snapshot; counts only):

| Day | Suppressed | Qualifying | Source |
|---|---|---|---|
| 1 Dec | 222 | 0 | — |
| 2 Dec | 187 | 2 | NVD |
| 3 Dec | 198 | 0 | — |
| 4 Dec | 100 | 0 | — |
| 5 Dec | 986 | 1 | BIS Central Bank Speeches |
| 6 Dec | 601 | 4 | NVD |

  Over 2,294 suppressed items, 7 qualify, all from two sources. That is small enough to review each one, and it shows where the suppression rule meets the significance criteria.
- **Limitations.** The relevance basis is not assessable from the snapshot (the columns are absent), and this is reported as "not assessed", not as zero. PIRs were not loaded in this run.

### 3. Deterministic ORI brief (`4d98dab9c`, flag `BRIEF_ORI_DETERMINISTIC_V1`)
- **Calls removed.** Up to four model calls per morning: so-what, narrative, quality check and risk check. The so-whats use the existing `_infer_so_what` template.
- **No meaningful consumer:**
  - The PDB morning path states "No model narrative is included".
  - XO `/brief` and `operating_picture` read the narrative fields as optional.
  - The LCARS readers are retired.
  - Every scheduler direct call has timed out since 1 Dec, so the published brief already carries no model output.
- **Quality preserved.** `test_same_brief_as_production_today`: the flag off with a failing provider (≥2 attempted calls) and the flag on (0 calls) produce equal output for risk, event IDs and so-whats, narrative fields, and availability. The edition the Principal receives is unchanged, and the run no longer waits on calls that time out.

### Tests
- 21 new tests (13 for the ledger, 5 for omission, 3 for ORI).
- Regression: 352 passed across the brief, judgement, significance and new suites. Ruff is clean.

### Not done / blockers
- **Reasoning runs.** Still blocked on provider authority (Prod Ops). The judgement window is closed, and the sequence is ready unchanged.
- **Ledger content.** Its value depends on reviewed judgements; the register holds none from a released window yet.
- **Activation.** Each flag needs approval to activate. Nothing is pushed or deployed.

## Integrated reader product: assessment and handover (8 Dec, evening)
### What is in the package
Every item below sits behind its own flag, default off. None is deployed, and none adds a model call or a store.

| Flag | Commits | Purpose |
|---|---|---|
| `BRIEF_ORI_DETERMINISTIC_V1` | 4d98dab9c | Removes the ORI brief's model calls, which no reader uses |
| `BRIEF_INDICATOR_LEDGER_V1` | 14e673ec3 | Indicator ledger |
| omission assurance (library) | 0f4840c90 | Replaces the AI-13 model second opinion |
| `BRIEF_RELATED_HISTORY_V1` | d9cf58bc5 | Related history from delivered editions |
| `BRIEF_EVENING_REVISIT_V1` | b25b59d8d | Evening revisit across all domains |
| `BRIEF_READER_EDITORIAL_V1` | 3b44685f7, 043fa968e | Reader editorial pass |

Related history reads only `captains_daily_briefs` text the Principal has already received: one bounded read (14 days, at most 40 rows), and only when its flag is on.

### Measurement: 2–6 Dec at recorded cutoffs
- **Comparison.** Increment-4 profile, against the same profile plus the four reader flags.
- **Tool.** `tools/intelligence/replay_briefs.py --flag`. Outputs are local only.
- **What is counted.**
  - **Process share:** the share of reader words on lines carrying methodology, selection or limitation wording.
  - **Repeated:** reader sentences identical to the previous edition's.

| | Baseline | Integrated |
|---|---|---|
| Evening process share | 44–72% | 19–26% |
| Morning process share | 16–33% | 6–18% |
| Evening repeated sentences (5 days) | 22 | 13 |
| Morning repeated sentences (5 days) | 30 | 20 |
| Evening world/strategic/intellectual domains | 0 every day | 1, 0, 5, 0, 1 |
| History lines | — | 2, all citing earlier references (4 Dec morning) |
| Forecast record in full text | — | every edition |

### Regression case: delivered 8 Dec editions
- **Source.** Supplied by Prod Ops on request; held local.
- **Results.**
  - **Evening:** process share 59% → 30%. The limitations paragraph went from 78 to 40 words.
  - **Morning:** process share 65% → 45%. Recomposing it from the stored full text with the package gives 14%.
  - **Substantive lines lost:** none. The one line removed from each edition was itself process wording.
- **What remains.** Official-warning status wording ("not an all-clear" beside warning coverage). It is kept on purpose: a warning-coverage gap stays visible to the reader.
- **Limitation.** The evening revisit cannot be replayed for 8 Dec, because the local snapshot ends on 6 Dec.

### Against the acceptance framework (Captain owns the scores)
| Dimension | Evidence from this package | Change |
|---|---|---|
| Significance | Process wording no longer competes with findings; developments of earlier items gain a stated criterion | Improved; criteria remain rule-based |
| Continuity | Related history; evening revisits the morning; indicator ledger; unchanged assessments named once | Improved; history fired on 1 of 10 replayed editions (thin snapshot) |
| Breadth | The evening carries world, strategic and intellectual developments on 3 of 5 days, against 0 | Improved |
| Repetition | Repeated sentences down by a third | Improved; not eliminated |
| Integrity | Full text below the marker is unchanged; history lines cite references; no hosted processing; gaps kept where relied on | Preserved |
| Inference | ORI calls removed (no consumer); AI-13 replaced deterministically | Reduced |
| Depth, intellectual value, analytical independence | Unchanged: no reasoning runs | Not demonstrated; awaits the judgement window and the AI uplift (MORNING-AI-UPLIFT.md) |

### Not done
- No live observation.
- Codex assurance is pending.
- Activation needs Captain approval and Prod Ops deployment.
