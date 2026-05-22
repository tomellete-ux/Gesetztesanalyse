-- Run this once in the Supabase SQL editor if you want full law content snapshots.
-- The existing `laws` table remains the master list; this table stores fetched source content and change hashes.

create table if not exists public.law_content (
  law_id text primary key references public.laws(id) on delete cascade,
  title text,
  source text,
  source_url text not null,
  effective_date text,
  content_text text,
  content_hash text,
  checked_at timestamptz not null default now(),
  source_status text not null default 'ok',
  source_error text
);

alter table public.law_content enable row level security;

-- Read policy for the published/anon key. Tighten this later if the content is internal-only.
create policy if not exists "law_content_read" on public.law_content
for select using (true);

-- Prefer server-side writes with SUPABASE_WRITE_KEY/service_role.
-- If you intentionally want anon writes during development, uncomment the next policy.
-- create policy if not exists "law_content_insert_update_dev" on public.law_content
-- for all using (true) with check (true);
