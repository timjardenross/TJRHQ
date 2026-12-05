-- Local access boundary. Nothing here can read hosted data: these roles exist only in the local store.
--   intel_app      the platform's intelligence writers and readers
--   intel_read     research and reporting; cannot write
--   authenticator  the login the REST layer uses; it may only become one of the two above (the token names which)
-- anon gets nothing: a request without a signed token is refused.
create role intel_app nologin; create role intel_read nologin; create role intel_anon nologin;
create role authenticator login noinherit; grant intel_app, intel_read, intel_anon to authenticator;
revoke all on schema public from public; grant usage on schema public to intel_app, intel_read, intel_anon;
grant usage on schema extensions to intel_app, intel_read;
grant select, insert, update, delete on all tables in schema public to intel_app;
grant usage, select, update on all sequences in schema public to intel_app;
grant select on all tables in schema public to intel_read;
revoke execute on all functions in schema public from public;
grant execute on function public.count_uncorroborated_events(timestamptz) to intel_app, intel_read;
grant execute on function public.get_db_size_bytes() to intel_app, intel_read;
grant execute on function public.bulk_update_signal_scores(jsonb) to intel_app;
grant execute on function public.external_fetch_try_increment(text, date, date, integer) to intel_app;
grant execute on function public.prune_intelligence_source_health() to intel_app;
