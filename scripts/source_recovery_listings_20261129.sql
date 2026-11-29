-- source_recovery_listings_20261129.sql  --  NOT EXECUTED. Three entries, DISABLED (active=false).
-- Licences per 28 Nov research (RBA, ABS, AIHW: CC BY 4.0, third-party material excluded). Prod Ops confirmation and the principal's
-- release approval still required. ABS and AIHW need the listing parsers on this branch; the RBA feed needs no code.
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('RBA Financial Stability Review', 'banking_payments', 2, 'https://www.rba.gov.au/publications/fsr/', 'https://www.rba.gov.au/rss/rss-cb-fsr.xml',
   'rss', 'AU', false, 'intermittent', 'CC BY 4.0 for RBA own material. Attribute the Reserve Bank of Australia. [source_recovery_listings_20261129]'),
  ('ABS Latest Releases', 'regulatory', 4, 'https://www.abs.gov.au/release-calendar/latest-releases', null,
   'scrape', 'AU', false, 'continuous', 'CC BY 4.0. Attribute the Australian Bureau of Statistics. Title, date, link only. [source_recovery_listings_20261129]'),
  ('AIHW News', 'regulatory', 4, 'https://www.aihw.gov.au/news-media/news', null,
   'scrape', 'AU', false, 'intermittent', 'CC BY 4.0. Attribute the Australian Institute of Health and Welfare. Title, date, link only. [source_recovery_listings_20261129]')
) as v(source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.url = v.url);
commit;

-- Rollback: only rows carrying this script's mark, still disabled or switched off again, and never collected from.
--   delete from intelligence_source_registry r where position('[source_recovery_listings_20261129]' in r.notes) > 0 and r.active = false
--     and not exists (select 1 from intelligence_events e where e.source_id = r.source_id);
