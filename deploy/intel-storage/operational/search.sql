-- Full-text retrieval that is empty until a permission basis is recorded for a source, and refuses an excluded publisher outright.
-- Nothing is indexed on the event table itself: removing the permission removes the index entries with it.
create table public.intel_search_permission (
  source_id uuid primary key references public.intelligence_source_registry(source_id) on delete cascade,
  basis text not null check (length(btrim(basis)) >= 20), recorded_at timestamptz not null default now());
create table public.intel_search_document (
  event_id uuid primary key references public.intelligence_events(event_id) on delete cascade, document tsvector not null);
create index intel_search_document_gin on public.intel_search_document using gin (document);
create index idx_ie_published_at_local on public.intelligence_events (published_at desc);
create index idx_ie_source_collected_local on public.intelligence_events (source_id, collected_at desc);

create function public.intel_excluded_source(p_source uuid) returns boolean language sql stable as $$
  select coalesce((select source_name ilike '%guardian%' or coalesce(url,'') ilike '%theguardian.com%' or coalesce(rss_url,'') ilike '%theguardian.com%'
                   from public.intelligence_source_registry where source_id = p_source), true) $$;

create function public.intel_index_event() returns trigger language plpgsql security definer set search_path = public as $$
begin
  if exists (select 1 from intel_search_permission p where p.source_id = new.source_id) and not intel_excluded_source(new.source_id)
     and coalesce(new.canonical_url,'') not ilike '%theguardian.com%' and new.raw_title not like '[withheld:%' then
    insert into intel_search_document values (new.event_id, to_tsvector('english', coalesce(new.raw_title,'') || ' ' || coalesce(new.raw_summary,'')))
    on conflict (event_id) do update set document = excluded.document;
  else
    delete from intel_search_document where event_id = new.event_id;
  end if;
  return new;
end $$;
create trigger intel_index_event after insert or update of raw_title, raw_summary, source_id, canonical_url on public.intelligence_events
  for each row execute function public.intel_index_event();

create function public.intel_apply_permission() returns trigger language plpgsql security definer set search_path = public as $$
begin
  if tg_op = 'DELETE' then
    delete from intel_search_document d using intelligence_events e where e.event_id = d.event_id and e.source_id = old.source_id;
    return old;
  end if;
  if intel_excluded_source(new.source_id) then raise exception 'this publisher is excluded from searchable retrieval'; end if;
  insert into intel_search_document
    select event_id, to_tsvector('english', coalesce(raw_title,'') || ' ' || coalesce(raw_summary,'')) from intelligence_events
    where source_id = new.source_id and coalesce(canonical_url,'') not ilike '%theguardian.com%' and raw_title not like '[withheld:%'
  on conflict (event_id) do update set document = excluded.document;
  return new;
end $$;
create trigger intel_apply_permission after insert or delete on public.intel_search_permission for each row execute function public.intel_apply_permission();

create function public.intel_search(p_query text, p_limit int default 50, p_since timestamptz default null)
returns table (event_id uuid, collected_at timestamptz, published_at timestamptz, source_name text, raw_title text, canonical_url text, rank real)
language sql stable as $$
  select e.event_id, e.collected_at, e.published_at, s.source_name, e.raw_title, e.canonical_url, ts_rank(d.document, w) as rank
  from websearch_to_tsquery('english', p_query) w
  join intel_search_document d on d.document @@ w
  join intelligence_events e using (event_id) join intelligence_source_registry s using (source_id)
  where (p_since is null or e.collected_at >= p_since)
  order by rank desc, e.collected_at desc limit least(greatest(p_limit,1),500) $$;

-- Takedowns that survive a restore: applied before any service role may connect, and again by trigger so nothing returns.
create table public.intel_deleted (event_id uuid primary key, dedup_hash text, reason text not null, deleted_at timestamptz not null default now());
create function public.intel_block_deleted() returns trigger language plpgsql security definer set search_path = public as $$
begin
  if exists (select 1 from intel_deleted d where d.event_id = new.event_id or (d.dedup_hash is not null and d.dedup_hash = new.dedup_hash)) then
    return null;           -- silently not stored: the collector sees nothing inserted
  end if;
  return new;
end $$;
create trigger intel_block_deleted before insert on public.intelligence_events for each row execute function public.intel_block_deleted();
alter table public.intelligence_events enable always trigger intel_block_deleted;   -- also during a bulk load or restore

revoke all on function public.intel_search(text,int,timestamptz) from public;
grant execute on function public.intel_search(text,int,timestamptz) to intel_app, intel_read;
grant execute on function public.intel_excluded_source(uuid) to intel_app, intel_read;
grant select on public.intel_search_permission, public.intel_search_document, public.intel_deleted to intel_app, intel_read;
