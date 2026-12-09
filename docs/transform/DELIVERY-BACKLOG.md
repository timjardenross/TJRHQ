# PDB Transform delivery backlog

One backlog, governed by `docs/commissioning/pdb-transform/` (v1.0; Notion is authoritative). Working record, not a product
specification. Completed work is not restarted. Updated 7 Dec 2026 (increment 3).

## Done (branch `claude/transform-reconstruction-20261207`, local, flags off)
| Item | Evidence |
|---|---|
| Reconstruction harness (approximate replay, counts-only output) | `tools/intelligence/reconstruct_editions.py`, 61be19e38 |
| Delivery-record join (brief_date = morning_cycle_id) | `tests/test_confirmed_cycles_schema.py`, 61be19e38 |
| Cross-cycle revisions (consequential update no longer lost) | `tests/test_publication_window_e2e.py`, 61be19e38 |
| Failure classes separated: LOG-011 ORI starvation, LOG-012 delivered-edition rules, LOG-013 coverage | `docs/intelligence-missed-incident-log.md` |
| Story consolidation (duplicate, corroboration, new evidence, escalation, contradiction, related-distinct) in the delivered edition's regulation path, significance-led ordering | `intelligence/brief/story_consolidation.py`, `EDITION_CONSOLIDATION_V1` (off) |
| Significance-led edition across world, strategic and intellectual layers: other eligible stored material (31 mapped sources) assessed beside regulator releases and incidents abroad on stated criteria; order by significance, not category; standing judgements, investigation assessments and requirements attached and labelled apart from rule-based lines; connections, competing explanations, implications and forward horizons from the register | `intelligence/brief/significance_edition.py`, `config/edition_domains.json`, `EDITION_SIGNIFICANCE_V1` (off); reader renderer `brief_editorial` integrates it into existing sections |
| Breadth from collected official sources (Fed, ECB, BIS, FSB, OFSI, US export controls, ABS, CISA KEV, NCSC UK, Microsoft exploited vulnerabilities; previously all suppressed) and an Australian-dependency criterion for developments abroad (headline names a dependency in `config/dependency_knowledge.json`; generic terms excluded; labelled rule-based inference; reader line "Australian relevance"). Replay 2-6 Dec (integrated): world items in delivered editions 5 -> 10, 5 relevance lines (evenings 4-6 Dec), size +3%; Gulf tanker reference case now surfaces. 9 Dec. | ea105bf11 + reader commit, `EDITION_SIGNIFICANCE_V1` (off) |

## Priorities, re-ordered against the commissioning pack
The pack moves the boundary of the product from Australian incidents to world, strategic and intellectual intelligence
(doctrine; product specification; both reference synopses). The largest gap against the acceptance framework is therefore
**breadth, significance and intellectual value**, not further incident-selection tuning.

1. **Acceptance baseline (T1/T3).** Seven-day reconstruction, 14 editions (morning and evening), as-of cutoff, scored on the ten
   dimensions with the hard fail gates; known-miss regressions LOG-001..013. Needs the store read path (Prod Ops) for days outside
   the local snapshot. Score before any numerical target.
2. **Breadth from existing collection (T2).** First cut done in increment 3 (rule-based criteria; see comparison). Next: criteria calibration against Captain review. The store already holds some non-incident material (snapshot 30 Nov-6 Dec, 81 sources:
   AI research news, economics and security preprints, UK government departments, WTO, open data, energy-market and grid
   commentary) that the edition's materiality rule files as "other" (LOG-012). Mainstream economics and geopolitics coverage is
   thin and largely paused (LOG-013). Give the morning edition a significance-led world and
   strategic layer from that stored material, through the existing edition path, before asking for any new source.
3. **Intellectual layer (T2).** Increment 3 ranks research and ideas sources inside the one list; no reference library of concepts exists in the repo (none to reuse), so "one idea per edition" still needs an approved public reference set. Reuse the existing registers and reference sets for one idea per edition linked to the day's
   developments (benchmark: leverage points; requisite variety). No new provider; public, openly licensed references only.
4. **Continuity and anticipation (T2).** Persistent investigations and forward indicators from `config/intelligence_requirements.json`
   and the investigation register; evolving assessments in the evening edition; resolvable forecasts recorded for calibration.
5. **Incident-path materiality (LOG-012).** Official emergency warnings classified non-material; regulation limit and ordering
   (done behind the flag); evening path parity.
6. **Cumulative exposure in editions.** `intelligence/analysis/exposure_rules.py` (measure-aware, no summed totals) as one
   capability inside the strategic layer, not a standing section.
7. **ORI selection (LOG-011).** Keep corrected; not a second publication authority. Flag decision Captain, execution Prod Ops.

## Dependencies
- Store read path for reconstruction beyond the snapshot: Prod Ops.
- Full original reference editions: outstanding source recovery (synopses govern direction meanwhile).
- Codex: assurance of 61be19e38 and of increment 2; acceptance framework shared through the mailbox.
