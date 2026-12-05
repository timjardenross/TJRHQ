-- Stand-ins for what the hosted platform provides, so a schema or data dump loads on a plain server.
create role anon nologin; create role authenticated nologin; create role service_role nologin; create role supabase_admin nologin;
create role xo_bot nologin; create role telegram_engineer_ro nologin; create role supabase_auth_admin nologin; create role dashboard_user nologin;
create schema extensions; create extension "uuid-ossp" with schema extensions; create extension pgcrypto with schema extensions; create extension vector;
create schema auth;
create function auth.uid() returns uuid language sql stable as 'select null::uuid';
create function auth.role() returns text language sql stable as 'select null::text';
create function auth.jwt() returns jsonb language sql stable as 'select ''{}''::jsonb';
create table auth.users(id uuid primary key, email text);
