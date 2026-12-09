# PDB edition package: independent assurance and controlled activation (9 Dec 2026)

Branch `claude/pdb-edition-package-20261209`, cut from `main` at 65ca3c133. It carries only the edition work from
`claude/transform-reconstruction-20261207`. Left out: Emergency Alerts, the AI task contracts (`intelligence/ai_tasks`), the
handover and commissioning documents, the local store (`deploy/local-intel`) and the content-signal recovery runner. Every change
sits behind a flag that is off by default, so merging changes nothing until a flag is set.

## Evidence
- Package tests: 194 pass.
- Existing `main` tests that import the modified modules (116 files): 3,017 pass, 2 skipped, 3 xfailed.
- Ruff is clean.
- Replay 2–6 Dec (offline snapshot, all edition flags on, compared with the delivered form):
  - World items in delivered editions: 5 → 10.
  - Size: +3%.
  - 5 "Australian relevance" lines.
  - Evening process share: 44–72% → 19–26% (increment 6).
  - Outputs are local only, because they hold publisher text.
- No flag adds a model call, provider, service, store or source except EOD_NARRATIVE_V1 (below).

## Flags and proposed stages
Each flag is reversed by unsetting it and restarting the brief service. No data migration is involved.

| Stage | Flag | What it changes | Model call |
|---|---|---|---|
| 1 | `BRIEF_ORI_DETERMINISTIC_V1` | Removes 4 ORI model calls that time out and that nothing reads; output is equal to production (tested) | Removes calls |
| 2 | `EDITION_CONSOLIDATION_V1` | One story per development across sources; corroboration, escalation and contradiction marked | None |
| 2 | `EDITION_SIGNIFICANCE_V1` | Significance-led edition across world, strategic and intellectual layers; 42 mapped sources; Australian-dependency criterion; per-domain coverage-gap line | None |
| 2 | `EDITION_PUBLISHED_WINDOW_V1` | "New" means published in the window; undated items are labelled, not assumed | None |
| 2 | `BRIEF_READER_EDITORIAL_V1` | Reader form: process wording removed; Australian relevance line | None |
| 2 | `BRIEF_RELATED_HISTORY_V1` | One line of history when a development builds on an item already delivered | None |
| 2 | `BRIEF_INDICATOR_LEDGER_V1` | Indicators from standing judgements carried and scored; outcomes recorded through the CLI | None |
| 3 | `BRIEF_EVENING_REVISIT_V1` | Evening revisits the morning across all domains | None |
| 3 | `EVENING_PUBLICATION_STATE_V1` | Evening drops items the confirmed morning already carried, unless they changed | None |
| Hold | `EOD_NARRATIVE_V1` | Evening narrative through the existing narrative route | **Yes**, so it waits on model allocation |
| Hold | `BRIEF_PUBLICATION_SELECTION_V2` | ORI morning selection from the persisted store (LOG-011) | None. Not the delivered edition; the Captain decides the flag |

## Revision and assurance status (9 Dec, 17:35)
Corrected head: see the PR 935 branch head (the revision named in the Transform review request). Changes since the first review:
- **Rights at publication (Codex HOLD).** Stage 2 re-reads current publisher rights on every build. Headline-only sources keep title and link only and lose their summary before classification and publication; paused, denied or unresolved sources are dropped; unreadable rights use nothing from any mapped source. Regressions: full to headline-only, full to denied, lookup failure, a change after configuration.
- **Flag-off equality (Prod Ops interim review).** The content-scoring change is out of this PR (restored to main; it needs its own PR and approval). The watch-item read, the once-only commentary handling and the empty sub-heading pass are behind `BRIEF_READER_EDITORIAL_V1`, with flag-off tests.
- **Sources.** Reconciled against the live rights file: 42 mapped sources, none paused, 23 headline-only, 19 full. An inactive source (Total Telecom) is removed.
- **Evidence.** Package tests 194 pass; 122 existing test files that import the changed modules, 3,312 pass, 0 fail.

| Dependency before activation | Status |
|---|---|
| Independent re-review of the corrected head (Prod Ops under the temporary pathway; Codex on return) | Requested; open |
| Stage 1 is activated separately through normal controls, not by this PR | Open, Prod Ops |
| Principal approval of the sequence (one line) | Open |
| Content-scoring change (separate PR) | Out of scope here |

## Consolidated activation recommendation (one decision)
Captain direction 9 Dec: one approval, not three cycles. The Principal is asked for one line covering the whole sequence below.
Each stage still advances only through an objective gate, and the Principal can stop or veto at any point.

**Sequence**
1. **Assure and merge, flags off.** Independent review of this branch (Codex, or the temporary pathway, which is not Codex approval). Merging changes nothing.
2. **Stage 1 live at the first allowed window after merge.** `BRIEF_ORI_DETERMINISTIC_V1` only. Output equality with production is already tested, so no shadow is needed beyond the equality replay on the previous day's data. It removes 4 failing model calls.
3. **One shared three-day shadow for stages 2 and 3.** Prod Ops runs `tools/intelligence/replay_briefs.py` each morning on the previous day's data with the stage 2 and 3 flags on. Delivery is unchanged. Transform reviews the counts against the gate below.
4. **Stage 2 live** when the shadow gate passes, at the first allowed window.
5. **Stage 3 live 48 hours later**, only if the stage 2 stop rules have stayed clear. Evening revisit and publication state depend on the morning being stable.
6. **Hold, outside this decision:** `EOD_NARRATIVE_V1` waits on model allocation; `BRIEF_PUBLICATION_SELECTION_V2` is the Captain's decision.

Allowed windows: outside 06:00–07:30 and 17:00–18:30 Melbourne. Prod Ops sets the flags in the brief service environment.

**Gate to enter stages 2 and 3** (all must hold on all three shadow days)
- Every edition generates (3 of 3 morning, 3 of 3 evening).
- No regulator decision or emergency warning carried by the flag-off edition is missing from the flag-on edition.
- Zero items from a restricted or paused publisher (checked by source name against the register).
- Edition size within +10% of the flag-off edition.
- Every rule-based line carries its label ("rule-based", "inference, not reported").
- Evening process share no higher than the flag-off edition.

**Stop rule while live** (any one, flags unset for that stage at once): an edition fails to generate; a regulator decision or emergency warning is omitted that the flag-off edition would carry; restricted or paused publisher text appears; the Captain or Principal asks.

**Rollback.** Unset the stage's flags and restart the brief service. No data migration, no schema change, no new service or store. Rehearse the unset and restart once during the shadow so the first live rollback is not the first attempt. Stage 3 reverts without touching stage 2, and stage 2 without touching stage 1.

**Cost and authority.** No expenditure, no new infrastructure, no provider change, no model call added. The only flags that touch models are held.

## Questions for the reviewer
1. **Source eligibility.** The 12 sources added on 9 Dec have the same registry status as those already mapped (`registry-current.tsv`, columns 3–4). Confirm against the current restriction register.
2. **Reader honesty.** Every rule-based line is labelled, and "Australian relevance" says inference, not reported. Check that no line reads as an assessment.
3. **Regressions.** Flag-off behaviour must equal `main`. The existing tests pass; review the diffs in `captains_brief.py`, `brief_editorial.py`, `eod_assessment.py` and `brief_generator.py` for paths that run when flags are off.
4. **Limits.** Selection still rests on headline wording and source structure, not meaning. Deeper interpretation is the Understand task's job once a model is allocated. These flags make no claim to replace it.
