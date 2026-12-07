# Handover: PDB Transform

Receiving stream: **PDB Transform**. Owns intelligence product development and effectiveness: collection-to-selection logic, morning
and evening publication content, narrative quality, analytical capabilities, historical reconstruction and missed-material
quantification, and intelligence effectiveness measurement. Production deployment, flags, database authority, permissions and
scheduled operations belong to Prod Ops (`HANDOVER-PROD-OPS-STABILISE.md`). Shared dependencies are listed in section 8.
The Captain will provide the Transform commissioning mandate, intelligence doctrine, reference editions and acceptance framework
separately. This handover does not redesign or interpret those deliverables.

## 1. Existing intelligence architecture and capabilities (reuse, do not rebuild)
- Collection: `intelligence/ingestion/collection_engine.py` (`collect_all`, `process_collected`), source adapters, Firecrawl render path (`scrape_adapter.py`, flag-less but key-dependent), emergency alert adapters. Continuous collection every 10 min persists new events; daily collection at 06:00.
- Classification and ranking: `intelligence/classification/` (classifier, filter, deduplicator), `intelligence/ranking/ranker.py` (rank_score 0–100; `top_events`).
- Persistence: `intelligence/persistence/intelligence_store.py` (`save_event`, `filter_unpersisted_events`, `link_events_to_brief`, `save_brief`, new `fetch_window_events` and `fetch_confirmed_cycles`, both fail closed).
- Briefing: `intelligence/brief/brief_generator.py` (ORI canonical brief, cloud-capable narrative), `intelligence/captains_brief.py` (Captain's morning brief, EOD summary, weekly), `intelligence/eod_assessment.py` (EOD assessment sections), `intelligence/brief/render.py`.
- Publication selection core: `intelligence/brief/publication_selection.py` (pure; significance 40; one version per identity; consequential update rule; delivered history only). Store adapter: `intelligence/brief/publication_window.py` (behind flag `BRIEF_PUBLICATION_SELECTION_V2`, default OFF) and evening filter `evening_filter` (behind `EVENING_PUBLICATION_STATE_V1`, default OFF).
- Narrative: `intelligence/brief/llm_provider.py` (one attempt, deterministic fallback, cloud route only with `OLLAMA_CLOUD_NARRATIVE=1` and eligibility via `brief_generator.cloud_eligible_event`), `intelligence/eod_narrative.py` (EOD narrative, flag `EOD_NARRATIVE_V1`, default OFF). Deterministic fallback is the authoritative content on any failure.
- Eligibility and rights: `intelligence/judgements.public_source` (allowlist `config/judgement_source_allowlist.json`), `config/` source registry (`terms_reviewed` in the store), runtime pause list. Content scoring now applies the terms-review gate (branch).
- Investigations, assessments, persistent knowledge: `config/intelligence_requirements.json`, standing assessments and forward watch in the brief, `docs/intelligence-missed-incident-log.md`, reference sets under `knowledge/intelligence-reference-set/`.
- Content signals (overlay, comms): `intelligence/content_intelligence_service.py` (insert-only writer on branch; terms gate on branch).
- Source effectiveness: `intelligence/source_effectiveness.py` (HEALTHY, QUIET, UNVERIFIED, DEGRADED, BROKEN, UNCOVERED, and SUSPENDED on branch). Portal mirror `lcars-portal/src/lib/sourceEffectiveness.ts` does NOT know SUSPENDED (portal retired; do not reopen frontend work without Captain instruction).
- Analytical building blocks: `intelligence/incident_clustering.py` (within-disruption clustering; flags ON in production), `intelligence/delivery_tiers.py`, `intelligence/analysis/exposure_rules.py` (branch: overlap- and measure-aware cumulative exposure; no summed totals), `intelligence/brief/domain_picture.py`, `intelligence/longitudinal_trends.py`.

## 2. Collection, classification, discovery and selection: current behaviour and defects
- **Known and material (Transform owns the fix; Prod Ops deploys):** the morning brief selected only events NOT already stored. Continuous collection stores events every 10 min, so the 7 Dec 06:02 morning edition reported "Collected 2090 items … Classified 0 new events … events=0". Morning editions since 25 Nov carried 1–5 events. Fix is on branch (section 5). Live verification is NOT done.
- Collection dedup (`filter_unpersisted_events`) is correct for storage and must stay. Publication dedup is separate and is the new selection core.
- Discovery: 99 sources in the 6 Dec run; 68 paused by principal direction (section 8). Breach and cyber coverage depends on paused or refused sources (OAIC refused; ABC and Guardian suspended). Transform should not assume coverage that Prod Ops has not restored.
- Source health states are reporting only; they do not alert.

## 3. Morning and evening publication mechanisms
- Morning: ORI brief (06:02) → `publication_window.select_top` when the flag is on → `save_brief` → link events to the brief only if not already linked (no relinking). Confirmed delivery is the only evidence of communication (`captains_daily_briefs.telegram_status = CONFIRMED`, linked by `morning_cycle_id`). Unreadable store falls back to the legacy selection with an error log.
- Evening: EOD brief (18:00) is deterministic. It uses `_get_recent_signals` (persisted window since 07:00) plus `evening_filter` (flag off). Morning-repeat removal keeps: new items, new evidence with changed content (whatever the score), material reassessment (+10 score, not the only test), new escalation. If morning state cannot be read, every signal is kept and the EOD says so.
- Evening narrative: `eod_narrative.generate` on eligible items only, through the existing route; off by default.
- Known evening gap: the EOD assessment path (`generate_eod_summary`) also has a legacy branch that does not call the new helpers. Confirm which branch is live before enabling flags.

## 4. Narrative generation and deterministic fallback
- Cloud route: live in production since 9b7bdef74 for the ORI morning brief only. No cloud call has been observed in production (the 18:00 EOD path cannot reach it). Morning run Tue 8 Dec: see Prod Ops item 6.
- Model call success is not evidence of intelligence coverage. Report narrative execution separately from selection.
- Deterministic content must never omit material intelligence excluded from external processing. The prompt-only filter (PR 919) is the mechanism; test: `tests/test_cloud_narrative_scope.py`.

## 5. Branches, commits and regression evidence (exact)
| Branch | Head | Content | Tests |
|---|---|---|---|
| claude/integrated-remediation-20261207 | d19f524c1 (+ this handover commit) | morning selection wired (flag off); evening state; EOD narrative (flag off); content writer insert-only; terms gate; recovery runner; reconstruction and quantification; owner package (rejected); dependent procedures | integration set 66 passed (with the others below = 94) |
| claude/morning-selection-persisted | bc5a9568d | selection core | 13 |
| claude/source-health-suspended | 7c0122bb1 | SUSPENDED state | 38 (with effectiveness and weekly baseline) |
| claude/exposure-overlap-rules | 805e9a696 | cumulative exposure rules | 4 |
| claude/verification-state-unknown | dd4f4f657 | infra narrative unknown state | 3 |
| claude/allowlist-cloud-sources-20261207 | 56ea1c6d0 | allowlist additions (not deployed) | 51 (related suites) |
Worktrees: `/root/work/impl-20261207`, `/root/work/morning-selection-20261207`, `/root/work/src-health-20261207`, `/root/work/vs-unknown-20261207`, `/root/work/ollama-cloud-wt`. Worktrees are local; branches are not pushed.
Evidence that is NOT independently verified: all of the above tests were run and written by the same session. The morning selection has not been run against the live store. Reconstruction has not been run.

## 6. Intelligence misses and failure classes (LOG-001 to LOG-010, reopened; `docs/intelligence-missed-incident-log.md`)
- Failure classes: (a) ESCALATE events never briefed (LOG-003, LOG-010); (b) WATCH or REFERENCE disposition on material state-government or named-organisation incidents (LOG-001, LOG-002); (c) follow-up developments suppressed (LOG-007, LOG-005); (d) source silent or refused (LOG-004 ASIC, LOG-006 OAIC, LOG-009 OFX via ASX with no source); (e) selection defect: persisted material not selected (7 Dec, NEW, not in the log yet; add as LOG-011).
- Per entry status: LOG-001 (rule trace not done); LOG-002 (rule not written); LOG-003 and LOG-010 (rule test planned; reproduce with the replay tool); LOG-004 (repair in production, key missing); LOG-005 and LOG-007 (suppression_reason not read, rule not written); LOG-006 (refused; permitted route only); LOG-008 (accepted as coverage limit); LOG-009 (corporate newsroom route, not implemented).
- Remediation acceptance: each rule must have a positive fixture (the miss is now caught) and a negative fixture (no excess inclusion). Do not use unverified incidents (PetSure, Scanlan Theodore) or disputed populations as fixtures.

## 7. Historical reconstruction and missed-material quantification
- Tool: `tools/intelligence/reconstruct_morning.py` (read-only; counts and identifiers only). Dependent procedure: `deploy/local-intel/dependent-procedures-20261207.md` step 4.
- **Reconstruction limitation (state in every report):** the legacy morning selection cannot be reproduced exactly, because the collection timing that determined it was not retained. Reconstruction therefore recomputes only the corrected selection over the persisted window. The delivered editions remain the authoritative record of what was published. Missed-material quantification compares the corrected selection with the delivered editions; it does not claim the legacy edition is recomputed.
- Not yet run. Blocked on the store read path (owner route, Prod Ops).

## 8. Shared dependencies (linked; one owner each)
- Flag enablement of `BRIEF_PUBLICATION_SELECTION_V2`: production change owned by Prod Ops; acceptance of the output owned by Transform. Keep OFF until live schema, permissions and selection behaviour are verified.
- Store read path for reconstruction: restricted assurance role, owned by Prod Ops. Transform consumes it; Transform does not request new privileges.
- Source pause list and rights: owned by Prod Ops (principal direction). Transform must not reactivate a paused source or treat its silence as absence of news.
- Allowlist: Prod Ops deploys; Transform defines eligibility rules. Coupling with the public judgement and agent routes is undecided (Captain).

## 9. Current analytical and editorial limitations
- Coverage: ABC, Guardian, OAIC, ASIC watchlist, Downdetector, AEMO (pending permission), Google News cyber feeds paused. Breach and regulatory coverage is therefore thin. Do not present silence as "no incident".
- No cross-sector correlation product yet. Cumulative exposure rules exist as a pure module only; they are not wired into briefs. Second-order and forward-watch indicators are designed, not built.
- Breach counts: the Woolworths 14m figure is a record count, not a unique-person count. Dan Murphy's population is disputed. DoorDash Australian exposure is unconfirmed. AI involvement is company-reported only (DoorDash).
- Disclosure clustering on 3–4 Dec is not evidence of increased attack frequency.
- The 7 Dec watch: PetSure and Scanlan Theodore are UNVERIFIED (no source found after four searches each). Services Australia/OpenAI agent, youX and Ticketek are leads only.
- Evaluation: no effectiveness measurement is in production. Reference editions and acceptance framework are the Captain's to provide.

## 10. Reusable capabilities and technical dependencies
- Pure modules with tests: publication_selection, publication_window (adapter), evening_filter, eod_narrative, exposure_rules, source_effectiveness (with SUSPENDED), hosted_write_policy (serving Prod Ops).
- Dependencies: Supabase-compatible REST via the local router; `anthropic`-free narrative path (LLMProvider); Ollama Cloud route (Prod Ops controls); Firecrawl (key not provisioned).
- Reuse, do not rebuild: `intelligence/brief/render.py`, `captains_brief` section builders, `brief_evidence.current_developments`.

## 11. Outstanding product defects (accountable: Transform unless marked)
1. Morning selection defect: enable the flagged selection after live verification (decision: Captain; execution: Prod Ops; acceptance: Transform). Add LOG-011 to the missed-incident log.
2. Evening path: confirm which EOD branch is live; apply the publication-state filter to the live branch; add the narrative section only after Prod Ops enables the flag.
3. Missed-incident rule fixes LOG-001, 002, 003, 005, 007, 010 (rule and fixtures; positive and negative).
4. Corporate newsroom sources for breach disclosures (LOG-009 route); coverage plan is Prod Ops for registration, Transform for rules.
5. Source-health SUSPENDED: the portal mirror (retired frontend) is not updated. Transform decides whether the mirror is needed; do not reopen the frontend without Captain instruction.
6. Cross-sector correlation, cumulative exposure in briefs, second-order consequence, forward indicators (scams, identity fraud, seasonal): design, not built.

## 12. Verification and rollback for Transform outputs
- Each change: branch, tests (positive and negative), a reconstructed comparison against delivered editions, and a flag. Flag off in production until Captain acceptance.
- Rollback: flag off; no data changes. Selection writes link rows only when a brief is saved: rolling back does not unlink (record in the change note).

## 13. Recommended immediate priorities
1. Read the Tue 8 Dec narrative output (Prod Ops re-runs the watcher if the file is absent); record cloud activity or its absence; this informs the narrative quality review.
2. Prepare the live morning comparison (reconstruction plus delivered editions) to run as soon as Prod Ops provides the store read.
3. Accept or reject the corrected morning selection on that comparison; do not enable without acceptance.
4. Add LOG-011 and the rule-fix fixtures (section 11, items 1 and 3).
5. Receive the Captain's commissioning mandate, doctrine and reference editions; map them to section 11 without redesigning.
