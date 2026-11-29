-- source_recovery_20261129.sql  --  NOT EXECUTED. Registry entries for lost-coverage recovery, all DISABLED (active=false).
-- Activation is the principal's approval, one source at a time, after the metadata-only release (PR 807).
-- Permissions: Prod Ops reading, 29 Nov (feed headline, summary, date, link; retention; attribution). Not legal advice.
-- Headlines in AI processing: approved by the principal 29 Nov, subject to Prod Ops confirming the permissions apply. Article pages
-- are NOT covered. Existing rss collector; no code change.
-- Activation order, per source: (1) run this script; (2) append "<source_name>=metadata+ai" to INTELLIGENCE_METADATA_ONLY_SOURCES,
-- keeping the entries already there; (3) enable the row. An entry naming no registered source stops ALL collection, so never (2) before (1).
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('RBA Bulletin', 'banking_payments', 2, 'https://www.rba.gov.au/publications/bulletin/', 'https://www.rba.gov.au/rss/rss-cb-bulletin.xml',
   'rss', 'AU', false, 'intermittent', 'CC BY 4.0 for RBA own material; exclude third-party material. Attribute the Reserve Bank of Australia. Feed metadata only. [source_recovery_20261129]'),
  ('RBA Speeches', 'banking_payments', 2, 'https://www.rba.gov.au/speeches/', 'https://www.rba.gov.au/rss/rss-cb-speeches.xml',
   'rss', 'AU', false, 'intermittent', 'CC BY 4.0 for RBA own material; exclude non-RBA authored pieces. Attribute the Reserve Bank of Australia. Feed metadata only. [source_recovery_20261129]'),
  ('RBA Statement on Monetary Policy', 'banking_payments', 3, 'https://www.rba.gov.au/publications/smp/', 'https://www.rba.gov.au/rss/rss-cb-smp.xml',
   'rss', 'AU', false, 'intermittent', 'RBA Cash Rate / Financial Data terms (sections 4-5), not CC BY: use allowed, no implied endorsement, attribute. [source_recovery_20261129]'),
  ('CERT-EU Security Advisories', 'cybersecurity', 2, 'https://cert.europa.eu/publications/security-advisories/', 'https://cert.europa.eu/publications/security-advisories-rss',
   'rss', 'GLOBAL', false, 'intermittent', 'CC BY 4.0 unless noted: give credit, mark changes; third-party rights and identifiable persons excluded. [source_recovery_20261129]')
) as v(source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.rss_url = v.rss_url);
commit;

-- Check:   select source_name, active from intelligence_source_registry where notes like '%Feed metadata only%' or source_name like 'CERT-EU%';
-- Enable one (after approval):  update intelligence_source_registry set active = true where source_name = '<name>';
-- Rollback: disable the row first; once collected from, stop there. To remove an uncollected row, FIRST take its entry out of
-- INTELLIGENCE_METADATA_ONLY_SOURCES and restart the readers: deleting a row that is still named stops ALL collection.
-- The delete: only rows carrying this script's mark, still disabled and never collected from; a row that was there before is never matched.
--   delete from intelligence_source_registry r where position('[source_recovery_20261129]' in r.notes) > 0 and r.active = false
--     and not exists (select 1 from intelligence_events e where e.source_id = r.source_id);
