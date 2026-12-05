-- Where the store mentions the excluded publisher, by table and column. "publisher_specific" must be zero everywhere except the
-- address kept on identity stubs; "word_any" also counts the ordinary English word in other publishers' own text.
-- jsonb_each_text yields columns named key and value.
select format($q$select %L as table_name, k.key as column_name,
  count(*) filter (where k.value ~* '(theguardian\.com|guardian australia|the guardian)') as publisher_specific, count(*) as word_any
  from public.%I x, lateral jsonb_each_text(to_jsonb(x)) k where k.value ~* '(\mguardian\M|theguardian\.com)' group by k.key order by k.key$q$,
  tablename, tablename) from pg_tables where schemaname = 'public' order by tablename \gexec
select 'stubs' as check_name, count(*) as rows, count(*) filter (where raw_summary is not null or enriched_summary is not null or analysis_summary is not null) as stubs_with_text,
  count(*) filter (where not suppressed) as stubs_not_suppressed from public.intelligence_events where raw_title = '[withheld: restricted publisher]';
