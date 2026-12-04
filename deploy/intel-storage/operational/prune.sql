-- Turns a database holding the whole hosted public schema into the intelligence-only operational schema.
-- Run with: psql -v keep="comma,separated,tables". Everything else in public is dropped from this SCRATCH copy only.
\set ON_ERROR_STOP on
select set_config('intel.keep', :'keep', false);
do $$
declare r record; keep text[] := string_to_array(current_setting('intel.keep'), ',');
begin
  if current_database() not like '%scratch%' and current_database() not like '%schema%' then
    raise exception 'refusing to prune %: not a scratch schema database', current_database();
  end if;
  for r in select c.relname, c.relkind from pg_class c where c.relnamespace='public'::regnamespace and c.relkind in ('r','p') and not (c.relname = any(keep)) loop
    execute format('drop table if exists public.%I cascade', r.relname);
  end loop;
  -- views that read nothing that was kept
  for r in select v.oid::regclass::text as name from pg_class v where v.relnamespace='public'::regnamespace and v.relkind in ('v','m')
           and not exists (select 1 from pg_rewrite w join pg_depend d on d.objid=w.oid join pg_class t on t.oid=d.refobjid
                           where w.ev_class=v.oid and t.relname = any(keep)) loop
    execute format('drop view if exists %s cascade', r.name);
  end loop;
  -- row level security protected a database reachable from the internet; the local one is reached only by named roles
  for r in select schemaname, tablename, policyname from pg_policies where schemaname='public' loop
    execute format('drop policy %I on public.%I', r.policyname, r.tablename);
  end loop;
  for r in select tablename from pg_tables where schemaname='public' loop
    execute format('alter table public.%I disable row level security', r.tablename);
  end loop;
end $$;
-- functions: keep the ones the intelligence code calls or a kept trigger, default or constraint needs
do $$
declare r record; n int := 1;
begin
  while n > 0 loop
    n := 0;
    for r in select p.oid::regprocedure::text as sig, p.proname, p.prokind from pg_proc p
             where p.pronamespace='public'::regnamespace
               and not exists (select 1 from pg_depend d where d.objid=p.oid and d.deptype='e')
               and p.proname not in ('bulk_update_signal_scores','count_uncorroborated_events','prune_intelligence_source_health',
                                     'external_fetch_try_increment','get_db_size_bytes')
               and not exists (select 1 from pg_trigger t where t.tgfoid=p.oid) loop
      begin
        execute format('drop %s %s', case when r.prokind='p' then 'procedure' else 'function' end, r.sig);
        n := n + 1;
      exception when dependent_objects_still_exist then null;
      end;
    end loop;
  end loop;
  for r in select t.oid::regtype::text as name from pg_type t where t.typnamespace='public'::regnamespace and t.typtype in ('e','d') loop
    begin execute format('drop type %s', r.name); exception when dependent_objects_still_exist then null; end;
  end loop;
end $$;
