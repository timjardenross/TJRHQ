# Transition summary (7 Dec 2026)

**Production safety:** safe as far as the recorded evidence shows. Only PR 918 and PR 919 changed production code (main at 9b7bdef74). Runtime additions: cloud-narrative drop-ins, source-pause drop-in (68 paused), and the hosted write policy in SHADOW on nine router listeners. No enforcement. No owner grant executed. All new features behind flags that are OFF. One live defect: the content overlay writer is refused (403) on every write since 6 Dec 19:12 (112 refusals); it does not widen exposure because nothing is written.
**Live product defect:** the morning edition drops persisted material. Fix is branch-tested; not enabled.

**Completed and accepted:** PR 918, PR 919 (deployed, approved); hosted write policy in shadow (provisionally accepted, non-mutating test only).
**Branch-tested, not deployed:** morning selection core (bc5a9568d); integrated remediation (d19f524c1, with this handover commit on top); source-health SUSPENDED (7c0122bb1); exposure rules (805e9a696); verification_state unknown (dd4f4f657); allowlist amendment (56ea1c6d0, coupling undecided).
**Rejected and prohibited:** owner-execution package 2747ca809. Codex's rejection findings are not in the delivery record and must be attached (blocker B1).
**Outstanding, by stream:** Prod Ops — deployment of the branches in order; content writer deploy and grant (after the gate); assurance role creation and corrected package; hosted policy review and version control of containment code; ASIC and OAIC routes; checkpoint and watcher re-arming. Transform — morning selection acceptance and live comparison; evening path; LOG rule fixes; reconstruction and quantification (after store read); effectiveness measurement; analytical capabilities (design only today).

**Immediate risks and dependencies:** content writer refused; morning edition selection defect; OAIC and ASIC silent; hosted pass-through writes unbounded (shadow only); containment code unversioned; scheduler write authority not settled.

**Artefacts:** 
- Handover packages: `docs/handover/HANDOVER-PROD-OPS-STABILISE.md`, `docs/handover/HANDOVER-PDB-TRANSFORM.md`, this summary, in branch `claude/integrated-remediation-20261207` (worktree `/root/work/impl-20261207`).
- Register: `p3/ops/intelligence-remediation-register-20261207.md` (sections A–O); deployment record `p3/ops/DEPLOYMENT-STATE-20261206.md`.
- Dependent procedures: `deploy/local-intel/dependent-procedures-20261207.md`.

**Scheduled activities needing transfer:** Tue 8 Dec 07:50 narrative watcher (process-bound; Prod Ops re-runs if absent); Tue 06:02 ORI morning brief; daily 06:00 collection; 18:00 EOD; checkpoint time to be confirmed (B3).

**Genuine blockers to safe handover:**
- B1: Codex's rejection findings for 2747ca809 are not in the delivery record. The Prod Ops handover cannot list them until attached.
- B2: the narrative watcher and checkpoint are processes of this session; they must be re-armed by Prod Ops.
- B3: the directive refers to a Tuesday 18:30 checkpoint; the checkpoint run on 7 Dec at 18:30 is confirmed, and the next time is not.
- Not verified: the Codex-reviewed status of every branch; the store-dependent work.

Commit identifiers and file locations are recorded in the handover commit (see the reply).
