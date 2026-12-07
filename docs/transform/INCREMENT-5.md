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
