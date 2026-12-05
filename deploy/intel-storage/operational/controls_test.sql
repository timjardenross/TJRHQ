-- Controls of the local store. Runs in one transaction on any loaded or empty copy and rolls everything back. SYNTHETIC rows only.
-- Each line prints "name|t" when the control holds.
\set ON_ERROR_STOP on
begin;
insert into intelligence_source_registry (source_id, source_name, source_type, category, url, priority_rank, jurisdiction)
  values ('11111111-1111-1111-1111-111111111111', 'Synthetic Permitted Wire', 'rss', 'media', 'https://wire.example/', 2, 'AU'),
         ('22222222-2222-2222-2222-222222222222', 'Synthetic Unreviewed Wire', 'rss', 'media', 'https://other.example/', 2, 'AU'),
         ('33333333-3333-3333-3333-333333333333', 'Guardian Australia (synthetic)', 'rss', 'media', 'https://www.theguardian.com/au', 2, 'AU');
insert into intelligence_events (event_id, source_id, raw_title, raw_summary, canonical_url, dedup_hash)
  values ('aaaaaaaa-0000-0000-0000-000000000001', '11111111-1111-1111-1111-111111111111', 'Zyxqv payments outage', 'synthetic', 'https://wire.example/1', 'syn-1'),
         ('aaaaaaaa-0000-0000-0000-000000000002', '22222222-2222-2222-2222-222222222222', 'Zyxqv telecom outage', 'synthetic', 'https://other.example/2', 'syn-2'),
         ('aaaaaaaa-0000-0000-0000-000000000003', '33333333-3333-3333-3333-333333333333', 'Zyxqv restricted outage', 'synthetic', 'https://www.theguardian.com/x', 'syn-3');
select 'nothing searchable before a permission is recorded', count(*) = 0 from intel_search('Zyxqv');
insert into intel_search_permission values ('11111111-1111-1111-1111-111111111111', 'synthetic basis recorded for this test only');
select 'only the permitted source is searchable', count(*) = 1 and bool_and(source_name = 'Synthetic Permitted Wire') from intel_search('Zyxqv');
insert into intelligence_events (event_id, source_id, raw_title, canonical_url, dedup_hash)
  values ('aaaaaaaa-0000-0000-0000-000000000004', '11111111-1111-1111-1111-111111111111', 'Zyxqv second report', 'https://wire.example/4', 'syn-4');
select 'a new event of a permitted source is indexed', count(*) = 2 from intel_search('Zyxqv');
savepoint s;
\set ON_ERROR_STOP off
insert into intel_search_permission values ('33333333-3333-3333-3333-333333333333', 'a basis someone tries to record for it anyway');
\set ON_ERROR_STOP on
rollback to savepoint s;
select 'an excluded publisher cannot be permitted', not exists (select 1 from intel_search_permission where source_id = '33333333-3333-3333-3333-333333333333');
delete from intel_search_permission where source_id = '11111111-1111-1111-1111-111111111111';
select 'removing the permission removes the index entries', count(*) = 0 from intel_search('Zyxqv');
insert into intel_deleted (event_id, dedup_hash, reason) values ('aaaaaaaa-0000-0000-0000-000000000001', 'syn-1', 'synthetic takedown');
delete from intelligence_events where event_id = 'aaaaaaaa-0000-0000-0000-000000000001';
insert into intelligence_events (event_id, source_id, raw_title, dedup_hash)
  values ('aaaaaaaa-0000-0000-0000-000000000001', '11111111-1111-1111-1111-111111111111', 'again', 'syn-1');
select 'a deleted record does not come back', not exists (select 1 from intelligence_events where dedup_hash = 'syn-1');
set local session_replication_role = replica;
insert into intelligence_events (event_id, source_id, raw_title, dedup_hash)
  values ('aaaaaaaa-0000-0000-0000-000000000009', '11111111-1111-1111-1111-111111111111', 'bulk path', 'syn-1');
select 'nor through a bulk load', not exists (select 1 from intelligence_events where dedup_hash = 'syn-1');
set local session_replication_role = origin;
set local role intel_read;
select 'the read role can read', count(*) > 0 from intelligence_events;
savepoint r;
\set ON_ERROR_STOP off
update intelligence_events set actioned = true where dedup_hash = 'syn-2';
\set ON_ERROR_STOP on
rollback to savepoint r;
select 'the read role cannot write', not has_table_privilege('intelligence_events', 'insert,update,delete');
reset role;
set local role intel_anon;
select 'an anonymous request can read nothing', not has_table_privilege('intelligence_events', 'select') and not has_function_privilege('intel_search(text,int,timestamptz)', 'execute');
reset role;
rollback;
