# Emergency Alerts: from per-alert email to incidents and situation reports

Status: design and offline replay only (Transform, 9 Dec 2026). Nothing is wired into the live path. Production changes go through Prod Ops, one at a time, after Codex review.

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
2. **Situation.** Incidents in the same jurisdiction and hazard family, joined by single-linkage within 40 km.
   - BoM warnings carry no point, so a jurisdiction's BoM warnings of one family form one weather situation (for example, "NSW storms").
   - Hazard families: fire, flood, storm, cyclone, heat, tsunami, fire weather, wind, coastal, other weather.
3. **Separate axes.** These are never blended into one score:
   - **Warning level**: the agency tier as issued, or BoM attention. A situation is *critical* (any Emergency Warning, or BoM tropical cyclone warning, tsunami threat or major flood), *serious* (Watch and Act, or BoM high) or *monitor*.
   - **Geographic extent**: jurisdictions, number of incidents, distinct named places, spatial span in km.
   - **Population exposure**: *potential* only. There is no population dataset in the platform today, so it is shown as "not assessed" rather than guessed (proposal 8b).
   - **Infrastructure exposure**: *potential* only. Registered sites inside the tier radius come from `site_matching` / `bom_areas`, which already exist and are pure functions.
   - **Confirmed operational impact**: only when an operator or agency reports it (for example, outage or transport items already collected as `intelligence_events`). Otherwise it says "none reported". Potential exposure is never worded as disruption.
4. **Progression.** Each report states what is new, escalated, eased and ended since the previous report, per situation. This reuses the digest's snapshot pattern.

## 4. Delivery policy

**Immediate.** Deterministic, on the existing 15-minute loop, with no AI.

| Rule | Trigger | Notes |
|---|---|---|
| I1 | An incident is new at Emergency Warning, or escalates to Emergency Warning | Unchanged from today; cannot be silenced |
| I2 | A BoM critical product is newly listed: tropical cyclone warning, tsunami threat, major flood warning | Replaces every BOM-HIGH email |
| I3 | A situation escalates materially: it becomes critical, or newly holds 3 or more concurrent Watch and Act incidents | At most once per situation per 3 h |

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

**Machine feed for Cowork.** Cowork reads per-alert header blocks today. The proposal keeps a per-alert record stream, but in a non-notifying form: either an attachment or JSON block in each report, or a separate mailbox that is not the Principal's inbox. This needs a decision (section 8).

## 5. Comparison on actual alerts (replay)

`tools/emergency_alerts/situation_replay.py` replays a local export of `alerts` (1–8 Dec) through the policy. It prints counts only. The rendered immediate messages and reports stay in a local mode-700 directory.

*Results are pending the Prod Ops export (request 20261209T072031-pdb-2ecb2f).*

Reconstruction limit: `alerts` keeps one row per event and overwrites it. An alert is active from first to last sight with its final tier. Escalation inside a row is seen only through the `emergency_email_*` columns.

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
2. The Watch and Act policy: consolidate a single Watch and Act (proposed), with immediate delivery only on the situation-growth rule I3.
3. Whether LIFTED for an Emergency Warning stays immediate. Proposed: it goes in the next report, because de-escalation is not time-critical.
4. The Cowork machine feed: attachment or separate mailbox.
5. Population exposure: adopt an ABS locality population table (deterministic lookup), or leave it "not assessed".
6. Rollout: shadow mode first. Compute the deliveries alongside today's emails for a week, send nothing new, and compare. Then switch per tag. All of this through Prod Ops.
