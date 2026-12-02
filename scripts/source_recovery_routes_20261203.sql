-- source_recovery_routes_20261203.sql  --  NOT EXECUTED. Five registry entries, all DISABLED (active=false).
-- New permitted collection routes found 3 Dec 2026 (alternative-route-first). Evidence: /root/work/source-recovery/routes.md.
-- Principal approval is required, one source at a time. Each route was read under the name TJRHQ-intel/1.0: robots.txt first (own name and the
-- 19 AI-agent groups), one request, no redirect followed.
--   Live Traffic NSW x3  api   (new parser intelligence/ingestion/livetraffic_hazards.py; robots.txt checked on every run by the collector)
--                              Licence: Creative Commons Attribution (Transport for NSW), opendata.transport.nsw.gov.au/dataset/live-traffic-hazards.
--                              No metadata restriction is needed; attribute Transport for NSW. Do NOT name these in INTELLIGENCE_METADATA_ONLY_SOURCES.
--   ACMA Media Releases scrape (ScrapeAdapter access-checked listing path; title, date, link only). Licence CC BY 4.0, attribute the ACMA.
--                              Do NOT name it in INTELLIGENCE_METADATA_ONLY_SOURCES.
--   NTPFES Newsroom    rss    Official feed, advertised on pfes.nt.gov.au/newsroom/rss-feeds; robots.txt allows. The site's copyright notice reserves
--                              rights ("non-commercial purposes" only without written consent), so reuse is UNCLEAR: headline mode only.
--                              Activation order for this one row: (1) run this script; (2) append "NTPFES Newsroom=metadata+ai" to
--                              INTELLIGENCE_METADATA_ONLY_SOURCES, keeping existing entries; (3) enable the row. An entry naming no registered
--                              source stops ALL collection, so never (2) before (1).
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, rss_url, api_endpoint, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('Live Traffic NSW Incidents', 'transport', 2, 'https://www.livetraffic.com/', null, 'https://www.livetraffic.com/traffic/hazards/incident.json',
   'api', 'AU', false, 'continuous', 'Transport for NSW, CC BY: attribute Transport for NSW. Unplanned, not-ended hazards only (crashes, breakdowns, weather, closures). [source_recovery_routes_20261203]'),
  ('Live Traffic NSW Floods', 'transport', 2, 'https://www.livetraffic.com/', null, 'https://www.livetraffic.com/traffic/hazards/flood.json',
   'api', 'AU', false, 'intermittent', 'Transport for NSW, CC BY: attribute Transport for NSW. Current flood road closures only. [source_recovery_routes_20261203]'),
  ('Live Traffic NSW Fires', 'transport', 2, 'https://www.livetraffic.com/', null, 'https://www.livetraffic.com/traffic/hazards/fire.json',
   'api', 'AU', false, 'intermittent', 'Transport for NSW, CC BY: attribute Transport for NSW. Current fire-related road hazards only; an empty feed is normal. [source_recovery_routes_20261203]'),
  ('ACMA Media Releases', 'regulatory', 3, 'https://www.acma.gov.au/media-releases', null, null,
   'scrape', 'AU', false, 'intermittent', 'CC BY 4.0, attribute the Australian Communications and Media Authority. Title, date, link only. Telco outage and Triple Zero enforcement context, not real-time detection. [source_recovery_routes_20261203]'),
  ('NTPFES Newsroom', 'emergency_management', 3, 'https://pfes.nt.gov.au/newsroom', 'https://pfes.nt.gov.au/news.rss', null,
   'rss', 'AU', false, 'continuous', 'NT Police, Fire and Emergency Services media releases. Copyright reserved (non-commercial use otherwise needs written consent): headline mode only, attribute NTPFES. Not an alert feed. [source_recovery_routes_20261203]')
) as v(source_name, category, priority_rank, url, rss_url, api_endpoint, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.url = v.url
                  or r.api_endpoint = v.api_endpoint or r.rss_url = v.rss_url);
commit;

-- Check:   select source_name, active from intelligence_source_registry where notes like '%source_recovery_routes_20261203%';
-- Enable one (after approval):  update intelligence_source_registry set active = true where source_name = '<name>';
-- Rollback: if a row was ever named in INTELLIGENCE_METADATA_ONLY_SOURCES, take that entry out first and restart the readers. Delete only rows
-- carrying this script's mark, still disabled and never collected from; a row that was there before is never matched.
--   delete from intelligence_source_registry r where position('[source_recovery_routes_20261203]' in r.notes) > 0 and r.active = false
--     and not exists (select 1 from intelligence_events e where e.source_id = r.source_id);
