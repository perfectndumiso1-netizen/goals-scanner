# KickoffAPI Free — secondary-provider preparation

## Current status: authenticated verification enabled; public fallback off

This adds **separate KickoffAPI support**, not a second Highlightly/API-Sports key.

- Credential name: `KICKOFF_API_KEY`, in GitHub Actions repository secrets only.
- Profile: `config/kickoff-secondary.json`.
- Own namespace: `kickoff_api`; no key hashes or key-revision quota namespaces.
- Hard local ceiling: **100 requests per UTC day**, **30 per rolling minute**, and any observed monthly limit.
- `verification_enabled: true`, `public_use_enabled: false`.
- No existing primary-provider, model, Android, publishing, timer, recap, news or video workflow changes.
- No API request is made simply by installing this support or running its readiness check.

**No live fallback is wired into the app or posts.** The new bounded test validates authentication and a single native-ID league reference only when its result is `verified`. Actual PSL/statistics coverage and free-plan publication permissions remain unverified. Do not describe a successful readiness check as a successful API/data test.

## Configure the secret securely

In the repository's **Settings → Secrets and variables → Actions → New repository secret**, store the value under `KICKOFF_API_KEY`. Do not paste it into chat, source code, issues, a workflow input, public app JavaScript or an APK. Do not replace `HIGHLIGHTLY_API_KEY` or any existing key.

The Arena GitHub connection may not have permission to list or set secrets. A 403 on the secret-list endpoint does not prove the secret is absent. The workspace did not have `KICKOFF_API_KEY` available during implementation; no value was read or copied.

The new **KickoffAPI secondary readiness** workflow is manual-only, main-only, and reads no primary-provider or Facebook secrets. It checks only whether this one secret is present and validates the standby configuration. Its summary reports **zero provider requests** and distinguishes a missing secret from configured standby. It cannot enable public use, verify authentication, purchase credits or publish anything.

## Transport safeguards

`kickoff_api.Client` is a standard-library, isolated v2 factual transport. It allows only account status, league/team references, fixtures, exact league/season standings and fixture statistics. No arbitrary URLs, redirects, predictions, synthetic odds, billing/account mutations or foreign numeric team/league IDs.

- Key travels only in the `x-api-key` header to the fixed HTTPS API origin.
- Verify `/account/status` before factual requests each UTC day. Use numerical daily allowance and usage, not a possibly stale plan-name string.
- Read `X-RateLimit-Daily-*` for daily accounting; unprefixed headers describe the minute window. A paid/unknown daily allowance is refused by this Free-only profile. A server minute window between the local cap and 600 is accepted, but the local rolling-minute ceiling remains 30; a looser server window never increases our allowance. The live Free key advertised 100/day and 60/minute, unlike the published 30/minute figure. Inclusive remaining values and one second of reset rounding are accepted without refunding locally charged attempts.
- Import external server usage conservatively. Count uncertain/malformed/failed attempts; never refund them or automatically retry.
- The 100th local request is valid; a 101st is blocked. Key changes do not reset the ledger. UTC rollover is not SAST midnight; cooldowns survive it. Observed monthly exhaustion also blocks calls.
- Require a caller-supplied **durable checkpoint acknowledgement before every physical request**. Missing/corrupt state or an unacknowledged checkpoint fails closed. `initial_state` is explicit first-time initialization, not recovery from missing state.
- A durable pending-attempt marker blocks restarts if a process dies between the pre-call reservation and the post-call checkpoint. Failed checkpoint acknowledgement also poisons that client instance. Neither key changes nor UTC rollover clears this unresolved hold. Reconcile it explicitly with durable evidence; do not delete the ledger or blindly flip the marker. A production recovery procedure is still required.
- Serialize all production callers through one shared host mutex and durable ledger. The module's in-process lock is **not** a distributed persistence implementation. No ephemeral job-local ledger should be presented as a global daily cap; host integration must be completed before live use.
- Bound response bytes and cache entries; metadata carries provider, fetch time and the mandatory credit. Preserve payload source/attribution metadata. Error diagnostics omit raw provider text, exception URLs and credentials.
- Bounded caching avoids duplicate factual requests; a cache hit is not proof of current live status or an independently validated standing. A future consumer must validate identity, season, rank/status fields, freshness and pagination before using data. Empty data means unavailable, not a zero score or nonexistent competition.

The configured transport remains deliberately unusable for public output. The authenticated verification workflow is its only real consumer; the app and publishing pipelines do not call it.

## Authenticated test and durable host

User authorised enabling and testing the separate provider. `kickoff-secondary-test.yml` makes **at most two physical provider requests per run**: Free account status, then `/leagues?limit=1` only if account/rate-limit verification succeeds. No auto retry, polling schedule, purchase, odds/model request, or publication. A single valid reference row is not proof of PSL, standings or corner-statistics coverage.

The first test runs automatically on the explicitly authorised, same-repository setup PR (`arena/94e9594d-goals-scanner`). Fork PRs and other branches cannot receive the key or run this host. After merge, the workflow is manual on main; merging does not spend another two requests. The host independently validates the event/ref/repository identity; YAML conditions alone are not the credential gate. Historical setup-PR state and main state share **one** provider namespace and mutex, never a per-branch or per-key allowance.

The local Node 24 action uses a locked official `@actions/artifact` client. Python suspends at each checkpoint; the host uploads the isolated quota state and only then acknowledges it over stdin. No physical provider request may begin before a real positive artifact receipt. The post-call checkpoint is acknowledged as well. A final receipt is required before reporting the test successful. Artifact state contains counters/cooldowns, not credentials, account IDs or reference datasets; factual cache contents are stripped before uploading.

Restore requires the **immediately preceding trusted run's final receipt**, or the preceding attempt on rerun. Missing, expired, cancelled or unresolved state blocks calls; it never falls back to an older apparently healthy ledger. Initialization is restricted to the brand-new workflow's first run/first attempt. Do not delete/recreate the workflow or its ledger to recover quota. Retention is 90 days, subject to repository policy; expiry requires operator reconciliation rather than reset. Failed/incomplete reservations retain the client's pending hold. Use the same workflow concurrency group for any future consumer.

Only `contents: read` and `actions: read` are used, as in the existing isolated feed state reader. No GitHub app permission changes, `contents: write`, `actions: write`, Meta keys or primary-provider secrets are requested. Artifact upload uses the normal Actions runtime token, not an additional credential.

The result is emitted as a safe check annotation as well as a job summary, so it can be inspected through the GitHub API even when signed log-download hosts are inaccessible. It distinguishes authentication from factual reference validation and reports the actual physical-call count. A blocked run is not a successful test.

Local npm audit of the locked artifact client reported no high/critical findings, but seven moderate transitive findings (glob/minimatch/archive tooling). Only one fixed trusted `state.json` path is passed to the uploader; no untrusted glob or archive input is accepted by the uploader. Keep the lock reviewed when upgrading.

## Free-plan permission gate

The published terms require a visible linked **Powered by KickoffAPI** credit wherever their Free data is shown. Paid access does not automatically waive upstream attribution. The terms also restrict dataset redistribution/service replication.

Before public integration, confirm permission for this project's public GitHub-hosted JSON, Facebook pictures/captions and videos, and agree on credit placement. We cannot silently remove the credit, infer photo/trademark rights, replace the working primary source or use this key to work around another provider's suspension.

Official references checked during the investigation:

- https://docs.kickoffapi.com/
- https://docs.kickoffapi.com/api-v2-reference.html
- https://kickoffapi.com/pricing.html
- https://kickoffapi.com/terms

Published overage details are not fully consistent across these pages. No credit purchase or assumption of extra allowance is made. Before an authenticated probe, check the account's actual plan/usage and billing settings; the first account-status request itself is an API call.

## Remaining public activation gates

1. Inspect the authenticated test result; only `verified` with two requests confirms this bounded test succeeded.
2. Confirm free-plan publication/redistribution rights and visible linked credit placement.
3. Probe specific league identity, season, freshness and required statistics within the existing durable allowance.
4. Only after approval, add targeted missing-data fallback with provenance and required credit, without changing models or schedules. The current change does not wire the provider into public app data or posts.
