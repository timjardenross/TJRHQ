# Handover: Prod Ops Stabilise

Receiving stream: **Prod Ops Stabilise**. Owns production deployment, runtime, database authority and owner execution (through the
host-root operator), restricted access, source health and collection reliability, provider and expenditure controls, backup and
resilience, scheduled verification and the 18:30 checkpoint. Transform's work is in `HANDOVER-PDB-TRANSFORM.md`. Shared dependencies are
listed in section 9 with one owning stream each.

## 1. Current state and baseline
- Production repository: `/opt/starship-endeavour`, checked out at `main` = **9b7bdef74** (PR 918 merged 4f3a1dc53; PR 919 merged 9b7bdef74). This is the accepted baseline.
- Runtime changes made outside git (must be captured, see section 10): systemd drop-ins listed in section 4; `/etc/hosts`/router hosts edits for the cloud narrative; router code under `/opt/tjrhq-local-rest` (not version-controlled).
- Production is safe in the following sense: all new features are behind flags that are OFF (section 4); the hosted write policy is in SHADOW (records, never refuses); no owner grant has been executed; no privilege was widened.

## 2. Deployed versus not deployed
| Item | Status | Where |
|---|---|---|
| Ollama Cloud narrative route (PR 918, PR 919) | DEPLOYED at 9b7bdef74; scheduler flag ON; no cloud call observed in production yet (see 6) | repo `main` |
| Source-pause drop-in (68 paused, effective) | DEPLOYED | `/etc/systemd/system/intelligence-scheduler.service.d/source-pause.conf` |
| Hosted write policy, SHADOW | DEPLOYED to 9 router listeners (7 Dec 19:00) | drop-ins `/etc/systemd/system/tjrhq-local-router@.service.d/write-policy.conf` and `tjrhq-local-router.service.d/write-policy.conf`; router patch in `/opt/tjrhq-local-rest/router.py`; backups `p3/ops/backup-router-20261207/` |
| Allowlist amendment (GA Earthquakes, Federal Register, VicEmergency) | NOT DEPLOYED. Branch `claude/allowlist-cloud-sources-20261207` at **56ea1c6d0** (local only). Captain approved the three sources; the shared-allowlist coupling decision is unresolved (section 8) | local worktree `/root/work/ollama-cloud-wt` |
| Source-health SUSPENDED state | BRANCH TESTED, NOT DEPLOYED. Branch `claude/source-health-suspended` at **7c0122bb1** (38 tests). Portal UI mirror not updated | `/root/work/src-health-20261207` |
| Exposure-overlap rules | BRANCH TESTED, NOT DEPLOYED. `claude/exposure-overlap-rules` at **805e9a696** (4 tests) | same |
| verification_state unknown in scheduler | BRANCH TESTED, NOT DEPLOYED. `claude/verification-state-unknown` at **dd4f4f657** (3 tests) | `/root/work/vs-unknown-20261207` |
| Morning publication selection core | BRANCH TESTED. `claude/morning-selection-persisted` at **bc5a9568d** (13 tests) | `/root/work/morning-selection-20261207` |
| Integrated remediation (morning selection wired behind flag; evening publication state; EOD narrative; content_signals insert-only writer; terms-review gate; hosted write policy repo copy; recovery runner; reconstruction; owner package; dependent procedures) | BRANCH TESTED, NOT DEPLOYED. `claude/integrated-remediation-20261207` head **d19f524c1** (this handover is committed on top) | `/root/work/impl-20261207` |

## 3. Accepted, rejected, outstanding
- **Accepted:** PR 918 and PR 919 (deployed, Captain-approved). Hosted write policy in shadow (provisionally accepted as verified through the non-mutating test; enforcement NOT authorised).
- **Rejected:** owner-execution package **2747ca809** (in branch history; files in `deploy/local-intel/owner-package-20261207/`). It is **prohibited from execution**. Preserving it is not approval. Codex's rejection findings are required for this section and are NOT in the delivery record available to the author of this handover (see section 11, blocker B1). Do not correct the rejected package as part of handover; a corrected revision needs a new Codex review.
- **Outstanding:** everything in section 7.

## 4. Runtime configuration and flags (verify on arrival; these are the values at 7 Dec 2026 ~19:00 AEDT)
- Scheduler effective: `OLLAMA_CLOUD_NARRATIVE=1` (cloud route for ORI morning brief only). `INCIDENT_CLUSTERING_V2=1`, `DELIVERY_TIERS_V1=1` (from `rehearsal-flags.conf`; effect on brief not yet traced). `EMERGENCY_ALERTS_BOM_CAP=0`. `INTEL_ORIGINAL_PUBLISHER_VERIFY=0`.
- Scheduler flags NOT set (so OFF): `BRIEF_PUBLICATION_SELECTION_V2`, `EVENING_PUBLICATION_STATE_V1`, `EOD_NARRATIVE_V1`, `PDB_P3_SINGLE_MORNING_COLLECTION` (handoff off), `CAPTAINS_BRIEF_RECORD_EVENTS`.
- `FIRECRAWL_API_KEY` is NOT provisioned to the scheduler, so the ASIC and AEMO render routes are inactive.
- Paused sources: 68 effective (AEMO Market Notices, OAIC Breach Notifications and Privacy Determinations, ASIC watchlist, ABC News and Business, Guardian Australia, Google News cyber and APRA/ASIC feeds, Downdetector AU for 13 telecom and energy pages). Retained by Captain decision except where section 7 says otherwise.
- Router listeners: `tjrhq-local-router.service` and `@{context,human-systems,mission,model-router,ops,scheduler,tts,xo-bot}` — all active on ports 18440–18447 at last check.
- Hosted write policy: `/opt/tjrhq-local-rest/hosted_write_policy.json` `"mode": "shadow"`. Accountability file `/var/lib/tjrhq-local-router/write-accountability.jsonl` (time, group, route, method, verdict only). **Not yet observed a live record** (verified only by the non-mutating test).

## 5. Database authority, permissions and owner execution
- Local store is authoritative for intelligence data. The local PostgREST (`tjrhq-local-rest`) sits behind per-identity router listeners. Each identity has its own DB role `intel_g_<group>` with table grants from `deploy/intel-storage/operational/identity_roles.sql` (accepted matrix, 181 table-privilege rows).
- Hosted Supabase is still referenced by configuration (`SUPABASE_URL` in the scheduler). Write authority for hosted pass-through names is NOT settled (section 8). Hosted pass-through forwards any method with the caller's own key; the shadow policy records but does not restrict it.
- Owner route (accepted by Codex's investigation): host root → `docker exec -u root tjrhq-intel-ops` → PostgreSQL peer map `rootonly` → postgres role → database `intel`. No owner password. Peer refusal to other users is intentional containment. Documented in `install_shadow.sh`, `pg_hba.conf`, `pg_ident.conf`, `localintel_backup.sh`.
- Backup: roles-only backup per `localintel_backup.sh`. The monitor at 18:30 reported backup age 15.7 h (checksums on, zero failures).

## 6. Scheduled activities and ownership transfer
- **Tue 2026-12-08 07:50 AEDT:** background job waits, then runs `/root/work/p3/ops/verify-narrative-morning.sh 2026-12-08` and writes `/root/work/p3/ops/verify-narrative-morning-20261208.out`. The job is a process owned by the current delivery session and will NOT survive handover: **Prod Ops must re-run it manually** (command above) if the output file is absent. Expect the ORI morning cycle at about 06:02 AEDT. Expect cloud route activity only if the morning brief selects a cloud-eligible item. No call is not evidence of zero eligible intelligence.
- **Daily 06:00 AEDT:** collection; **06:02 AEDT:** ORI morning brief (flag off handoff, collects its own sweep); **07:00 AEDT:** morning Captain's brief; **18:00 AEDT:** EOD brief (deterministic; EOD narrative flag OFF).
- **Continuous collection:** every 10 min (persists new events). **Morning brief selection defect** (section 9) means the morning edition drops persisted material until the flagged selection is enabled.
- **Checkpoints:** the observation checkpoint job (`verify-monday.sh observe`) completed on 7 Dec at 18:30 AEDT (`verify-observe-20261207-1830.md`). The directive refers to a "Tuesday 18:30" checkpoint; **Prod Ops must confirm the next scheduled checkpoint time and re-arm it** (blocker B3).

## 7. Outstanding Prod Ops work (accountable: Prod Ops)
1. Review and deploy, in this order after Captain decision: verification_state branch (dd4f4f657); source-health SUSPENDED branch (7c0122bb1) with UI mirror update; allowlist amendment (56ea1c6d0) only after the coupling decision (section 8).
2. **content_signals writer (urgent, live defect).** Production still runs the merge writer. Every scheduler overlay write is refused 403 (112 refusals from 6 Dec 19:12 to 7 Dec 18:30). Deploy the insert-only writer (in integrated branch) with the owner GRANT. **Do not grant INSERT before the terms-review gate is deployed**, because the gate exists only on the branch.
3. Owner execution of a corrected package, after Codex pre-execution approval: re-issue the grant, role and views with the rejection findings addressed (section 3, B1). Use `deploy/local-intel/owner-package-20261207/` as the template and `deploy/local-intel/dependent-procedures-20261207.md` for the dependent steps.
4. Restricted assurance: revision B views are generated fail-closed (32 text-eligible sources). Revision B has no role-creation step; the corrected package must add it. Denial matrix must pass before any use.
5. Hosted write policy: keep shadow. Review the accountability file for 7 days. Capture `/opt/tjrhq-local-rest` into version control (currently unversioned). Enforcement is NOT authorised.
6. Source recovery: OAIC — permitted route is data.gov.au statistics (weekly), not oaic.gov.au HTML (site refuses with 403; do not work around it). ASIC — decide between provisioning a Firecrawl key (metered; decision) or the official news-alert mailbox (decision). AEMO — paused pending a resolved permission conflict (website terms say personal use or as authorised; copyright page grants reuse with attribution).
7. Scheduler write authority question (`SUPABASE_URL` vs local store) — section 8.
8. Operational defects to watch: intelligence-scheduler auth refusals (112 content_signals, 2 db_size), infra-narrative `verification_state` 404 warnings each morning and evening until 2 is deployed, tg-resiliencebot tracebacks (3, unexamined), human-systems refusals (4).

## 8. Shared dependencies (linked, not duplicated)
- **Shared allowlist coupling:** `config/judgement_source_allowlist.json` also governs the public judgement route and the agent route. Adding the three sources widens those routes too. Decision owner: Captain. Recommended: a cloud-only list (Prod Ops deploys; Transform defines eligibility).
- **Store read path for Transform:** the restricted assurance role (section 7 item 4) is Prod Ops. Transform consumes it for reconstruction and quantification. Transform does not get a new role.
- **Morning selection flag:** `BRIEF_PUBLICATION_SELECTION_V2` enablement is a production change owned by Prod Ops. Its acceptance (whether the new morning edition is right) is owned by Transform.

## 9. Risks and dependencies
- Live: content overlay writes refused; morning edition drops persisted material (defect); OAIC and ASIC silent; ABC and Guardian suspended by principal direction.
- Dependency: hosted pass-through writes unbounded until enforcement; enforcement needs an approved policy and a per-caller map (services that reach listeners with hosted keys are not yet enumerated).
- Containment code is outside git: `/opt/tjrhq-local-rest/router.py`, `local_guard.py`, `rest_proxy.py`, `hosted_write_policy.py` (copy). Version it.
- Expenditure: no new paid providers. Firecrawl free plan and Gemini quota are existing; any increase needs a decision.

## 10. Backup, recovery and resilience
- Roles-only backup procedure is in `localintel_backup.sh`; run before any owner execution. Verify checksums.
- Rollback for router policy: delete the two drop-ins, `systemctl daemon-reload`, restart the nine listeners. Backups of the original router files: `p3/ops/backup-router-20261207/`.
- Rollback for cloud narrative: remove `zz-ollama-cloud-narrative.conf` drop-ins (scheduler and model-router), restore `router.hosts` from `/root/work/p3/ops/ollama-cloud-backup/router.hosts.before-cloud-20261207`, restart.
- Rollback for owner package: `deploy/local-intel/owner-package-20261207/05_rollback.sql` (applies only to a corrected package; the rejected revision is not to be run).

## 11. Evidence and verification status
- **Accepted by Captain:** baseline 9b7bdef74; PR 918 and PR 919 deployment.
- **Verified in production:** scheduler auth denial for unauthorised callers (live check); router refusals for unknown names; accountability records in the non-mutating test (run on the deployed module, not a production write).
- **Branch-tested only, not independently verified:** all 94 regression tests (66 integration + 3 + 25), written by the same session; the morning selection e2e tests use a fake store; the owner SQL has not been executed on a database; reconstruction and quantification have not been run.
- **Not verified:** the cloud route's production accounting (no call observed); whether the flagged morning selection matches a real delivered edition; the terms-gate effect on historical rows; the source licence reads (web search, not legal review).
- **Blocker B1:** Codex's rejection findings for 2747ca809 are not in the delivery record provided to the author. This handover cannot list them. Attach them before this package is relied on for the owner-execution item.
- **Blocker B2:** `verify-narrative-morning` and the checkpoint job are process-bound; re-arm them under Prod Ops.
- **Blocker B3:** confirm the Tuesday 18:30 checkpoint time.

## 12. Recommended immediate priorities
1. Attach Codex's rejection findings (B1); re-arm the 07:50 Tuesday narrative verification (B2).
2. Decide: content_signals writer deploy + GRANT (after the gate deploy); the morning selection flag (after the Transform acceptance of the corrected edition).
3. Decide the allowlist coupling (cloud-only list recommended).
4. Version the containment code; keep the shadow policy; review accountability records.
5. Confirm the checkpoint time and re-arm it (B3).
