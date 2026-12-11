# Phase 2 — fixture synchronisation and durable research queue

## Fixture source and coverage
- The scanner's existing Livescore world-feed archive is the source of fixture discovery.
- `leagues.build()` now emits `data/app/leagues/research-queue.json` on the existing `data` branch.
- The research manifest covers all upcoming events in the scanner's 60-day coverage window, including competitions excluded from the betting-model diet.
- The manifest is separate from the Android-facing ten-day fixtures index and does not change its format or screen behavior.
- Fixture IDs remain exactly `date|country|home|away`. Provider event IDs are stored separately.

## Sync and idempotency
- GitHub Actions runs `scripts/sync_fixture_queue.py` every 30 minutes or manually.
- The worker rejects stale manifests, malformed dates, missing timezone offsets, duplicate/conflicting identities, and mismatched fixture IDs.
- The worker calls the server-side `sync_research_fixtures` database function in batches.
- Fixture rows are updated only when fixture fields actually change.
- Research jobs are deduplicated by `(fixture_id, input_hash)`; a changed kickoff, competition, or provider event identity creates a new research cycle.
- Prior job history is preserved. No Android client receives Supabase credentials.

## Queue claim contract
- `claim_research_jobs(worker_id, limit, lease_seconds)` is an atomic database function.
- It uses row locks with `SKIP LOCKED`, sets the job to `collecting`, increments attempts, and assigns a lease.
- Expired leases are returned to `queued` while attempts remain; exhausted jobs become `failed`.
- Only `service_role` can execute either queue function.

## Operational constraints
- This is a free-first GitHub Actions + Supabase queue; no paid APIs or inference services are introduced.
- GitHub schedules are best-effort, not exact-time guarantees.
- Kaggle is not required for fixture sync and is not treated as an always-on worker.
