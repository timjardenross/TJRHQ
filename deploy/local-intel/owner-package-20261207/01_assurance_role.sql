-- Step 01 (owner, host-root peer route). Creates the restricted assurance DB role. NOLOGIN, no password, no table privileges.
-- Mirrors identity_roles.sql conventions (nologin, noinherit, no superuser/createdb/createrole/replication/bypassrls) and
-- makes it a member of authenticator so PostgREST can switch to it with a signed token (same mechanism as intel_g_* roles).
\set ON_ERROR_STOP on
begin;
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'intel_g_assurance') then
    create role intel_g_assurance nologin;
  end if;
end $$;
alter role intel_g_assurance nologin noinherit nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
grant intel_g_assurance to authenticator;
-- Pre-existing privileges must be empty before the views are granted (checked again in step 04).
revoke all on all tables in schema public from intel_g_assurance;
revoke all on all sequences in schema public from intel_g_assurance;
revoke all on all functions in schema public from intel_g_assurance, public;
revoke create on schema public from intel_g_assurance;
commit;
-- Verification (zero rows expected):
select rolname from pg_roles where rolname = 'intel_g_assurance' and (rolcanlogin or rolsuper or rolcreaterole or rolcreatedb or rolbypassrls or rolinherit);
