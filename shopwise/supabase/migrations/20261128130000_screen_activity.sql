-- ============================================================================================
-- ShopWise AI · Supabase: screen-activity ledger and recurring payments (screen-recording feature)
--
-- Run AFTER 20261128120000_accounts_privacy.sql and after the ShopWise tables are at Alembic head
-- (revision b7e2f1c4a9d3 adds screen_transactions + recurring_expenses and extends screen_detections).
-- Customers read only their own rows; all writes go through the trusted backend. Idempotent.
-- ============================================================================================

begin;

do $$
declare
  t text;
begin
  foreach t in array array['screen_transactions', 'recurring_expenses']
  loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists "own rows: read" on public.%I', t);
    execute format('create policy "own rows: read" on public.%I for select to authenticated '
                   'using (customer_id in (select public.my_customer_ids()))', t);
    execute format('revoke all on public.%I from anon', t);
    execute format('revoke insert, update, delete on public.%I from authenticated', t);
    execute format('grant select on public.%I to authenticated', t);
  end loop;
end
$$;

-- Account history: a screen purchase/payment enters the history only once it is CONFIRMED.
create or replace function public.log_screen_transaction()
returns trigger
language plpgsql security definer set search_path = public
as $$
declare
  v_user uuid;
begin
  if new.status <> 'confirmed' or (tg_op = 'UPDATE' and old.status = 'confirmed') then
    return new;
  end if;
  select auth_user_id into v_user from public.customers where id = new.customer_id;
  if v_user is not null then
    perform public.log_account_activity(v_user, 'shopping', 'purchase_confirmed',
      'Confirmed ' || new.kind || ': ' || left(new.description, 120) || ' at ' || left(new.merchant, 60),
      jsonb_build_object('screen_transaction_id', new.id, 'currency', new.currency));
  end if;
  return new;
end
$$;
drop trigger if exists screen_transactions_activity on public.screen_transactions;
create trigger screen_transactions_activity after insert or update of status on public.screen_transactions
  for each row execute function public.log_screen_transaction();

commit;
