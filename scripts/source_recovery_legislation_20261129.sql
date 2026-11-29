-- source_recovery_legislation_20261129.sql  --  NOT EXECUTED. One registry entry, DISABLED (active=false).
-- Prod Ops, 29 Nov: CC BY 4.0 (not the Coat of Arms); attribute with the Register's wording and link the page.
-- ACTIVATION HELD (Prod Ops): the API's rate and developer terms are not read. Principal approval also required.
-- The collector adds the date and sector query on each run (intelligence/ingestion/api_adapter.py).
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, api_endpoint, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('Federal Register of Legislation', 'regulatory', 2, 'https://www.legislation.gov.au/', 'https://api.prod.legislation.gov.au/v1/versions',
   'api', 'AU', false, 'intermittent', 'CC BY 4.0; attribute the Federal Register of Legislation and link the title page. Sector-filtered versions only. Rate terms unread: hold.')
) as v(source_name, category, priority_rank, url, api_endpoint, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.api_endpoint = v.api_endpoint);
commit;

-- Rollback: delete from intelligence_source_registry where active = false and source_name = 'Federal Register of Legislation';
