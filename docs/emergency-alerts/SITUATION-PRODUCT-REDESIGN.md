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

**Correctness rules (Prod Ops alternative-assurance HOLD, 9 Dec; corrected):**
- **Re-issued warnings alert again.** When an incident ends, its state is forgotten. A re-issued Emergency Warning on the same key sends I1, and a reused BoM product ID (a new cyclone, a second major flood) sends I2. A BoM product that drops below its critical threshold or is cancelled starts a new episode on its next critical issue.
- **Collection gaps never lift.** A warning ends only after it is missing from 2 consecutive cycles in which its source was collected successfully. A failed or partial collection holds the state: no false "lifted" message, and no repeat alert when the feed returns.
- **Cancellation and easing notices are never critical.** Cancellation, final and no-threat notices end the critical episode. Easing or falling wording neither alerts nor reopens it, so a major flood that eases and re-peaks does not alert twice.
- **Missing location is never a spread.** I3 "spread" counts only jurisdictions the alerts state, before and after.
- **Critical items are never held for bundling.** Each I1 and I2 is its own email, sent in the cycle it is detected. Only non-critical immediates (I4 lifts, I3 escalations) from the same cycle share one email. Nothing waits for other items.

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

## 5. Replay on actual alerts, 1–8 Dec (run 9 Dec)

**Input:**
- The Prod Ops export: 1,484 `alerts` rows from all 14 sources, giving 1,374 incidents.
- 15-minute steps, with a 12-hour warm-up.
- Exposure reference data from section 6a.
- Counts are in `replay-20261209/metrics.json`.
- The rendered emails stay local, in mode 700 at `/root/work/transform-out/ea-20261209/replay-5/emails/` (final engine), because they contain alert text.

**Baseline.** The baseline is the existing emergency-alert emails as the scheduler actually logged them (`replay-20261209/logged_sends.json`):
- first-alert emails per source (`emails_sent`);
- follow-up UPDATEs and LIFTEDs;
- DIGEST;
- FEED (none in the window).

The reconstruction from the `emergency_email_*` columns agrees: 117 against 115.

**Reconciled with delivery.** Prod Ops' Resend counts (read-only, counts only) show the same hub alert emails actually delivered: 8, 26, 10, 14, 17, 9, 20 and 11 a day, 115 in total, matching the logged figure on every day. The same account also delivered one Morning Brief a day and 15 dispatcher "INTERRUPT NOW" emails (14 on 5 Dec). So the account's total is 9–32 a day, and the Principal's 40–60 must include senders outside this account; only the Principal's mailbox can show that.

Replay 5, on the final engine 3e27d1f9d (Prod Ops' fix-forward classification and feed-health corrections, validated by Transform), with delivered counts and feed state. Same figures as replay 4. Shadow checks: Emergency Warning emails 4/4 matched by an immediate alert (at most 10 minutes later), lifts 5/5, warnings held for unconfirmed collection 0, Cowork blocks missing fields 0:

| Day | Existing (delivered = logged) | Proposed | Proposed mix |
|---|---|---|---|
| 1 Dec | 8 | 3 | 3 reports |
| **2 Dec (busiest)** | **26** | **9** | 2 reports + 7 immediate |
| 3 Dec | 10 | 3 | 3 reports |
| 4 Dec | 14 | 3 | 2 reports + 1 immediate |
| 5 Dec | 17 | 4 | 3 reports + 1 immediate |
| 6 Dec | 9 | 3 | 3 reports |
| 7 Dec | 20 | 3 | 3 reports |
| 8 Dec | 11 | 3 | 3 reports |
| **Total** | **115** | **31 (−73%)** | 22 reports, 9 immediate emails |

The corrections change no item in this week's data: none of the five defects occurred in it. Two more emails than replay 3 come from sending each new Emergency Warning separately rather than bundled.

**Immediate items.** The 9 immediate emails carry 10 items:
- 4 new Emergency Warnings (I1);
- 5 Emergency Warnings lifted (I4);
- 1 material escalation (I3).

Each new Emergency Warning is its own email at detection: on 2 Dec at 16:30 three new Emergency Warnings across two situations now go as three emails in that cycle.

Every Emergency Warning in the window is still delivered immediately, as is its lifting.

**Watch and Act and BoM warnings.** These are consolidated:
- 2 Dec: 12 WA emails and 3 BOM-HIGH emails;
- 7 Dec: 17 BOM-HIGH emails.

They now appear as situations in the next report.

**Cowork.**
- 2,375 header blocks were rendered, and none lacks a required field.
- All 2,366 attachment records also appear inline.
- Live mailbox reading of attachments is not yet verified: it needs one test email by Prod Ops, confirmed by the Captain. The inline blocks make Cowork independent of attachments.

**Understanding (report content).**
- Each report ranks critical and then serious situations. The busiest report covered 1 critical, 4 serious and about 80 monitoring situations (119 incidents).
- Each situation gives:
  - warning levels;
  - extent;
  - **potential** exposure, with population and the largest localities within reach and any critical assets;
  - confirmed impact ("none reported" unless an operator or agency states it);
  - progression since the last report.
- Monitoring situations take one line per jurisdiction and hazard.

Of the 120 critical or serious situation blocks across the reports:
- 60 have assessed exposure (2 high, 14 moderate, 42 low, 2 none);
- 60 are "not assessed". These are mostly BoM area warnings, which have no point. BoM warning polygons await a licence decision.

**Known limits:**
- The export keeps one row per event, so escalation inside a row is visible only through the email columns.
- The busiest reports are long (up to about 150 KB) because of the inline machine records. These sit at the end, after the human sections.
- The emails received at the inbox were not counted (see section 7a).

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

## 7a. The wider notification estate (Captain: one coordinated product)

Measured from service logs, 1–8 Dec. These are counts only, and delivery status is as logged.

| Service | Channel | Volume | Delivered? | Note |
|---|---|---|---|---|
| Emergency alert hub (this redesign) | Email (To: team mailbox, Cc: Captain) | 8–26 a day, 115 in total (logged = delivered) | Yes | 31 under the proposal |
| systemd failure alerts (`alert-on-failure@`, `tools/alert_on_systemd_failure.py` → `notification_service.notify`) | Telegram (XO bot) | 41 activations: 25 on 5 Dec; mostly auto-deploy (≈16) and local REST/PostgREST (≈9) | Telegram via XO | Operational noise from repeated failures of the same units; Prod Ops' domain |
| Command Centre notification engine (`core/command-centre/backend/services/notification-engine.js`) | In-app; Telegram for High/Critical | 20–200 generated a day (490 sends over the window) | **Telegram fails** ("bot token not configured"); in-app only | Its 24 h dedup is in memory and resets on restart (49 restarts) |
| Attention Engine interrupts (`interrupt_dispatcher`) | Email + Telegram | 14 `interrupt_now` evaluations, all on 5 Dec | Dispatch is manual-only (`/brief`); none observed sent | — |
| Incident alerts (`alert_runner`, `intelligence_events`) | Telegram | 0 sent | — | Spends its time budget on clustering |

**Reconciliation with the reported 40–60 a day.** The logged email volume from the alert hub is 8–26 a day. The other services deliver to Telegram or in-app, not email.
- The 40–60 cannot be attributed to the system's emails on this evidence.
- It is likely to include the Telegram and in-app streams, agency subscriptions, or mailbox rules.
- Prod Ops' count of delivered mail (Resend), requested twice, is still outstanding.
- **The 75% reduction is claimed only against the logged emergency-alert emails.**

**Coordination proposal (no new build).** All services follow one rule:
1. **Immediate** only for:
   - critical public-safety changes (I1–I4);
   - a critical platform failure that needs the Principal's action.
2. **Everything else** goes into the scheduled reports: 07:30, 12:30 and 18:30 for emergencies, plus one platform-health line in each report.

Applied to the other services:
- **systemd failure alerts:** collapse repeats of the same unit into one alert per unit per incident (state already exists in the script's lock file). Fixing the failing auto-deploy and PostgREST units removes most of the volume. This is for Prod Ops.
- **Command Centre engine:** persist the dedup so a restart does not re-notify. Route High to the in-app list only, and keep Critical for push. Its Telegram path is not working today; restore it only under this rule.
- **Attention interrupts and incident alerts:** keep them dormant until they follow the same immediate test.

## 8. Decisions needed

1. Report times (07:30, 12:30, 18:30) and the quiet-report rule.
2. ~~Watch and Act~~: decided 9 Dec. It is consolidated, and is immediate only on material escalation (I3).
3. ~~Lifted Emergency Warning~~: decided 9 Dec. It is immediate (I4).
4. The Cowork feed: report attachment plus the fixed header block (proposed), or a database view.
5. ~~Reference data~~: built 9 Dec (section 6a). Still open: whether to accept the emergency-facilities dataset, which carries the G-NAF EULA as well as CC BY.
6. Rollout: shadow mode first. Compute the deliveries alongside today's emails for a week, send nothing new, and compare. Then switch per tag. All of this through Prod Ops.

## 9. Seven-day shadow and Cowork compatibility test (final plan for approval)

**Engine:** the commit that passes Transform's independent validation of Prod Ops' fix-forward correction (Captain, 9 Dec). Its 40-character id goes in the approval; the runner refuses any other.

**Shadow, 7 days: offline daily replay, run by Prod Ops.** Runner: `/root/work/p3/ops/ea-shadow-20261209/shadow-day.sh` (inert until an `APPROVED` file names the engine commit).
- After 07:30 each day, a read-only export of the previous Melbourne day's `alerts` rows, then `tools/emergency_alerts/situation_replay.py` from a read-only `git archive` of the engine commit.
- No scheduler, config or service change. No new email. Outputs stay local (mode 700) in `/root/work/transform-out/ea-shadow/<day>/`. Existing emails continue unchanged.
- Collection gaps cannot create false lifts here: the export has one row per event with a continuous first-seen to last-seen window. `emergency_alert_feed_state` keeps no history, so it cannot supply per-cycle source health. Any later **live** integration must pass the sources collected successfully each cycle (`ImmediatePolicy.step(..., sources_ok)`).

**Daily pass criteria (the replay's `metrics.json` → `shadow_checks`, counts and ids only):**
1. `ew_with_i1 == ew_emails_sent`: every Emergency Warning email actually sent has an I1 for the same incident no later than one cycle after it. Max delay reported (`i1_minus_sent_minutes_max`). On the 2 Dec check: 3/3, at most 1 minute.
2. `lifted_with_i4 == lifted_emails_sent`: every LIFTED email has an I4 within an hour. On 2 Dec: 4/4.
3. Each I2 (`i2_incidents_for_manual_check`) is read by Prod Ops against the BoM product: one per episode; none from cancellation, duplicate or extension notices.
4. No I3 spread from a missing jurisdiction (manual check of each I3).
5. Cowork: `blocks_missing_required_fields == 0`; every attachment record also inline.
6. Volume: proposed against delivered per day, reported; no target imposed.
A miss on 1–4 stops the shadow; the owner of the defective part fixes it forward (Captain, 9 Dec).

**Known limit.** Major flood, tropical cyclone and tsunami behaviour has been shown only with synthetic tests: the 1–8 Dec export contains none. A real occurrence during the shadow is checked by hand under criterion 3. If none occurs, that limit carries into the cutover decision.

**Cowork compatibility test: one email.** Prod Ops sends it; the Captain confirms the result.
- Recipient: the current emergency-alert To/Cc, because that is the mailbox Cowork reads. Prod Ops puts the exact address in the approval.
- Content: synthetic rows only, no real alert. Subject prefixed `[TEST – not a real alert]`. Every header block carries `Notice: TEST`. A `records.jsonl` attachment is included.
- The Captain confirms that Cowork read every block and the attachment, and took no action on it.

**Approvals needed (Principal):**
- (a) the shadow, with the engine commit;
- (b) the single test email and its recipient.

Production cutover is a separate later decision, after the shadow and with independent assurance.

**Mandatory before live cutover (Captain, 9 Dec):** collection-health awareness. The live loop must pass the sources collected successfully in each cycle to `ImmediatePolicy.step(..., sources_ok)`. A test must show that a failed or partial collection neither lifts nor re-alerts a warning.
