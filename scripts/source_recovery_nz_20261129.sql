-- source_recovery_nz_20261129.sql  --  NOT EXECUTED. Two New Zealand hazard feeds, DISABLED (active=false).
-- Licence: MetService CAP states CC BY 4.0 inside the feed (checked 29 Nov); GeoNet policy CC BY 3.0 NZ (28 Nov research).
-- Prod Ops confirmation and the principal's release approval still required. Existing rss collector; no code change.
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('MetService NZ CAP Warnings', 'emergency_management', 4, 'https://www.metservice.com', 'https://alerts.metservice.com/cap/rss',
   'rss', 'APAC', false, 'intermittent', 'CC BY 4.0, attribute Meteorological Service of New Zealand. Feed metadata only. [source_recovery_nz_20261129]'),
  ('GeoNet NZ Quake CAP', 'emergency_management', 4, 'https://www.geonet.org.nz', 'https://api.geonet.org.nz/cap/1.2/GPA1.0/feed/atom1.0/quake',
   'rss', 'APAC', false, 'intermittent', 'CC BY 3.0 NZ, attribute GeoNet. Feed metadata only. api.geonet.org.nz/news is robots-barred. [source_recovery_nz_20261129]')
) as v(source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.rss_url = v.rss_url);
commit;

-- Rollback: only rows carrying this script's mark, still disabled or switched off again, and never collected from.
--   delete from intelligence_source_registry r where position('[source_recovery_nz_20261129]' in r.notes) > 0 and r.active = false
--     and not exists (select 1 from intelligence_events e where e.source_id = r.source_id);
