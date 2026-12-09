-- 0261_downdetector_rule_learned_threshold_source.sql
--
-- 8 Dec 2026 (Principal: minimum viable AI estate). downdetector_thresholds.py now derives each learned
-- threshold with a deterministic rule instead of an LLM call. Its rows are recorded as 'rule_learned', so no
-- row claims an LLM produced it. Additive only: every existing value stays legal and no row is changed.
-- Apply BEFORE deploying the code that writes 'rule_learned'.
-- Rollback (only once no row holds 'rule_learned'): re-create the check with the four 0121 values.

begin;

alter table public.downdetector_learned_thresholds
  drop constraint if exists downdetector_learned_thresholds_threshold_source_check;

alter table public.downdetector_learned_thresholds
  add constraint downdetector_learned_thresholds_threshold_source_check check (threshold_source in (
    'bootstrap_default_insufficient_history',
    'bootstrap_default_llm_unavailable',
    'bootstrap_default_after_llm_reject',
    'llm_learned',
    'rule_learned'
  ));

commit;
