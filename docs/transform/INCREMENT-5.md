# Increment 5: intelligence reasoning (working record, 8 Dec 2026)

Status: development only. Production flags stay off. Nothing here is activated.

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

### Reference case: Transnet (independent discovery check)
- Local replay evidence for 30 Nov–6 Dec holds 4,677 events. Results:
  - 0 mention Transnet;
  - 0 are tagged to Africa (geography is GLOBAL, AU or APAC only);
  - no collected source covers South African freight, ports or rail.
- Finding: the platform did not independently discover this development. This is a coverage gap, not a reasoning gap.
- The snapshot ends 6 Dec, so 7 Dec needs the assurance read path, which has been requested.
- Closing the gap needs an individually assessed official source (for example the operator's or the regulator's own notices) under decision 2. No source has been added.
