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

commit;
