-- Local intelligence-notes interface (6 Dec 2026, Stream 1). Run after schema.sql in the local store, as the owner.
-- The only way the local store exposes intelligence_notes: the eligible view. The base table is not granted to the REST roles.
-- The predicate is generated from note_eligibility.py (ELIGIBLE_SQL); change it there and regenerate, never here alone.
-- Writes through the view are checked by WITH CHECK OPTION: a row that is not eligible cannot be inserted or moved out of the view.
-- Personal and non-eligible notes are never copied here (migrate.py applies the same predicate to its projection).
-- Undo: drop the view, then restore the base-table grants that roles.sql gave the two REST roles (all tables, per role).

begin;

create or replace view public.intelligence_notes_eligible with (security_barrier = true) as
  select *
    from public.intelligence_notes
   where classification in ('research', 'reference', 'mission', 'decision') and source is not null and lower(source) not in ('personal', 'health', 'capacity') and source_url is null and coalesce(lower(metadata->>'source_channel'), '') not in ('personal', 'health', 'capacity') and (classification in ('research', 'reference') or (metadata->>'captured_item_id' is not null and metadata->>'source_channel' is not null and metadata->>'promotion_reason' is not null)) and not exists (select 1 from unnest(tags) as u(tag) where lower(u.tag) in ('personal', 'health', 'body', 'capacity', 'restricted', 'publisher', 'syndicated', 'reproduced')) and not (coalesce(title, '') || ' ' || coalesce(raw_content, '') || ' ' || coalesce(triage_summary, '') ~* '(^|[^a-z])(health|medical|medication|medications|diagnosis|symptom|symptoms|injury|physio|physiotherapy|doctor|sleep|weight|mood|therapy|therapist|burnout|capacity|recovery pulse|family|birthday|personal|private|partner|guardian)([^a-z]|\Z)')
  with check option;

revoke all on public.intelligence_notes from intel_app, intel_read;
grant select, insert, update on public.intelligence_notes_eligible to intel_app;
grant select on public.intelligence_notes_eligible to intel_read;

commit;
