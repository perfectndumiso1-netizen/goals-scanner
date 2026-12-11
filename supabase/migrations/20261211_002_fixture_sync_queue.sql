-- Mr2Odds fixture synchronisation and durable queue: Phase 2.
-- The unique key makes repeated manifest syncs idempotent. NULL hashes remain allowed
-- for legacy/manual rows and do not collide under PostgreSQL unique-index semantics.

begin;

create unique index if not exists research_jobs_fixture_input_unique_idx
  on public.research_jobs (fixture_id, input_hash);

create or replace function public.sync_research_fixtures(p_fixtures jsonb)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_fixture_rows integer := 0;
  v_job_rows integer := 0;
begin
  if jsonb_typeof(p_fixtures) is distinct from 'array' then
    raise exception 'p_fixtures must be a JSON array';
  end if;

  if jsonb_array_length(p_fixtures) > 2000 then
    raise exception 'p_fixtures batch exceeds the 2000-row limit';
  end if;

  insert into public.fixtures (
    fixture_id, fixture_date, kickoff_at, country, competition,
    home_team, away_team, provider_fixture_id, fixture_status, updated_at
  )
  select
    x.fixture_id, x.fixture_date, x.kickoff_at, x.country, x.competition,
    x.home_team, x.away_team, x.provider_fixture_id,
    coalesce(nullif(x.fixture_status, ''), 'scheduled'), now()
  from jsonb_to_recordset(p_fixtures) as x(
    fixture_id text,
    fixture_date date,
    kickoff_at timestamptz,
    country text,
    competition text,
    home_team text,
    away_team text,
    provider_fixture_id text,
    fixture_status text,
    input_hash text,
    priority integer
  )
  on conflict (fixture_id) do update set
    fixture_date = excluded.fixture_date,
    kickoff_at = excluded.kickoff_at,
    country = excluded.country,
    competition = excluded.competition,
    home_team = excluded.home_team,
    away_team = excluded.away_team,
    provider_fixture_id = excluded.provider_fixture_id,
    fixture_status = excluded.fixture_status,
    updated_at = now()
  where (
    public.fixtures.fixture_date,
    public.fixtures.kickoff_at,
    public.fixtures.country,
    public.fixtures.competition,
    public.fixtures.home_team,
    public.fixtures.away_team,
    public.fixtures.provider_fixture_id,
    public.fixtures.fixture_status
  ) is distinct from (
    excluded.fixture_date,
    excluded.kickoff_at,
    excluded.country,
    excluded.competition,
    excluded.home_team,
    excluded.away_team,
    excluded.provider_fixture_id,
    excluded.fixture_status
  );

  get diagnostics v_fixture_rows = row_count;

  insert into public.research_jobs (
    fixture_id, status, priority, input_hash, requested_at
  )
  select
    x.fixture_id,
    'queued',
    greatest(1, least(coalesce(x.priority, 5), 10)),
    x.input_hash,
    now()
  from jsonb_to_recordset(p_fixtures) as x(
    fixture_id text,
    fixture_date date,
    kickoff_at timestamptz,
    country text,
    competition text,
    home_team text,
    away_team text,
    provider_fixture_id text,
    fixture_status text,
    input_hash text,
    priority integer
  )
  where x.input_hash is not null and x.input_hash <> ''
  on conflict (fixture_id, input_hash) do nothing;

  get diagnostics v_job_rows = row_count;

  return pg_catalog.jsonb_build_object(
    'fixture_rows_changed', v_fixture_rows,
    'jobs_queued', v_job_rows,
    'batch_size', jsonb_array_length(p_fixtures)
  );
end;
$$;

revoke all on function public.sync_research_fixtures(jsonb) from public;
revoke all on function public.sync_research_fixtures(jsonb) from anon, authenticated;
grant execute on function public.sync_research_fixtures(jsonb) to service_role;
grant usage on schema public to service_role;


-- Atomic worker claim. Multiple workers can call this concurrently without
-- receiving the same job because candidates are locked with SKIP LOCKED.
create or replace function public.claim_research_jobs(
  p_worker_id text,
  p_limit integer default 5,
  p_lease_seconds integer default 900
)
returns setof public.research_jobs
language plpgsql
security invoker
set search_path = ''
as $claim$
declare
  v_limit integer := greatest(1, least(coalesce(p_limit, 5), 50));
  v_lease_seconds integer := greatest(60, least(coalesce(p_lease_seconds, 900), 3600));
  v_worker_id text := nullif(pg_catalog.btrim(p_worker_id), '');
begin
  if v_worker_id is null then
    raise exception 'p_worker_id must not be empty';
  end if;

  update public.research_jobs
  set status = 'queued',
      lease_owner = null,
      lease_expires_at = null,
      next_attempt_at = now(),
      updated_at = now()
  where status in ('collecting', 'generating', 'validating')
    and lease_expires_at <= now()
    and attempt_count < max_attempts;

  update public.research_jobs
  set status = 'failed',
      lease_owner = null,
      lease_expires_at = null,
      error_message = coalesce(error_message, 'Worker lease expired after maximum attempts'),
      last_error_at = now(),
      updated_at = now()
  where status in ('collecting', 'generating', 'validating')
    and lease_expires_at <= now()
    and attempt_count >= max_attempts;

  return query
  with candidates as (
    select j.id
    from public.research_jobs as j
    where j.status = 'queued'
      and j.next_attempt_at <= now()
      and j.attempt_count < j.max_attempts
    order by j.priority desc, j.requested_at asc, j.created_at asc
    for update skip locked
    limit v_limit
  )
  update public.research_jobs as j
  set status = 'collecting',
      lease_owner = v_worker_id,
      lease_expires_at = now() + pg_catalog.make_interval(secs => v_lease_seconds),
      attempt_count = j.attempt_count + 1,
      started_at = coalesce(j.started_at, now()),
      updated_at = now()
  from candidates as c
  where j.id = c.id
  returning j.*;
end;
$claim$;

revoke all on function public.claim_research_jobs(text, integer, integer) from public;
revoke all on function public.claim_research_jobs(text, integer, integer) from anon, authenticated;
grant execute on function public.claim_research_jobs(text, integer, integer) to service_role;

commit;
