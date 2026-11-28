-- Behaviour + security tests for 20261128120000_accounts_privacy.sql.
-- Run as a superuser on a database that has the auth stub, the ShopWise tables + seed, and the
-- migration. Any failed check raises an exception (psql -v ON_ERROR_STOP=1 stops the run).
\set QUIET on
\set A '11111111-1111-1111-1111-111111111111'
\set B '22222222-2222-2222-2222-222222222222'

create or replace function pg_temp.check(ok boolean, label text) returns void language plpgsql as $$
begin
  if not coalesce(ok, false) then raise exception 'FAIL: %', label; end if;
  raise notice 'PASS: %', label;
end $$;

-- ---------------------------------------------------------------- sign-up (Supabase Auth inserts)
insert into auth.users (id, email, encrypted_password, confirmation_sent_at, raw_user_meta_data)
values (:'A', 'asha@example.com', 'hash-a', now(), '{"full_name": "Asha Test", "phone_number": "+91 98765 43210"}');
insert into auth.users (id, email, encrypted_password, email_confirmed_at, raw_user_meta_data)
values (:'B', 'ben@example.com', 'hash-b', now(), '{"full_name": "Ben Test"}');

select pg_temp.check((select full_name = 'Asha Test' and phone_number = '+91 98765 43210' and not email_verified
                             and account_status = 'pending_verification' from profiles where id = :'A'),
                     'sign-up creates a pending profile from Auth metadata');
select pg_temp.check((select email_verified and account_status = 'active' from profiles where id = :'B'),
                     'already-confirmed user starts active');
select pg_temp.check((select count(*) = 1 from user_preferences where user_id = :'A'), 'sign-up creates preferences');
select pg_temp.check((select array_agg(activity_type order by activity_type) = array['account_created', 'verification_email_requested']
                        from account_activity where user_id = :'A'), 'sign-up history: created + verification email');
select pg_temp.check((select is_protected from account_activity where user_id = :'A' and activity_type = 'verification_email_requested'),
                     'verification history is protected');

-- ---------------------------------------------------------------- verification, login, password, email
update auth.users set confirmation_sent_at = now() + interval '1 minute' where id = :'A';
select pg_temp.check(exists (select 1 from account_activity where user_id = :'A' and activity_type = 'verification_resend_requested'),
                     'resending verification is logged');
update auth.users set email_confirmed_at = now() where id = :'A';
select pg_temp.check((select email_verified and email_verified_at is not null and account_status = 'active' from profiles where id = :'A'),
                     'real Auth confirmation marks the profile verified and active');
update auth.users set last_sign_in_at = now() where id = :'A';
select pg_temp.check((select last_sign_in_at is not null from profiles where id = :'A')
                     and exists (select 1 from account_activity where user_id = :'A' and activity_type = 'login'),
                     'sign-in updates last_sign_in_at and history');
update auth.users set encrypted_password = 'hash-a2' where id = :'A';
update auth.users set recovery_sent_at = now() where id = :'A';
select pg_temp.check((select count(*) = 2 from account_activity where user_id = :'A'
                       and activity_type in ('password_changed', 'password_recovery_requested')),
                     'password change and recovery are logged');
select pg_temp.check(not exists (select 1 from account_activity where metadata::text ilike '%hash-a%'),
                     'no password material in history');
update auth.users set email = 'asha.new@example.com' where id = :'A';
select pg_temp.check((select email = 'asha.new@example.com' from profiles where id = :'A'), 'email change mirrored to profile');

do $$ begin
  insert into account_activity (user_id, category, activity_type, description, metadata)
  values ('11111111-1111-1111-1111-111111111111', 'account', 'profile_updated', 'x', '{"access_token": "abc"}');
  raise exception 'FAIL: secrets in metadata were accepted';
exception when check_violation then raise notice 'PASS: history refuses secret-looking metadata';
end $$;

-- ---------------------------------------------------------------- link ShopWise customers + shopping history
insert into customers (id, kind, display_name, is_demo, is_simulated, personalization_enabled, created_at, auth_user_id) values
  ('cust_a', 'registered', 'Asha Test', false, false, true, now(), :'A'),
  ('cust_b', 'registered', 'Ben Test', false, false, true, now(), :'B'),
  ('cust_guest', 'anonymous', 'Guest', false, false, true, now(), null);
insert into cart_items (customer_id, product_id, quantity, added_at)
select c, (select min(id) from products), 1, now() from unnest(array['cust_a', 'cust_b', 'cust_guest']) c;
select pg_temp.check(exists (select 1 from account_activity where user_id = :'A' and activity_type = 'added_to_cart'),
                     'adding to cart is logged for a linked account');
select pg_temp.check((select count(*) = 2 from account_activity where activity_type = 'added_to_cart'),
                     'guest cart activity is not attached to any account');
insert into customer_sessions (id, customer_id, created_at, last_seen_at) values ('sess_a', 'cust_a', now(), now());
-- screen-activity ledger: B's confirmed payment, A's pending then confirmed purchase
insert into screen_transactions (customer_id, kind, merchant, description, amount, currency, status, occurred_at)
values ('cust_b', 'subscription', 'Netflix', 'Netflix', 199, 'INR', 'confirmed', now()),
       ('cust_a', 'purchase', 'Amazon', 'Aurora Headphones', 4999, 'INR', 'pending_confirmation', now());
select pg_temp.check(not exists (select 1 from account_activity where user_id = :'A' and activity_type = 'purchase_confirmed'),
                     'a pending screen purchase is not in the account history');
update screen_transactions set status = 'confirmed' where customer_id = 'cust_a';
select pg_temp.check(exists (select 1 from account_activity where user_id = :'A' and activity_type = 'purchase_confirmed'
                             and description like 'Confirmed purchase: Aurora Headphones%'),
                     'confirming a screen purchase adds it to the account history');
-- opt-in training samples: one for A, one for B (written by the backend)
insert into screen_detections (customer_id, action, status, detected_name, quantity, source, keywords, match_score, created_at)
values ('cust_a', 'added_to_cart', 'recorded', 'Aurora Headphones', 1, 'desktop_ocr', '[]', 0, now()),
       ('cust_b', 'bought', 'pending_confirmation', 'Smart Watch', 1, 'desktop_ocr', '[]', 0, now());
insert into screen_ml_samples (customer_id, detection_id, detector, predicted_action, predicted_activity, predicted, ocr_lines,
                               consent_level, label_status, created_at)
select customer_id, id, 'screen-activity/rules-ocr-v1', action,
       case action when 'bought' then 'PURCHASE_CONFIRMED' else 'ADDED_TO_CART' end, '{}', '[]', 'text', 'unverified', now()
from screen_detections where customer_id in ('cust_a', 'cust_b');

-- ---------------------------------------------------------------- RLS as customer A
set role authenticated;
select set_config('request.jwt.claims', '{"sub": "11111111-1111-1111-1111-111111111111", "role": "authenticated"}', false);

select pg_temp.check((select count(*) = 1 and bool_and(id = '11111111-1111-1111-1111-111111111111') from profiles),
                     'A sees only their own profile');
select pg_temp.check((select count(*) = 0 from account_activity where user_id = '22222222-2222-2222-2222-222222222222'),
                     'A cannot read B''s account history');
select pg_temp.check((select count(*) > 0 from account_activity), 'A can read their own history');
select pg_temp.check((select count(*) = 1 and bool_and(customer_id = 'cust_a') from cart_items), 'A sees only their own cart');
select pg_temp.check((select count(*) = 1 from customers), 'A sees only their own customer row');
select pg_temp.check((select count(*) > 0 from products), 'catalogue is readable');

update profiles set full_name = 'Asha T.' where id = '11111111-1111-1111-1111-111111111111';
select pg_temp.check((select full_name = 'Asha T.' from profiles), 'A can edit their name');

do $$ begin
  update profiles set email_verified = false;
  raise exception 'FAIL: customer changed their verification status';
exception when insufficient_privilege then raise notice 'PASS: A cannot change verification status';
end $$;
do $$ begin
  update profiles set role = 'admin';
  raise exception 'FAIL: customer changed their role';
exception when insufficient_privilege then raise notice 'PASS: A cannot change their role';
end $$;
do $$ begin
  update profiles set account_status = 'active', email = 'x@example.com';
  raise exception 'FAIL: customer changed protected fields';
exception when insufficient_privilege then raise notice 'PASS: A cannot change status or email directly';
end $$;
do $$ declare n int; begin
  update profiles set full_name = 'hacked' where id = '22222222-2222-2222-2222-222222222222';
  get diagnostics n = row_count;
  if n <> 0 then raise exception 'FAIL: A updated B''s profile'; end if;
  raise notice 'PASS: A cannot update B''s profile';
end $$;
do $$ begin
  insert into account_activity (user_id, category, activity_type, description)
  values ('11111111-1111-1111-1111-111111111111', 'verification', 'email_verified', 'fake');
  raise exception 'FAIL: customer wrote history';
exception when insufficient_privilege then raise notice 'PASS: A cannot write or forge history';
end $$;
do $$ declare n int; begin
  delete from account_activity where activity_type = 'email_verified';
  get diagnostics n = row_count;
  if n <> 0 then raise exception 'FAIL: protected history was deleted'; end if;
  raise notice 'PASS: A cannot delete protected security/verification records';
end $$;
do $$ declare n int; begin
  delete from account_activity where activity_type = 'profile_updated';
  get diagnostics n = row_count;
  if n < 1 then raise exception 'FAIL: own unprotected history could not be cleared'; end if;
  raise notice 'PASS: A can clear their own unprotected history';
end $$;
do $$ begin
  perform * from customer_sessions;
  raise exception 'FAIL: backend-only table readable';
exception when insufficient_privilege then raise notice 'PASS: backend-only tables are not readable';
end $$;
do $$ begin
  perform public.log_account_activity('11111111-1111-1111-1111-111111111111', 'verification', 'email_verified', 'fake');
  raise exception 'FAIL: customer could call the history writer';
exception when insufficient_privilege then raise notice 'PASS: A cannot call the internal history writer';
end $$;
do $$ begin
  perform * from public.admin_account_status('22222222-2222-2222-2222-222222222222');
  raise exception 'FAIL: customer called the admin function';
exception when insufficient_privilege then raise notice 'PASS: admin status lookup is backend-only';
end $$;
select pg_temp.check((select count(*) = 1 and bool_and(customer_id = 'cust_a') from screen_transactions),
                     'A sees only their own screen transactions');
do $$ begin
  insert into screen_transactions (customer_id, kind, merchant, description, amount, currency, status, occurred_at)
  values ('cust_a', 'purchase', 'X', 'forged', 1, 'INR', 'confirmed', now());
  raise exception 'FAIL: customer wrote a confirmed purchase directly';
exception when insufficient_privilege then raise notice 'PASS: customers cannot forge confirmed purchases';
end $$;
select pg_temp.check((select count(*) = 1 and bool_and(customer_id = 'cust_a') from screen_ml_samples),
                     'A sees only their own training samples');
do $$ begin
  update screen_ml_samples set label_status = 'verified', verified_activity = 'PURCHASE_CONFIRMED', is_correct = true;
  raise exception 'FAIL: customer labelled a sample directly';
exception when insufficient_privilege then raise notice 'PASS: sample labels are written only by the backend';
end $$;
do $$ begin
  update customers set ml_consent = 'text_and_screenshot' where id = 'cust_a';
  raise exception 'FAIL: customer changed training consent directly';
exception when insufficient_privilege then raise notice 'PASS: training consent changes go through the backend';
end $$;
do $$ begin
  update screen_transactions set status = 'refunded';
  raise exception 'FAIL: customer changed a payment status directly';
exception when insufficient_privilege then raise notice 'PASS: payment status changes go through the backend';
end $$;
do $$ begin
  insert into cart_items (customer_id, product_id, quantity, added_at) values ('cust_a', 1, 1, now());
  raise exception 'FAIL: customer wrote shopping data directly';
exception when insufficient_privilege then raise notice 'PASS: shopping data is written only by the backend';
end $$;

update profiles set personalization_enabled = false where id = '11111111-1111-1111-1111-111111111111';
reset role;
select pg_temp.check((select not personalization_enabled from customers where id = 'cust_a'),
                     'turning personalisation off syncs to ShopWise');
select pg_temp.check(exists (select 1 from account_activity where user_id = :'A' and activity_type = 'personalization_disabled'),
                     'personalisation change is logged');

-- ---------------------------------------------------------------- anonymous visitor
set role anon;
select set_config('request.jwt.claims', '{"role": "anon"}', false);
select pg_temp.check((select count(*) > 0 from products), 'anonymous visitors can browse the catalogue');
do $$ begin
  perform * from profiles;
  raise exception 'FAIL: anon read profiles';
exception when insufficient_privilege then raise notice 'PASS: anonymous visitors cannot read profiles';
end $$;
do $$ begin
  perform * from screen_ml_samples;
  raise exception 'FAIL: anon read training samples';
exception when insufficient_privilege then raise notice 'PASS: anonymous visitors cannot read training samples';
end $$;
do $$ begin
  if (select count(*) from cart_items) <> 0 then raise exception 'FAIL: anon read carts'; end if;
  raise notice 'PASS: anonymous visitors see no carts';
exception when insufficient_privilege then raise notice 'PASS: anonymous visitors see no carts';
end $$;
reset role;

-- ---------------------------------------------------------------- account deletion
select pg_temp.check((select count(*) from public.admin_account_status(:'B')) = 1, 'backend can read account status');
delete from auth.users where id = :'A';
select pg_temp.check(not exists (select 1 from profiles where id = :'A')
                     and not exists (select 1 from customers where id = 'cust_a')
                     and not exists (select 1 from cart_items where customer_id = 'cust_a')
                     and not exists (select 1 from account_activity where user_id = :'A'),
                     'deleting the Supabase user removes profile, history and shopping data');
select pg_temp.check(not exists (select 1 from screen_ml_samples where customer_id = 'cust_a')
                     and exists (select 1 from screen_ml_samples where customer_id = 'cust_b'),
                     'deleting the user removes their training samples (only theirs)');
select pg_temp.check(exists (select 1 from customers where id = 'cust_guest') and exists (select 1 from profiles where id = :'B'),
                     'other customers are untouched');
\echo 'ALL CHECKS PASSED'
