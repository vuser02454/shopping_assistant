# ShopWise AI on Supabase: accounts, privacy and history

`migrations/20261128120000_accounts_privacy.sql` adds customer accounts on top of the existing ShopWise schema, with
Supabase Auth as the only place credentials, sessions and verification live.

`migrations/20261128130000_screen_activity.sql` (run after it) protects the screen-activity ledger and recurring payments
with the same RLS and logs a screen purchase to the account history once it is confirmed.

`migrations/20261128140000_screen_ml_samples.sql` (run after both, with Alembic at `c4e8a1d2f6b9`) protects the opt-in
training samples from screen recording: customers can read only their own samples and cannot write samples, labels or
their training consent (`customers.ml_consent`); all of that goes through the backend.

## What the migration creates

| Object | Purpose |
|---|---|
| `customers.auth_user_id` | Links a ShopWise customer to a Supabase user. Guest and demo customers keep working (null). |
| `profiles` | 1:1 with `auth.users`: name, email (mirrored), phone, avatar, onboarding, personalisation, plus **protected** fields mirrored from Auth: `email_verified`, `phone_verified`, `account_status`, `role`, `last_sign_in_at` |
| `user_preferences` | Notification settings and currency (the monthly budget stays in `customer_budget_preferences`) |
| `account_activity` | Account history: account, security, verification and shopping events. Security and verification rows are protected from deletion; secret-looking metadata keys are rejected |
| `chat_messages` | Saved Ask ShopWise conversations |
| Triggers on `auth.users` | Sign-up → profile + preferences + history; email confirmed → verified/active (from the **real** Auth state); sign-in, email change, password change, password reset, verification resend → history; user deleted → their ShopWise data deleted |
| Triggers on ShopWise tables | Cart, wishlist, confirmed purchase and budget changes → shopping history (linked accounts only) |
| Row Level Security | Customers read only their own rows (`auth.uid()`); they may edit only name, phone, avatar, onboarding and personalisation; they cannot change verification, role, status or email, write history, or read backend tables. The catalogue is public read-only; anonymous visitors get nothing else |
| `admin_account_status(uuid)` | Verification/status lookup for the backend (service role only), without private details |

Nothing stores passwords, tokens or OTPs. The migration is idempotent and deletes no existing data.

## Apply it

1. Point the backend at the Supabase Postgres (`DATABASE_URL` in `backend/.env.local`, from Supabase → Project Settings
   → Database) and create the ShopWise tables: `make migrate && make seed`.
2. Run the migration: Supabase **SQL Editor** → paste the file → Run, or with the Supabase CLI: `supabase db push`.
3. In Supabase → Authentication → Providers, keep **Confirm email** on; set the Site URL and redirect URL
   (e.g. `http://localhost:3000/auth/callback`).

The backend connects as the database owner and bypasses RLS by design (it is the trusted server). The **service-role key
belongs only in `backend/.env.local`**; the browser gets the anon key and the user's session.

## Test it locally (no Supabase project needed)

```bash
make db-up
supabase/tests/run.sh
```

Creates a throwaway database on the ShopWise Postgres, adds a small stand-in for Supabase's `auth` schema and roles
(`tests/auth_stub.sql`, including Supabase's default table grants), builds the ShopWise schema with Alembic + seed,
applies the migrations twice (idempotency) and runs `tests/rls_test.sql`: 51 checks covering sign-up, verification,
login, password events, history, RLS between two customers, training samples and consent, anonymous access and account deletion.

These tests prove the SQL. They don't replace a run against a real Supabase project (real emails, real Auth).

## Not built yet

The app does not use Supabase Auth yet: sign-up/login/verification/account pages in the frontend, `supabase-js`
sessions, and JWT verification in the FastAPI backend (mapping the user to `customers.auth_user_id`) are the next step.
They need a Supabase project URL, anon key and service-role key.
