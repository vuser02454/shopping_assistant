-- Minimal stand-in for Supabase's auth schema, roles and default grants, so the migration and its
-- RLS rules can be tested on plain PostgreSQL. Mirrors the columns/functions the migration uses.
-- NOT for production: on Supabase these already exist.

do $$ begin
  if not exists (select from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;

create schema if not exists auth;
grant usage on schema auth to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;

create table if not exists auth.users (
  id                    uuid primary key default gen_random_uuid(),
  email                 text unique,
  phone                 text,
  encrypted_password    text,
  email_confirmed_at    timestamptz,
  phone_confirmed_at    timestamptz,
  confirmation_sent_at  timestamptz,
  recovery_sent_at      timestamptz,
  last_sign_in_at       timestamptz,
  raw_user_meta_data    jsonb default '{}'::jsonb,
  created_at            timestamptz default now(),
  updated_at            timestamptz default now()
);

-- Supabase reads the caller from the request's JWT claims.
create or replace function auth.uid() returns uuid language sql stable as $$
  select nullif(coalesce(current_setting('request.jwt.claim.sub', true),
                         (current_setting('request.jwt.claims', true)::jsonb ->> 'sub')), '')::uuid
$$;
create or replace function auth.role() returns text language sql stable as $$
  select coalesce(current_setting('request.jwt.claim.role', true),
                  (current_setting('request.jwt.claims', true)::jsonb ->> 'role'))
$$;
grant execute on function auth.uid(), auth.role() to anon, authenticated, service_role;

-- Supabase's default: new public tables are fully granted to the API roles (RLS is what protects them).
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;
alter default privileges in schema public grant execute on functions to anon, authenticated, service_role;
