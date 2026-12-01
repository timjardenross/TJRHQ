# PDB handover: AI-led intelligence with active research and deterministic evidence protection

Status: discovery concluded. No production change made. No validators or further scoring implemented. Outputs preserved in this folder (uncommitted).

## Decision

Move the morning PDB toward AI-led judgement, with active research and deterministic evidence protection. The evidence on this pack supports it. It has not been proven on live production traffic.

## Evidence for the decision

| Comparison | Result |
|---|---|
| Production approach (emulated: disposition gate + legacy layout) | Judge mean 1.00. Gate classed all 40 collected items REFERENCE. No judgements, posture UNKNOWN. |
| Deterministic PIR tagging, pool only / pool + research | 1.00 / 1.00. Rendering with no judgement gains nothing from research. |
| AI-led hybrid, pool + research | 4.92 |
| AI-first, pool + research | 4.92 (no dedupe, longer) |
| AI-led hybrid, pool only | 3.92 |

Attribution on equivalent inputs:
- Research, AI-led held constant: about +1.0.
- AI-led judgement, research held constant: about +3.9.

Caveats: one window (18–24 Nov), one model (gemini-2.5-flash), one judge run, the judge is a model not a human, top scores hit the ceiling and cannot separate the two AI arms.

## Reusable capabilities (files in this folder)

| Capability | Where | Reuse |
|---|---|---|
| As-of evidence pack with exclusion log | `evidence/evidence_pack_v1.json`, `evidence_pack_v2.json` | Freeze inputs per cut date; record every exclusion (post-cut, embargoed, undated, social reposts). |
| Source-type tagging | `source_type` field in pack | primary, primary_report, primary_regulator, operator, news, secondary, aggregator, status_feed. Basis for confidence rules. |
| Maintenance filter | applied to v2 (22 rows removed) | Drop overseas carrier and vendor scheduled-work notices. |
| Weekly collection-volume table | `evidence/trend_table.md` | Basis for any trend claim. It measures collection volume, not incident frequency, so trend words need a table reference. |
| PIR framework text | `code/lib.py` (`PIR_TEXT`) | Full set A1–A8, B1–B6, X1 from `config/intelligence_requirements.json`. |
| AI-led brief spec | `code/spec.py` (`SPEC_C`) | Output sections, citation rule, confidence labels, set-aside list. |
| Gemini call wrapper | held out (see note) | Was `code/lib.py` (`call`). Removed from this PR because it calls a provider directly and the privacy-egress test rejects that outside `core.llm.provider_chain`. Re-land only after routing through that chain. Set a thinking budget, or output truncates. |
| Deterministic baseline renderer | held out (see note) | Was `code/lib.py` (`deterministic_brief`). Comparison baseline only, not a product. Outputs are in `briefs/D1_*` and `D2_*`. |
| Blind judge harness | `judging/blind_key_set1.json`, `judge_set1_raw.json` | Randomised labels. Keep the key separate from the judge call. |
| Production emulation | `briefs/armA_brief.md` | Diagnostic only. Harness script `run_arms.py` held out for the same reason. |

Note: `code/spec.py` (brief specification) is kept. The two scripts that called the provider directly are held out of this PR. Outputs and inputs are preserved.

## Recommended operating approach

Deterministic (keep and enforce):
- Collection, dedupe, as-of cut, source-type tagging, exclusion log.
- Every cited ID must exist in the pack.
- Maintenance notices excluded unless they touch Australian essential services.
- Trend-volume table supplied with the evidence.

AI-led (the judgement layer):
- Significance, PIR mapping, synthesis, confidence, cross-sector links, forward items from dated evidence only.

Active research:
- Targeted searches per PIR gap, followed by primary-source reads. Research only helps when a judgement layer uses it.

Operating rules, enforced by the reviewer until any tooling is approved:
- HIGH confidence needs two independent primary items. One primary plus one news item is MODERATE. A single secondary or aggregator item is LOW.
- Trend language needs a trend-table reference.
- Name the PIR and decision for each judgement.
- Length 900–1,200 words. Not yet achieved (the second-generation draft is about 2,300).

## Known gaps and limits

- Production state unverified. Flags (BRIEF_MORNING_PDB_V1 and others) are defaults in repo, not live settings. Prod Ops checks are written up in `pdb_gen2_and_attribution.md` section 4. No Prod Ops agent was reachable from this session, so they were not run.
- Pack items are 300-character snippets. Two figures in AI briefs ($US83 IPO price, 34% opening gain) could not be traced to stored text.
- An unsupported entity ("Vercel") appeared in one AI brief.
- Sources not read in full: ATSE report (Fortinet-sponsored, independently peer-reviewed per release), APRA System Risk Outlook (publication day not captured), CISC Annual Risk Review (date unverified), the ASD 17 Nov alert text (only a secondary summary was read for the 48-hour exploitation claim).
- Sentence-level figure checks were weaker than they looked; the first numeric check missed two unsupported figures.
- Few post-24 Nov national-resilience items were available in the index.

## Next actions for PDB owner (not started)

1. Route the four read-only Prod Ops checks.
2. Decide whether to keep the 900–1,200 word limit and how to enforce it.
3. Blind human scoring of AI-led output against the current product, using the preserved judging key.
4. Read the primary sources listed above in full before relying on them.
