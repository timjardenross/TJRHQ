-- What the shadow has copied: the source's digest per row, and a log of passes. No role but the owner reads it.
create schema intel_sync;
create table intel_sync.state (tbl text not null, k text not null, bucket text not null, d text not null, synced_at timestamptz not null default now(), primary key (tbl, k));
create index on intel_sync.state (tbl, bucket);
create table intel_sync.run (id bigint generated always as identity primary key, started_at timestamptz not null, finished_at timestamptz not null,
  upserted int not null, deleted int not null, errors jsonb not null, unsettled jsonb not null);
-- items withheld because their words are, or may be, the restricted publisher's; and one-way digests that recognise a copy of them
create table intel_sync.withheld (tbl text not null, k text not null, verdict text not null, at timestamptz not null default now(), primary key (tbl, k));
create table intel_sync.restricted_fingerprint (h text primary key);
-- the search index must follow rows the synchronisation writes with ordinary triggers off
alter table public.intelligence_events enable always trigger intel_index_event;
