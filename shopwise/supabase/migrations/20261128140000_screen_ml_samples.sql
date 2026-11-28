-- ============================================================================================
-- ShopWise AI · Supabase: opt-in training samples from screen recording (screen-recording feature)
--
-- Run AFTER 20261128130000_screen_activity.sql and after the ShopWise tables are at Alembic head
-- (revision c4e8a1d2f6b9 adds customers.ml_consent and screen_ml_samples).
-- A customer can read their own samples (to see what they shared); every write, the consent change and every
-- label goes through the trusted backend, which enforces consent, redaction and the sensitive-screen rule.
-- Samples are deleted with their detection, with the customer, and when the customer turns sharing off. Idempotent.
-- ============================================================================================

begin;

alter table public.screen_ml_samples enable row level security;
drop policy if exists "own rows: read" on public.screen_ml_samples;
create policy "own rows: read" on public.screen_ml_samples for select to authenticated
  using (customer_id in (select public.my_customer_ids()));
revoke all on public.screen_ml_samples from anon;
revoke insert, update, delete on public.screen_ml_samples from authenticated;
grant select on public.screen_ml_samples to authenticated;

-- Consent (customers.ml_consent) may only be changed by the backend, which also deletes samples / screenshots when
-- consent goes down. customers has no write policy already; make the privilege explicit so a direct write fails loudly.
revoke insert, update, delete on public.customers from anon, authenticated;

commit;
