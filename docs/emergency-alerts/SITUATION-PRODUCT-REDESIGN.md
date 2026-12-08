# Emergency Alerts: from per-alert email to incidents and situation reports

Status: design and offline replay only (Transform, 9 Dec 2026; revised after the Captain's second direction the same day). Nothing is wired into the live path. Production changes go through Prod Ops, one at a time, after Codex review.

Captain direction (9 Dec) asks for three things:
- reduce notification volume by consolidating;
- group warnings into incidents and regional situations;
- improve understanding of scale, severity, progression and potential consequence.

Immediate delivery stays for critical warnings and material escalations. Everything else goes into periodic situation reports. Processing is deterministic first. AI is never on the critical delivery path.

## 1. What exists today (reviewed before designing)

| Stage | Today | Reused as |
|---|---|---|
| Collection | 15 sources (7 agency feeds plus BoM FTP CAP for 8 jurisdictions; NT is not collected). Adapters normalise to `CanonicalAlert` (`emergency_alert_adapters/base.py`). Runs every 15 min from `intelligence/scheduler.py`. | Unchanged. |
| Identity of one event | `source_key + event_key` is stable across refetches. SA strips the CAP revision. BoM uses the series and `chain_start`, and `bom_product_id` dedupes products repeated across state feeds. | The **incident** key. |
| Classification | The agency tier (Emergency Warning / Watch and Act / Advice). BoM has no tier: the platform's `bom_attention` high/standard rules apply. `alert_type` has 11 values. | The warning-level axis, plus a hazard family. |
| Grouping | None. One email per `alerts` row. The incident model in `alert_runner` / `incident_clustering` is keyed to `intelligence_events` (outage text) and is not used here. | New: situation grouping (section 3). |
| Notification | `run_source` → `_send_*_emails` → `_deliver` → Resend. Tags: EW, WA, BOM-HIGH, ADVICE, UPDATE (escalation only), LIFTED (EW only), FEED (every 12 h while down), DIGEST (daily). Every email carries a fixed `Key: value` header block **because Cowork reads the mailbox**. | `_deliver` is the single interception point. The header block format is kept. |
| Digest | `emergency_alert_summary.run`, one a day. It has a changes section (snapshot file), counts, a BoM section and feed health. The AI overview is off (`EMERGENCY_DIGEST_AI_OVERVIEW`). | Becomes the morning situation report. |
| AI | None on the per-alert path. The optional Gemini overview in the digest goes through `public_digest_route` with `emergency_overview_check`. BoM is never sent to hosted AI. | Optional enrichment of reports only (section 6). |

## 2. Measured volume (existing product)

Scheduler logs, hub `emails_sent` by Melbourne day:

| Day | Dec 1 | Dec 2 | Dec 3 | Dec 4 | Dec 5 | Dec 6 | Dec 7 | Dec 8 |
|---|---|---|---|---|---|---|---|---|
| Initial alert emails | 7 | 20 | 9 | 13 | 14 | 8 | 19 | 10 |

Each day also has one DIGEST, plus UPDATE, LIFTED and FEED emails, which are not logged with counts.

Most of the volume is BoM (bom_qld, bom_nsw and bom_wa lead). Next come VIC, SA, WA and TAS fire.

The Principal reports 40–60 a day. The difference has been asked of Prod Ops: delivered counts by tag, CC fan-out, and other alert senders or agency subscriptions. Section 7 will reconcile it.

## 3. The redesigned model

The code is `intelligence/emergency_situations.py`. It is pure and deterministic, and is tested by `tests/test_emergency_situations.py`.

1. **Incident.** One real-world event: `source_key + event_key`. A BoM product listed by several state feeds is merged on its product id.
2. **Situation.** Grouping follows each hazard's own geography (`HAZARD_PROFILES`), not one fixed radius:

   | Hazard | Groups by | Crosses borders |
   |---|---|---|
   | Fire | Incident points linked within 25 km (fire fronts and spotting) | Yes |
   | Flood | Named catchment: BoM flood-catchment names from the reused `bom_areas.parse_areas`, or the river named in an agency warning. Otherwise points within 60 km | Yes |
   | Storm | Points within 80 km (storm-cell scale) | Yes |
   | Tropical cyclone | The named system: one situation wherever it goes | Yes |
   | Tsunami | National | Yes |
   | Heat, fire weather, wind, coastal and other BoM area warnings | Jurisdiction (area warnings carry no point) | No |

3. **Separate axes.** These are never blended into one score:
   - **Warning level**: the agency tier as issued, or BoM attention. A situation is *critical* (any Emergency Warning, or BoM tropical cyclone warning, tsunami threat or major flood), *serious* (Watch and Act, or BoM high) or *monitor*.
   - **Geographic extent**: jurisdictions, number of incidents, distinct named places, spatial span in km.
   - **Population exposure**: *potential* only. This is the population within the hazard's reach of the incident points, from public reference data (section 6a). Until that data is adopted it shows "not assessed" rather than a guess.
   - **Infrastructure exposure**: *potential* only. This covers public critical-infrastructure points within reach (section 6a), plus the organisation's 494 registered sites through the existing `site_matching` / `bom_areas`.
   - **Confirmed operational impact**: only when an operator or agency reports it (for example, outage or transport items already collected as `intelligence_events`). Otherwise it says "none reported". Potential exposure is never worded as disruption.
4. **Significance** orders situations by warning level, then potential exposure band, then trend (escalating, steady or easing), then extent (jurisdictions, then span). Warning counts never decide significance and never trigger a message.
5. **Progression.** Each report states what is new, escalated, eased and ended since the previous report, per situation. This reuses the digest's snapshot pattern.

## 4. Delivery policy

**Immediate.** Deterministic, on the existing 15-minute loop, with no AI.

| Rule | Trigger | Notes |
|---|---|---|
| I1 | An incident is new at Emergency Warning, or escalates to Emergency Warning | Unchanged from today; cannot be silenced |
| I2 | A BoM critical product is newly listed: tropical cyclone warning, tsunami threat, major flood warning | Replaces every BOM-HIGH email |
| I3 | Material escalation of a serious or critical situation: its potential exposure band rises to high (10,000+ people or listed critical infrastructure within reach), or it spreads into another jurisdiction | At most once per situation per 3 h; warning counts alone never trigger it |
| I4 | An Emergency Warning is lifted, or downgraded below Emergency Warning | Captain, 9 Dec: lifted Emergency Warnings are immediate |

An immediate message names its situation and shows that situation's current picture, not just the one alert.

**Consolidated into situation reports:**
- new Watch and Act, Advice, BoM high and standard warnings;
- updates, downgrades and lifts;
- feed health.

Reports go at **07:30, 12:30 and 18:30** Melbourne time. They sit outside the brief publication windows.

The morning report always goes; it replaces DIGEST. The midday and evening reports go only if something changed.

Each report contains, in this order:
- one summary line (counts by level and what changed);
- critical, then serious, situations, each with warning levels, extent, potential exposure and confirmed impact;
- monitoring situations as a single line;
- feed health.

**Machine feed for Cowork (no added notifications).**
- `cowork_record()` gives one JSON line per incident change (new, escalated, downgraded, ended). It keeps today's header-block field names and adds `incident`, `situation` and `level`.
- Proposed transport, which reuses what exists and sends no extra email:
  1. Every report and immediate message keeps the fixed `Key: value` block.
  2. The records since the last report go with each report as a `records.jsonl` attachment.
- If Cowork needs fresher than three times a day, the same lines can be written to the existing `alerts` table as a view (`emergency_alert_changes`) for Cowork to read. This needs no mailbox.

## 5. Comparison on actual alerts (replay)

`tools/emergency_alerts/situation_replay.py` replays a local export of `alerts` (1–8 Dec) through the policy. It prints counts only. The rendered immediate messages and reports stay in a local mode-700 directory.

*Results are pending the Prod Ops export (request 20261209T072031-pdb-2ecb2f).*

Reconstruction limit: `alerts` keeps one row per event and overwrites it. An alert is active from first to last sight with its final tier. Escalation inside a row is seen only through the `emergency_email_*` columns.

## 6a. Reference data for potential exposure (built 9 Dec)

Built by `tools/emergency_alerts/build_exposure_ref.py` (standard library only; re-runnable; `--offline` rebuilds from the cache). Output:
- `data/reference/exposure_ref.csv`: 14,778 points, 777 KB;
- `exposure_ref.manifest.json`: licence as read, sha256, currency and transformations for each source;
- `ATTRIBUTION.md`.

| Points | Source | Licence (where read) | Currency |
|---|---|---|---|
| 14,648 population (25.37M persons) | ABS Census 2021 G01 by Suburb/Locality, joined to ASGS Ed. 3 SAL locations | CC BY 4.0 (ABS copyright page; data.gov.au) | Census 10 Aug 2021 |
| 14 airports, 47 seaports (critical) | Dept of Infrastructure Key Freight Routes | CC BY 4.0 (data.gov.au) | per manifest |
| 69 fuel terminals (critical) | GA Liquid Fuel Terminals | CC BY 4.0 (GA's own catalogue; data.gov.au harvest reads "notspecified") | per manifest |

**Excluded.** These need a licence decision:
- GA Emergency Management Facilities: CC BY 4.0 **plus** the Open G-NAF EULA;
- GA Electricity Infrastructure and Foundation Facilities (hospitals): licence unconfirmed;
- BoM warning polygons: secondary distribution needs permission;
- Composite Gazetteer: licence unconfirmed.

**Approximations, recorded in the manifest:**
- each locality is one point, at its bounding-box centre;
- Census counts are ABS-perturbed;
- 52,920 persons in 15 localities with no boundary (offshore, migratory, no usual address) are not placed.

**How it is used.** `ExposureIndex` sums the population and counts the infrastructure within the hazard's reach of each incident point. The result is shown as **potential** exposure, with the largest localities named.

**Banding:**
- **high**: 10,000+ people, or any critical asset, within reach;
- **moderate**: 1,000+ people, or any listed asset;
- **low**: otherwise.

Each report states that proximity is not disruption. Confirmed impact comes only from operator or agency reports.

**Spot checks:**

| Point | Reach | Result |
|---|---|---|
| Melbourne CBD | 15 km | about 1.7M people, 7 fuel terminals, 1 seaport → high |
| Rural Victoria | 8 km | 67 people → low |
| Port Hedland | 20 km | about 15k people, 2 fuel terminals, 1 seaport → high |

## 6. Where AI genuinely helps (small, optional, off the critical path)

Overnight evaluation showed that local models are slow (qwen3:8b takes about 15 min a call) and that small models are unreliable. So:

- **No AI in grouping, classification, triggers or immediate messages.**
- **AI-E1, situation summary (optional).** Two sentences per *critical or serious* situation, written from the structured facts in section 3 (counts, tiers, span, progression), never from alert prose alone.
  - It runs when a situation changes (continuous production), not at report time. A report never waits for it.
  - The existing `emergency_overview_check` / claim-gate checks it.
  - BoM content stays local.
  - If AI-E1 is missing, the report is still complete.
- **AI-E2, potential consequence (later, gated).** For critical situations only: hazard + area + exposed site categories → *potential* consequences (transport, power, communications). It is labelled potential, must cite the facts it uses, and passes the same evaluation harness as Understand before any use.

## 7. Outcome (to be completed from the replay)

- Emails per day: existing vs proposed, by rule.
- Situations per day; the largest situation (its incident count).
- What the Principal would have received on the busiest day, as the local rendered set.

## 8. Decisions needed

1. Report times (07:30, 12:30, 18:30) and the quiet-report rule.
2. ~~Watch and Act~~: decided 9 Dec. It is consolidated, and is immediate only on material escalation (I3).
3. ~~Lifted Emergency Warning~~: decided 9 Dec. It is immediate (I4).
4. The Cowork feed: report attachment plus the fixed header block (proposed), or a database view.
5. ~~Reference data~~: built 9 Dec (section 6a). Still open: whether to accept the emergency-facilities dataset, which carries the G-NAF EULA as well as CC BY.
6. Rollout: shadow mode first. Compute the deliveries alongside today's emails for a week, send nothing new, and compare. Then switch per tag. All of this through Prod Ops.
