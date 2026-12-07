# Intelligence missed-incident log

One entry per incident the intelligence product should have surfaced and did not (or surfaced late, wrongly, or silently).
Add an entry the day a miss is found; update its **Correction** line when the fix lands. Keep it short. The weekly baseline
(`tools/intelligence/weekly_baseline.py`) lists misses against the reference set; this file records why and what changed.

Facts below were read from production `intelligence_events` and the source registry on 2026-11-24 (SELECT only) unless noted.
"Observed" means seen in those rows. "Cause (inferred)" means a reasoned explanation not yet confirmed by reading the code path.

From Priority 3, new misses are logged once, with `python -m intelligence.judgements miss` (judgements register on the host).
`python -m intelligence.p3_evaluation misses` gives the two seed entries of 4 Dec 2026. This file keeps the earlier entries.

    python -m intelligence.judgements miss "WHAT HAPPENED" --materiality LEVEL --consequence TEXT --cause TEXT

## Entry template

```
### LOG-NNN  <short name>  (found YYYY-MM-DD)
- What happened: <the real incident, one line, with the first public report time>
- How TJR handled it: <observed: collected? when? disposition? reached a brief?>
- Miss type: not collected | collected late | suppressed | detected but not briefed | wrong disposition | source silently empty
- Cause: <observed or inferred, say which>
- Correction made: <change, PR or commit, date; or "none yet">
- Correction needed: <what is still open, who decides>
- Reference set: <RS-id / C2-id, or "not yet in a set">
```

## Entries

### LOG-001  Victorian VCE exam-paper hack  (found 2026-11-24)
- What happened: the VCAA website was hacked during the VCE exam period; a hacker claimed to have sold exam papers to hundreds of students. First report TJR collected: ABC News, 2026-11-11T09:15Z.
- How TJR handled it: observed. ABC item collected 31 minutes after publication, disposition REFERENCE. Guardian Australia follow-up (2026-11-11T23:28Z) collected within 2 hours, disposition WATCH. Neither reached a brief.
- Miss type: detected but not briefed.
- Cause (inferred): the disposition step did not treat a state-government exam-integrity hack as brief-worthy; not yet traced to a specific rule.
- Correction made: none yet. Proposed as candidate C2-014 in `knowledge/intelligence-reference-set/reference_set_v2_candidates.json`.
- Correction needed: owner decides whether it is material (promote C2-014); trace why REFERENCE/WATCH was assigned and whether education or exam authorities need a relevance rule.
- Reference set: RS-062 (was candidate C2-014; confirmed_material in reference_set_v3.json, owner decision 2026-11-24).

### LOG-002  ABC staff devices wiped after cyber attack  (found 2026-11-24)
- What happened: ABC wiped staff devices after a sophisticated cyber attack. Reported 2026-10-22 (Google News copy of the ABC story) and 2026-10-23T01:41Z (ABC News).
- How TJR handled it: observed. The direct ABC item was collected 15 minutes after publication but dispositioned WATCH and never briefed. The only BRIEF-disposition copy was the Google News copy, collected 2026-11-04, 13 days after publication, and it also did not reach a brief.
- Miss type: detected but not briefed; aggregator copy collected late.
- Cause (inferred): WATCH assigned to the direct item; Google News feed lag of about two weeks for that item.
- Correction made: none yet for disposition. Original-publisher and original-date verification for Google News items is tracked as its own checklist capability.
- Correction needed: owner decides materiality (C2-011); check why a named-organisation cyber incident was WATCH.
- Reference set: RS-060 (was candidate C2-011; confirmed_material in v3).

### LOG-003  Citrix NetScaler critical alert never reached a brief  (found 2026-11-24)
- What happened: ASD/ACSC critical alert on Citrix NetScaler ADC/Gateway zero-days exploited including Australian organisations. First report TJR collected 2026-09-27T10:33Z (ACSC page says 28 Sep). An earlier ACSC Citrix critical alert was also collected on 2026-09-04.
- How TJR handled it: observed in the reference set (RS-031): first collected 2026-09-28T20:00Z, about 33 hours after the first report, from 5 non-aggregator publishers (9 events); the ACSC item was dispositioned ESCALATE; 3 of the 9 events were suppressed; 0 events reached a brief and 0 daily briefs mention it.
- Miss type: detected but not briefed (and part suppressed).
- Cause (inferred): ESCALATE did not translate into brief inclusion, and suppression was applied to related items. Consistent with the checklist note that the enhanced prioritisation tiers lose material detection; not traced for this incident.
- Correction made: none for this incident. The prioritisation correction and re-measurement are tracked under the checklist's conversion and prioritisation capability.
- Correction needed: re-run this incident through the corrected tiers when they are measured; confirm an ESCALATE primary-authority alert for Australian exposure always reaches the morning brief.
- Reference set: RS-031 (confirmed_material; category material_emerging_risk_or_warning in v3). Its v3 conversion measurement finds a daily-brief and an intelligence_briefs mention on 7-8 Oct (title-pattern match), so the v1 statement '0 daily briefs mention it' no longer holds under the v3 pattern; the original 0-brief_id observation stands.

### LOG-004  ASIC sources silently returned nothing  (found 2026-11)
- What happened: ASIC News Centre and ASIC Enforcement Activity returned "no items" on every check from early September while registered as active, so no ASIC release was collected. Last ASIC News Centre event in the table: 2026-09-07.
- How TJR handled it: observed. Source health looked "ok" with zero items; nothing alerted. The plain fetch held only navigation chrome (the newsroom is client-rendered) and the link extraction skipped every link.
- Miss type: source silently empty.
- Cause (observed in the repair commit): client-rendered page plus an extraction pattern that matched nothing, with no rule that flags an active source delivering nothing for weeks.
- Correction made: the ASIC newsroom is now read through Firecrawl with link extraction (in main via #717), and source effectiveness states (HEALTHY, QUIET, UNVERIFIED, DEGRADED, BROKEN, UNCOVERED) now make an empty-but-active source visible.
- Correction needed: activation and verification in production. On 2026-11-24 06:33Z both ASIC sources still showed 14 of 14 failed checks in the last 7 days and no event since 7 Sep (state BROKEN in the first weekly baseline). Confirm a real ASIC release is collected after activation.
- Reference set: not applicable (coverage failure, no single incident).

### LOG-005  Victorian court data leak suppressed  (found 2026-11-24)
- What happened: hackers leaked sensitive Victorian court data to the dark web. First report TJR collected: ABC News, 2026-08-06T19:10Z.
- How TJR handled it: observed. Collected 50 minutes after publication, disposition SUPPRESS, `suppressed` true, never briefed.
- Miss type: suppressed.
- Cause (inferred): suppression rules treated it as not relevant; reason not read from `suppression_reason`.
- Correction made: none yet. Proposed as candidate C2-001.
- Correction needed: read `suppression_reason` for this event and fix the rule if it was wrong; owner decides materiality.
- Reference set: RS-054 (was candidate C2-001; confirmed_material in v3).

### LOG-006  OAIC notification sources not delivering  (found 2026-11-24 by the first weekly baseline)
- What happened: OAIC Breach Notifications and OAIC Privacy Determinations & News have failed 14 of 14 checks in the last 7 days; last events 2026-08-10 and 2026-08-29. RBA Media Releases and the Optus National Outage Register are registered active but were not checked at all in the last 7 days.
- How TJR handled it: observed in the source-coverage section of `docs/intelligence-weekly-baseline-2026-11-24.md` (BROKEN).
- Miss type: source not collecting.
- Cause: unknown; not investigated.
- Correction made: none. The weekly baseline now counts source-coverage states every week.
- Correction needed: owner decides whether each is wanted; if so, diagnose and repair, then confirm a real item is collected.
- Reference set: not applicable.

### LOG-007  Origin Energy and Quest breach developments suppressed  (found 2026-11-24, reference set v3)
- What happened: Origin's 21 Aug development (full bank account numbers of as many as 60 customers accessed) and the Quest Apartment Hotels breach (19 Aug; 22 Sep follow-up telling customers to replace passports and licences).
- How TJR handled it: observed. Origin row `abec8447` (ABC, 2026-08-21T01:06Z) collected 18.9 hours later and dispositioned SUPPRESS. All 3 matched Quest rows are suppressed (RS-063).
- Miss type: suppressed (development of an incident already known).
- Cause (inferred): suppression of follow-ups to a known story and of a low-relevance media source; `suppression_reason` not read for these rows.
- Correction made: none yet.
- Correction needed: read `suppression_reason` for both; decide whether a development that adds customer consequence (bank details, passports) may be suppressed.
- Reference set: RS-042 (lifecycle entry 2026-08-21, folded candidate C2-U03) and RS-063.

### LOG-008  Sydney/NSW storm outage (46,000+ homes) collected 11 days late  (found 2026-11-24, reference set v3)
- What happened: wind storm on Saturday 5 Sep 2026 left more than 46,000 homes without power (Endeavour Energy network, 250+ fault sites).
- How TJR handled it: observed. The only matching row is a Google News copy of Nine, collected 2026-09-16T07:16Z (about 11 days after the event); no mainstream or distributor row.
- Miss type: collected late.
- Cause (observed): the event precedes the 2026-09-06 feed-ceiling step (mainstream volume about 4x lower; Google News, iTnews and ARN not yet added).
- Correction made: the 6 Sep collection change (already in place).
- Correction needed: none for this incident; it is a coverage-limited period (P06) in the v3 baseline.
- Reference set: RS-080 (was candidate M-04).

### LOG-009  OFX Group cyber incident never collected  (found 2026-11-24, reference set v3)
- What happened: OFX Group disclosed a cyber incident to the ASX (2026-10-01T23:03Z per the v1 record).
- How TJR handled it: observed. No row matches OFX in the window; the registry has no ASX announcements source; the announcement came within an hour of the 2-4 Oct no-collection gap (zero reports on those days).
- Miss type: not collected (source gap plus collection gap).
- Cause: observed as above.
- Correction made: none.
- Correction needed: owner decides whether an ASX announcements source is wanted.
- Reference set: RS-032 (the one operational-disruption miss in the v3 baseline; period P10, coverage-limited).

### LOG-010  ASD critical alert on Adobe Commerce/Magento escalated but never briefed  (found 2026-11-24, reference set v3)
- What happened: ASD CRITICAL alert, active exploitation of Adobe Commerce and Magento Open Source, 2026-09-09 (iTnews: Australian stores under attack).
- How TJR handled it: observed. The ACSC alert row was collected 2026-09-09T20:07Z (13 hours after the alert row's time), 3 matched events were dispositioned ESCALATE; no event brief_id, no daily brief, intelligence_briefs or product mention was found by title pattern.
- Miss type: detected but not briefed (warning not converted).
- Cause: not traced.
- Correction made: none.
- Correction needed: confirm an ESCALATE primary-authority alert with stated Australian exploitation always reaches a brief (same as LOG-003).
- Reference set: RS-057 (was candidate C2-005); the only comparable-period warning not converted in the v3 baseline.

### LOG-011  ORI selection starved by previously persisted events  (found 2026-12-07)
Failure class: **selection defect in the ORI brief** (intelligence_briefs). Not the delivered Telegram edition (LOG-012) and not collection coverage (LOG-013).
- What happened: the 06:02 ORI brief on 7 Dec reported "Collected 2090 items ... Classified 0 new events ... events=0".
- How TJR handled it: observed. The ORI brief chose only from events not yet stored (`filter_unpersisted_events`). The 10-minute continuous collector stores events first, so the brief saw almost nothing new. Prod Ops store read (7 Dec 18:50): since 6 Dec 19:00, 558 events stored, 210 unsuppressed, 0 linked to any brief; 0 to 5 linked per day over ten days. Offline reconstruction (2-6 Dec, approximate): legacy ORI selection equalled the corrected one on 2-4 Dec and held only items below the significance floor (rank < 40) on 5 and 6 Dec.
- Miss type: detected but not briefed (ORI brief only).
- Cause: observed. Collection dedup was used as publication selection.
- Reader impact: limited. Since `BRIEF_EVIDENCE_V1_MORNING=1` the delivered edition reads the stored 72 h window itself and shows the ORI brief only as collection health. Of 25 items the corrected ORI selection would have chosen on 2-6 Dec, 15 already reached the delivered edition's regulation section (own line or merged), 2 were counted but cut by its limit, 6 had been eligible for the previous day's edition, 1 was classified non-material, 1 was not loaded. The first reconstruction (61be19e38) counted 11 as "recovered"; that overstated it.
- Why the first figure was corrected (Captain accepted, 7 Dec): "recovered" was counted against the ORI brief, not against what the reader received. Re-measured against the delivered edition's own text, the regulation section already carried most items on its own line, merged with a same-regulator report, or reworded; and part of the corrected 24 h window overlapped the previous edition, so those items were eligible a day earlier. Lesson kept: measure reader impact against the delivered reader part, never against an internal selection list.
- Correction made: corrected selection on branch (bc5a9568d, wired in 2529dd15e behind `BRIEF_PUBLICATION_SELECTION_V2`, off); delivery-record join and cross-cycle revisions fixed in 61be19e38. Not enabled.
- Correction needed: the corrected ORI list must not become a second publication authority beside the delivered edition (Captain, 7 Dec). Flag decision: Captain; execution: Prod Ops.
- Reference set: not yet in a set. Reconstruction: `tools/intelligence/reconstruct_editions.py` (approximate; collection timing not retained).

### LOG-012  Delivered morning edition omits significant stored material through its own publication rules  (found 2026-12-07)
Failure class: **publication rules of the delivered Telegram edition** (`eod_assessment.assess_morning`). Independent of LOG-011.
- What happened: offline replay 2-6 Dec (approximate; delivered text held for 4 and 6 Dec only). Of significant stored items (rank >= 40, unsuppressed, 24 h before the edition): regulation items counted but not shown because of the 6-line limit: 8 (2 Dec), 8 (4 Dec), 5 (5 Dec); omitted outright: 1, 0, 1, 7, 1 (Victorian emergency warnings on 4, 5, 6 Dec; security research papers on 5 Dec).
- How TJR handled it: the regulation section ordered items by kind, then by title alphabetically, so the limit cut by alphabet, not significance. Same-regulator reports were merged when they shared one non-generic word, which can join distinct actions. The incident section's materiality rule classified the omitted items as non-material ("other", REFERENCE).
- Miss type: detected but not briefed.
- Cause: observed in code and replay; whether each merge joined distinct actions is measured in the increment-2 comparison.
- Correction made: increment 2 on branch claude/transform-reconstruction-20261207 (significance-led regulation ordering and story-level consolidation, behind `EDITION_CONSOLIDATION_V1`, off).
- Correction needed: incident-path materiality for official emergency warnings (next increment); acceptance on delivered editions.
- Increment 3 (same branch, `EDITION_SIGNIFICANCE_V1`, off): material the materiality rule filed as "other" from 31 mapped, already-collected sources is assessed beside regulator releases on stated criteria and ordered by significance across domains; the regulation limit no longer cuts a decision behind lower-significance items when the flag is on. Australian warnings keep their own section and are not ranked away.
- Reference set: not yet in a set.

### LOG-013  Coverage limits behind thin breach and regulatory reporting  (found 2026-12-07; standing)
Failure class: **collection and source coverage**. Not a selection or publication defect; silence here is not absence of events.
- What happened: 68 sources paused by principal direction (ABC, Guardian, Google News cyber feeds, Downdetector, AEMO pending permission); OAIC refused (403) and not delivering (LOG-006); ASIC watchlist route needs a key (LOG-004); no ASX or corporate newsroom source (LOG-009).
- How TJR handled it: sources report as paused or silent; source health does not alert.
- Miss type: not collected.
- Cause: observed (principal direction, publisher refusal, missing route).
- Correction made: none in Transform; routes are owned by Prod Ops.
- Correction needed: permitted-channel routes (Prod Ops); Transform states the gap in each edition rather than reporting "no incident".
- Reference set: n/a.
