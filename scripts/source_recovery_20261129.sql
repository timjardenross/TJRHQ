-- source_recovery_20261129.sql  --  NOT EXECUTED. Registry entries for lost-coverage recovery, all DISABLED (active=false).
-- Activation is the principal's approval, one source at a time, after the metadata-only release (PR 807).
-- Permissions: Prod Ops reading, 29 Nov (feed headline, summary, date, link; retention; attribution). Not legal advice.
-- Not decided: whether headlines or summaries may enter AI prompts (principal). Article pages are NOT covered.
-- Existing rss collector; no code change.
begin;
insert into intelligence_source_registry
  (source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
select v.* from (values
  ('RBA Bulletin', 'banking_payments', 2, 'https://www.rba.gov.au/publications/bulletin/', 'https://www.rba.gov.au/rss/rss-cb-bulletin.xml',
   'rss', 'AU', false, 'intermittent', 'CC BY 4.0 for RBA own material; exclude third-party material. Attribute the Reserve Bank of Australia. Feed metadata only.'),
  ('RBA Speeches', 'banking_payments', 2, 'https://www.rba.gov.au/speeches/', 'https://www.rba.gov.au/rss/rss-cb-speeches.xml',
   'rss', 'AU', false, 'intermittent', 'CC BY 4.0 for RBA own material; exclude non-RBA authored pieces. Attribute the Reserve Bank of Australia. Feed metadata only.'),
  ('RBA Statement on Monetary Policy', 'banking_payments', 3, 'https://www.rba.gov.au/publications/smp/', 'https://www.rba.gov.au/rss/rss-cb-smp.xml',
   'rss', 'AU', false, 'intermittent', 'RBA Cash Rate / Financial Data terms (sections 4-5), not CC BY: use allowed, no implied endorsement, attribute.'),
  ('CERT-EU Security Advisories', 'cybersecurity', 2, 'https://cert.europa.eu/publications/security-advisories/', 'https://cert.europa.eu/publications/security-advisories-rss',
   'rss', 'GLOBAL', false, 'intermittent', 'CC BY 4.0 unless noted: give credit, mark changes; third-party rights and identifiable persons excluded.')
) as v(source_name, category, priority_rank, url, rss_url, source_type, jurisdiction, active, content_expectation, notes)
where not exists (select 1 from intelligence_source_registry r where r.source_name = v.source_name or r.rss_url = v.rss_url);
commit;

-- Check:   select source_name, active from intelligence_source_registry where notes like '%Feed metadata only%' or source_name like 'CERT-EU%';
-- Enable one (after approval):  update intelligence_source_registry set active = true where source_name = '<name>';
-- Rollback: delete from intelligence_source_registry where active = false and source_name in
--           ('RBA Bulletin', 'RBA Speeches', 'RBA Statement on Monetary Policy', 'CERT-EU Security Advisories');
