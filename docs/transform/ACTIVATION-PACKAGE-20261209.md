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
| 2 | `EDITION_SIGNIFICANCE_V1` | Significance-led edition across world, strategic and intellectual layers; 43 mapped sources; Australian-dependency criterion; per-domain coverage-gap line | None |
| 2 | `EDITION_PUBLISHED_WINDOW_V1` | "New" means published in the window; undated items are labelled, not assumed | None |
| 2 | `BRIEF_READER_EDITORIAL_V1` | Reader form: process wording removed; Australian relevance line | None |
| 2 | `BRIEF_RELATED_HISTORY_V1` | One line of history when a development builds on an item already delivered | None |
| 2 | `BRIEF_INDICATOR_LEDGER_V1` | Indicators from standing judgements carried and scored; outcomes recorded through the CLI | None |
| 3 | `BRIEF_EVENING_REVISIT_V1` | Evening revisits the morning across all domains | None |
| 3 | `EVENING_PUBLICATION_STATE_V1` | Evening drops items the confirmed morning already carried, unless they changed | None |
| Hold | `EOD_NARRATIVE_V1` | Evening narrative through the existing narrative route | **Yes**, so it waits on model allocation |
| Hold | `BRIEF_PUBLICATION_SELECTION_V2` | ORI morning selection from the persisted store (LOG-011) | None. Not the delivered edition; the Captain decides the flag |

## Controlled activation (proposed; each stage needs Principal approval)
1. **Assure.** Independent review of this branch (Codex, or the temporary pathway, which is not Codex approval). Merge with the flags still off.
2. **Shadow.** Before each stage, run three days side by side: Prod Ops runs `tools/intelligence/replay_briefs.py` each morning on the previous day's data, with the stage's flags on. Transform reviews the counts. Delivery is unchanged.
3. **Activate one stage at a time** in the brief service environment (Prod Ops), outside 06:00–07:30 and 17:00–18:30 Melbourne.
4. **Stop rule.** Unset the stage's flags at once if any of these happens:
   - an edition fails to generate;
   - a delivered edition omits an item the flag-off edition would have carried as a regulator decision or emergency warning;
   - text from a restricted or paused publisher appears.

## Questions for the reviewer
1. **Source eligibility.** The 12 sources added on 9 Dec have the same registry status as those already mapped (`registry-current.tsv`, columns 3–4). Confirm against the current restriction register.
2. **Reader honesty.** Every rule-based line is labelled, and "Australian relevance" says inference, not reported. Check that no line reads as an assessment.
3. **Regressions.** Flag-off behaviour must equal `main`. The existing tests pass; review the diffs in `captains_brief.py`, `brief_editorial.py`, `eod_assessment.py` and `brief_generator.py` for paths that run when flags are off.
4. **Limits.** Selection still rests on headline wording and source structure, not meaning. Deeper interpretation is the Understand task's job once a model is allocated. These flags make no claim to replace it.
