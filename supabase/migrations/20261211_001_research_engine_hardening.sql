-- Mr2Odds fixture-specific research engine: Phase 1 schema hardening.
-- Safe to run more than once. Does not alter fixture IDs or Android tables.
begin;

alter table public.research_jobs
  add column if not exists lease_owner text,
  add column if not exists lease_expires_at timestamptz,
  add column if not exists next_attempt_at timestamptz not null default now(),
  add column if not exists max_attempts integer not null default 3,
  add column if not exists last_error_at timestamptz,
  add column if not exists updated_at timestamptz not null default now();

alter table public.research_sources
  add column if not exists content_hash text,
  add column if not exists fetched_at timestamptz,
  add column if not exists verification_notes text;

alter table public.fixture_articles
  add column if not exists input_hash text,
  add column if not exists published_at timestamptz,
  add column if not exists source_snapshot_at timestamptz;

alter table public.article_versions
  add column if not exists input_hash text,
  add column if not exists validation_status text;

create index if not exists research_jobs_claim_idx
  on public.research_jobs (status, priority desc, next_attempt_at asc, requested_at asc);

create index if not exists research_jobs_lease_idx
  on public.research_jobs (lease_expires_at)
  where lease_expires_at is not null;

create index if not exists research_sources_canonical_idx
  on public.research_sources (fixture_id, canonical_url)
  where canonical_url is not null;

create index if not exists research_sources_content_hash_idx
  on public.research_sources (fixture_id, content_hash)
  where content_hash is not null;

create table if not exists public.article_version_sources (
  article_version_id uuid not null references public.article_versions(id) on delete cascade,
  source_id uuid not null references public.research_sources(id) on delete restrict,
  claim_ids jsonb not null default '[]'::jsonb,
  relevance_note text,
  created_at timestamptz not null default now(),
  primary key (article_version_id, source_id)
);

alter table public.article_version_sources enable row level security;

revoke all on table public.article_version_sources from anon, authenticated;
grant select, insert, update, delete on table public.article_version_sources to service_role;

grant usage on schema public to service_role;
grant select, insert, update, delete on table
  public.fixtures,
  public.research_jobs,
  public.research_sources,
  public.fixture_articles,
  public.article_versions,
  public.research_events,
  public.article_version_sources
to service_role;

commit;
