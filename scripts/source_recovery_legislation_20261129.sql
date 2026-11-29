-- source_recovery_legislation_20261129.sql  --  NOT EXECUTED. One registry entry, DISABLED (active=false).
-- Prod Ops, 29 Nov: CC BY 4.0 (not the Coat of Arms); attribute with the Register's wording and link the page.
-- Rate: Prod Ops accepts at least 10 s between requests (relayed by accel, 29 Nov); the collector makes one request per run.
-- Principal approval required.
-- The collector adds the date and sector query on each run (intelligence/ingestion/api_adapter.py).
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, api_endpoint, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('Federal Register of Legislation', 'regulatory', 2, 'https://www.legislation.gov.au/', 'https://api.prod.legislation.gov.au/v1/versions',
   'api', 'AU', false, 'intermittent', 'CC BY 4.0; attribute the Federal Register of Legislation and link the title page. Sector-filtered versions only. [source_recovery_legislation_20261129]')
) as v(source_name, category, priority_rank, url, api_endpoint, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.api_endpoint = v.api_endpoint);
commit;

-- Rollback: if the source was ever named in INTELLIGENCE_METADATA_ONLY_SOURCES, take that entry out first. Delete only rows carrying this script's mark, still disabled and never collected from; a row that was there before is never matched.
--   delete from intelligence_source_registry r where position('[source_recovery_legislation_20261129]' in r.notes) > 0 and r.active = false
--     and not exists (select 1 from intelligence_events e where e.source_id = r.source_id);
