-- ============================================================================================
-- ShopWise AI · Supabase accounts, privacy, verification state and account history
--
-- Run AFTER the ShopWise tables exist in this database (`make migrate` with DATABASE_URL pointing
-- at the Supabase Postgres). Idempotent where practical; never deletes existing data.
--
-- Identity model
--   * Supabase Auth (auth.users) owns credentials, sessions, email/phone verification. Nothing here
--     stores passwords, tokens or OTPs.
--   * public.profiles is 1:1 with auth.users (id = auth.users.id). Verification fields are
--     mirrored FROM auth.users by triggers and cannot be written by customers.
--   * Existing ShopWise data stays keyed by customers.id. A signed-in customer is linked through
--     customers.auth_user_id, so guest/demo customers keep working unchanged.
--
-- Security model
--   * RLS on every table customers can reach through the Supabase API (anon / authenticated).
--   * The FastAPI backend connects as the database owner (or service role) and is trusted; it
--     still validates every request. The service-role key must never reach the browser.
-- ============================================================================================

begin;

-- --------------------------------------------------------------------------------------------
-- 1. Link existing ShopWise customers to Supabase users
-- --------------------------------------------------------------------------------------------
alter table public.customers
  add column if not exists auth_user_id uuid unique references auth.users (id) on delete set null;
create index if not exists customers_auth_user_id_idx on public.customers (auth_user_id);

-- Customer ids (ShopWise's own text ids) that belong to the signed-in Supabase user.
create or replace function public.my_customer_ids()
returns setof varchar
language sql stable security definer set search_path = public
as $$
  select id from public.customers where auth_user_id = auth.uid()
$$;
revoke all on function public.my_customer_ids() from public;
grant execute on function public.my_customer_ids() to authenticated;

-- --------------------------------------------------------------------------------------------
-- 2. Profiles (1:1 with auth.users)
-- --------------------------------------------------------------------------------------------
create table if not exists public.profiles (
  id                      uuid primary key references auth.users (id) on delete cascade,
  full_name               text check (char_length(full_name) between 1 and 120),
  email                   text,                          -- mirrored from auth.users; read-only for customers
  phone_number            text check (phone_number ~ '^\+?[0-9 ()-]{6,20}$'),
  avatar_url              text check (avatar_url ~ '^https://'),
  onboarding_completed    boolean not null default false,
  personalization_enabled boolean not null default true,
  -- protected (mirrored from Supabase Auth or set by the backend only)
  email_verified          boolean not null default false,
  email_verified_at       timestamptz,
  phone_verified          boolean not null default false,
  account_status          text not null default 'pending_verification'
                          check (account_status in ('pending_verification', 'active', 'suspended', 'deleting')),
  role                    text not null default 'customer' check (role in ('customer', 'admin')),
  last_sign_in_at         timestamptz,
  created_at              timestamptz not null default now(),
  updated_at              timestamptz not null default now()
);

-- --------------------------------------------------------------------------------------------
-- 3. Preferences (notifications etc.; budget lives in customer_budget_preferences already)
-- --------------------------------------------------------------------------------------------
create table if not exists public.user_preferences (
  user_id                 uuid primary key references public.profiles (id) on delete cascade,
  email_notifications     boolean not null default true,
  restock_reminders       boolean not null default true,
  marketing_emails        boolean not null default false,
  currency                text not null default 'INR' check (currency ~ '^[A-Z]{3}$'),
  updated_at              timestamptz not null default now()
);

-- --------------------------------------------------------------------------------------------
-- 4. Account history
-- --------------------------------------------------------------------------------------------
create table if not exists public.account_activity (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references auth.users (id) on delete cascade,
  category       text not null check (category in ('account', 'security', 'verification', 'shopping')),
  activity_type  text not null check (activity_type in (
                   -- account
                   'account_created', 'profile_updated', 'settings_updated', 'personalization_enabled',
                   'personalization_disabled', 'logout',
                   -- security (protected)
                   'login', 'email_changed', 'password_changed', 'password_recovery_requested',
                   -- verification (protected)
                   'verification_email_requested', 'verification_resend_requested', 'email_verified',
                   'phone_verified', 'verification_failed',
                   -- shopping
                   'product_viewed', 'product_saved', 'added_to_cart', 'purchase_confirmed',
                   'budget_updated', 'shopping_preference_updated')),
  description    text not null check (char_length(description) <= 300),
  metadata       jsonb not null default '{}'::jsonb,
  -- Security and verification records cannot be deleted by the customer.
  is_protected   boolean not null default false,
  created_at     timestamptz not null default now(),
  -- Never store secrets in history.
  constraint account_activity_no_secrets check (
    not (metadata ?| array['password', 'token', 'access_token', 'refresh_token', 'otp', 'code', 'secret'])
  )
);
create index if not exists account_activity_user_time_idx on public.account_activity (user_id, created_at desc);
create index if not exists account_activity_user_category_idx on public.account_activity (user_id, category, created_at desc);

-- Internal helper used by triggers and the backend. Not callable by customers.
create or replace function public.log_account_activity(
  p_user uuid, p_category text, p_type text, p_description text, p_metadata jsonb default '{}'::jsonb)
returns void
language sql security definer set search_path = public
as $$
  insert into public.account_activity (user_id, category, activity_type, description, metadata, is_protected)
  values (p_user, p_category, p_type, p_description, coalesce(p_metadata, '{}'::jsonb),
          p_category in ('security', 'verification'))
$$;
revoke all on function public.log_account_activity(uuid, text, text, text, jsonb) from public, anon, authenticated;

-- --------------------------------------------------------------------------------------------
-- 5. Chat history (Ask ShopWise)
-- --------------------------------------------------------------------------------------------
create table if not exists public.chat_messages (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users (id) on delete cascade,
  role        text not null check (role in ('user', 'assistant')),
  content     text not null check (char_length(content) between 1 and 4000),
  intent      text,
  created_at  timestamptz not null default now()
);
create index if not exists chat_messages_user_time_idx on public.chat_messages (user_id, created_at desc);

-- --------------------------------------------------------------------------------------------
-- 6. Mirror Supabase Auth into profiles + history (sign-up, verification, login, email/password)
-- --------------------------------------------------------------------------------------------
create or replace function public.handle_auth_user_created()
returns trigger
language plpgsql security definer set search_path = public
as $$
begin
  insert into public.profiles (id, full_name, email, phone_number, email_verified, email_verified_at, account_status)
  values (new.id,
          nullif(trim(new.raw_user_meta_data ->> 'full_name'), ''),
          new.email,
          nullif(trim(new.raw_user_meta_data ->> 'phone_number'), ''),
          new.email_confirmed_at is not null,
          new.email_confirmed_at,
          case when new.email_confirmed_at is not null then 'active' else 'pending_verification' end)
  on conflict (id) do nothing;
  insert into public.user_preferences (user_id) values (new.id) on conflict (user_id) do nothing;

  perform public.log_account_activity(new.id, 'account', 'account_created', 'Created a ShopWise account');
  if new.email_confirmed_at is null then
    perform public.log_account_activity(new.id, 'verification', 'verification_email_requested',
                                        'Verification email requested');
  end if;
  return new;
end
$$;

create or replace function public.handle_auth_user_updated()
returns trigger
language plpgsql security definer set search_path = public
as $$
begin
  -- Email verified (the real Supabase Auth state, not "registration succeeded")
  if old.email_confirmed_at is null and new.email_confirmed_at is not null then
    update public.profiles
       set email_verified = true, email_verified_at = new.email_confirmed_at,
           account_status = case when account_status = 'pending_verification' then 'active' else account_status end,
           updated_at = now()
     where id = new.id;
    perform public.log_account_activity(new.id, 'verification', 'email_verified', 'Email address verified');
  end if;
  if old.phone_confirmed_at is null and new.phone_confirmed_at is not null then
    update public.profiles set phone_verified = true, updated_at = now() where id = new.id;
    perform public.log_account_activity(new.id, 'verification', 'phone_verified', 'Phone number verified');
  end if;
  -- Email change completed in Supabase Auth
  if new.email is distinct from old.email then
    update public.profiles set email = new.email, updated_at = now() where id = new.id;
    perform public.log_account_activity(new.id, 'security', 'email_changed', 'Email address changed');
  end if;
  -- Password changed (only the fact is logged, never the value)
  if new.encrypted_password is distinct from old.encrypted_password and old.encrypted_password is not null then
    perform public.log_account_activity(new.id, 'security', 'password_changed', 'Password changed');
  end if;
  -- Password recovery requested
  if new.recovery_sent_at is distinct from old.recovery_sent_at and new.recovery_sent_at is not null then
    perform public.log_account_activity(new.id, 'security', 'password_recovery_requested', 'Password reset email requested');
  end if;
  -- Verification email resent
  if new.confirmation_sent_at is distinct from old.confirmation_sent_at and old.confirmation_sent_at is not null
     and new.email_confirmed_at is null then
    perform public.log_account_activity(new.id, 'verification', 'verification_resend_requested', 'Verification email resent');
  end if;
  -- Successful sign-in (Supabase Auth sets last_sign_in_at)
  if new.last_sign_in_at is distinct from old.last_sign_in_at and new.last_sign_in_at is not null then
    update public.profiles set last_sign_in_at = new.last_sign_in_at where id = new.id;
    perform public.log_account_activity(new.id, 'security', 'login', 'Signed in to ShopWise AI');
  end if;
  return new;
end
$$;

-- Deleting the Supabase user deletes their ShopWise shopping data too (cascades from customers).
create or replace function public.handle_auth_user_deleted()
returns trigger
language plpgsql security definer set search_path = public
as $$
begin
  delete from public.customers where auth_user_id = old.id;
  return old;
end
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_auth_user_created();
drop trigger if exists on_auth_user_updated on auth.users;
create trigger on_auth_user_updated after update on auth.users
  for each row execute function public.handle_auth_user_updated();
drop trigger if exists on_auth_user_deleted on auth.users;
create trigger on_auth_user_deleted before delete on auth.users
  for each row execute function public.handle_auth_user_deleted();

-- Backfill: existing Supabase users without a profile get one (no history invented for them).
insert into public.profiles (id, email, email_verified, email_verified_at, account_status, last_sign_in_at, created_at)
select u.id, u.email, u.email_confirmed_at is not null, u.email_confirmed_at,
       case when u.email_confirmed_at is not null then 'active' else 'pending_verification' end,
       u.last_sign_in_at, u.created_at
  from auth.users u
 where not exists (select 1 from public.profiles p where p.id = u.id);
insert into public.user_preferences (user_id)
select id from public.profiles p where not exists (select 1 from public.user_preferences up where up.user_id = p.id);

-- --------------------------------------------------------------------------------------------
-- 7. Profile edits: timestamps, phone re-verification, personalisation sync + history
-- --------------------------------------------------------------------------------------------
create or replace function public.handle_profile_updated()
returns trigger
language plpgsql security definer set search_path = public
as $$
begin
  new.updated_at := now();
  if new.phone_number is distinct from old.phone_number then
    new.phone_verified := false;   -- a new number must be verified again
  end if;
  return new;
end
$$;
drop trigger if exists profiles_before_update on public.profiles;
create trigger profiles_before_update before update on public.profiles
  for each row execute function public.handle_profile_updated();

create or replace function public.handle_profile_changed()
returns trigger
language plpgsql security definer set search_path = public
as $$
begin
  if new.personalization_enabled is distinct from old.personalization_enabled then
    -- Keep ShopWise's own switch in step (it stops tracking and experiment enrolment).
    update public.customers set personalization_enabled = new.personalization_enabled where auth_user_id = new.id;
    perform public.log_account_activity(new.id, 'account',
      case when new.personalization_enabled then 'personalization_enabled' else 'personalization_disabled' end,
      case when new.personalization_enabled then 'Turned personalisation on' else 'Turned personalisation off' end);
  end if;
  if (new.full_name, new.phone_number, new.avatar_url) is distinct from (old.full_name, old.phone_number, old.avatar_url) then
    perform public.log_account_activity(new.id, 'account', 'profile_updated', 'Updated profile details',
      jsonb_build_object('fields', to_jsonb(array_remove(array[
        case when new.full_name is distinct from old.full_name then 'full_name' end,
        case when new.phone_number is distinct from old.phone_number then 'phone_number' end,
        case when new.avatar_url is distinct from old.avatar_url then 'avatar_url' end], null))));
  end if;
  return new;
end
$$;
drop trigger if exists profiles_after_update on public.profiles;
create trigger profiles_after_update after update on public.profiles
  for each row execute function public.handle_profile_changed();

create or replace function public.handle_preferences_updated()
returns trigger
language plpgsql security definer set search_path = public
as $$
begin
  new.updated_at := now();
  perform public.log_account_activity(new.user_id, 'account', 'settings_updated', 'Updated notification settings');
  return new;
end
$$;
drop trigger if exists user_preferences_before_update on public.user_preferences;
create trigger user_preferences_before_update before update on public.user_preferences
  for each row execute function public.handle_preferences_updated();

-- --------------------------------------------------------------------------------------------
-- 8. Shopping history from existing ShopWise tables (only for customers linked to an account)
-- --------------------------------------------------------------------------------------------
create or replace function public.log_shopping_activity()
returns trigger
language plpgsql security definer set search_path = public
as $$
declare
  v_user uuid;
  v_name text;
begin
  select auth_user_id into v_user from public.customers where id = new.customer_id;
  if v_user is null then
    return new;   -- guest / demo customer: nothing to add to an account history
  end if;
  if tg_table_name = 'cart_items' then
    select name into v_name from public.products where id = new.product_id;
    perform public.log_account_activity(v_user, 'shopping', 'added_to_cart', 'Added ' || coalesce(v_name, 'a product') || ' to cart',
                                        jsonb_build_object('product_id', new.product_id));
  elsif tg_table_name = 'wishlist_items' then
    select name into v_name from public.products where id = new.product_id;
    perform public.log_account_activity(v_user, 'shopping', 'product_saved', 'Saved ' || coalesce(v_name, 'a product'),
                                        jsonb_build_object('product_id', new.product_id));
  elsif tg_table_name = 'purchase_history' then
    select name into v_name from public.products where id = new.product_id;
    perform public.log_account_activity(v_user, 'shopping', 'purchase_confirmed', 'Bought ' || coalesce(v_name, 'a product'),
                                        jsonb_build_object('product_id', new.product_id));
  elsif tg_table_name = 'customer_budget_preferences' then
    perform public.log_account_activity(v_user, 'shopping', 'budget_updated', 'Updated monthly budget');
  end if;
  return new;
end
$$;
drop trigger if exists cart_items_activity on public.cart_items;
create trigger cart_items_activity after insert on public.cart_items for each row execute function public.log_shopping_activity();
drop trigger if exists wishlist_items_activity on public.wishlist_items;
create trigger wishlist_items_activity after insert on public.wishlist_items for each row execute function public.log_shopping_activity();
drop trigger if exists purchase_history_activity on public.purchase_history;
create trigger purchase_history_activity after insert on public.purchase_history for each row execute function public.log_shopping_activity();
drop trigger if exists budget_preferences_activity on public.customer_budget_preferences;
create trigger budget_preferences_activity after insert or update on public.customer_budget_preferences
  for each row execute function public.log_shopping_activity();

-- --------------------------------------------------------------------------------------------
-- 9. Row Level Security
-- --------------------------------------------------------------------------------------------
-- Account tables. Anonymous visitors get no access at all (not just zero rows).
revoke all on public.profiles, public.user_preferences, public.account_activity, public.chat_messages from anon;
alter table public.profiles          enable row level security;
alter table public.user_preferences  enable row level security;
alter table public.account_activity  enable row level security;
alter table public.chat_messages     enable row level security;

drop policy if exists "profiles: read own" on public.profiles;
create policy "profiles: read own" on public.profiles for select to authenticated using (auth.uid() = id);
drop policy if exists "profiles: update own" on public.profiles;
create policy "profiles: update own" on public.profiles for update to authenticated
  using (auth.uid() = id) with check (auth.uid() = id);
-- Column privileges: customers may only change these fields. Verification, role, status, email
-- and sign-in fields are written by Supabase Auth triggers or the backend only.
revoke insert, update, delete on public.profiles from anon, authenticated;
grant select on public.profiles to authenticated;
grant update (full_name, phone_number, avatar_url, onboarding_completed, personalization_enabled)
  on public.profiles to authenticated;

drop policy if exists "preferences: read own" on public.user_preferences;
create policy "preferences: read own" on public.user_preferences for select to authenticated using (auth.uid() = user_id);
drop policy if exists "preferences: update own" on public.user_preferences;
create policy "preferences: update own" on public.user_preferences for update to authenticated
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
revoke insert, update, delete on public.user_preferences from anon, authenticated;
grant select on public.user_preferences to authenticated;
grant update (email_notifications, restock_reminders, marketing_emails, currency) on public.user_preferences to authenticated;

drop policy if exists "activity: read own" on public.account_activity;
create policy "activity: read own" on public.account_activity for select to authenticated using (auth.uid() = user_id);
drop policy if exists "activity: delete own unprotected" on public.account_activity;
create policy "activity: delete own unprotected" on public.account_activity for delete to authenticated
  using (auth.uid() = user_id and not is_protected);
-- No insert/update policy: history is written by triggers and the backend, never edited by customers.
revoke insert, update on public.account_activity from anon, authenticated;
grant select, delete on public.account_activity to authenticated;

drop policy if exists "chat: read own" on public.chat_messages;
create policy "chat: read own" on public.chat_messages for select to authenticated using (auth.uid() = user_id);
drop policy if exists "chat: delete own" on public.chat_messages;
create policy "chat: delete own" on public.chat_messages for delete to authenticated using (auth.uid() = user_id);
revoke insert, update on public.chat_messages from anon, authenticated;
grant select, delete on public.chat_messages to authenticated;

-- Catalogue: public, read-only
alter table public.products           enable row level security;
alter table public.product_categories enable row level security;
drop policy if exists "catalogue: public read" on public.products;
create policy "catalogue: public read" on public.products for select to anon, authenticated using (true);
drop policy if exists "catalogue: public read" on public.product_categories;
create policy "catalogue: public read" on public.product_categories for select to anon, authenticated using (true);
grant select on public.products, public.product_categories to anon, authenticated;

-- Customers: a signed-in user sees only their own linked customer row(s)
alter table public.customers enable row level security;
drop policy if exists "customers: read own" on public.customers;
create policy "customers: read own" on public.customers for select to authenticated using (auth_user_id = auth.uid());
grant select on public.customers to authenticated;

-- Customer-owned ShopWise data: read own through the link; all writes go through the backend.
do $$
declare
  t text;
begin
  foreach t in array array['cart_items', 'wishlist_items', 'purchase_history', 'screen_detections',
                           'customer_interest_profiles', 'recurring_purchase_patterns', 'budget_predictions',
                           'customer_budget_preferences', 'shopping_plans', 'customer_activity_events']
  loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists "own rows: read" on public.%I', t);
    execute format('create policy "own rows: read" on public.%I for select to authenticated '
                   'using (customer_id in (select public.my_customer_ids()))', t);
    execute format('grant select on public.%I to authenticated', t);
    execute format('revoke insert, update, delete on public.%I from anon, authenticated', t);
  end loop;
end
$$;

-- Child rows readable through their (owned) parent
alter table public.predicted_shopping_items enable row level security;
drop policy if exists "own rows: read" on public.predicted_shopping_items;
create policy "own rows: read" on public.predicted_shopping_items for select to authenticated
  using (prediction_id in (select id from public.budget_predictions where customer_id in (select public.my_customer_ids())));
grant select on public.predicted_shopping_items to authenticated;

alter table public.shopping_plan_items enable row level security;
drop policy if exists "own rows: read" on public.shopping_plan_items;
create policy "own rows: read" on public.shopping_plan_items for select to authenticated
  using (plan_id in (select id from public.shopping_plans where customer_id in (select public.my_customer_ids())));
grant select on public.shopping_plan_items to authenticated;

-- Backend / admin-only tables: RLS on, no client policies, no client grants.
do $$
declare
  t text;
begin
  foreach t in array array['customer_sessions', 'recommendation_logs', 'experiment_events', 'alembic_version']
  loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
  end loop;
end
$$;

-- --------------------------------------------------------------------------------------------
-- 10. Admin: account status without private details (service role / backend only)
-- --------------------------------------------------------------------------------------------
create or replace function public.admin_account_status(p_user uuid)
returns table (user_id uuid, email_verified boolean, phone_verified boolean, account_status text,
               created_at timestamptz, last_sign_in_at timestamptz)
language sql stable security definer set search_path = public
as $$
  select p.id, p.email_verified, p.phone_verified, p.account_status, p.created_at, p.last_sign_in_at
    from public.profiles p where p.id = p_user
$$;
revoke all on function public.admin_account_status(uuid) from public, anon, authenticated;

commit;
