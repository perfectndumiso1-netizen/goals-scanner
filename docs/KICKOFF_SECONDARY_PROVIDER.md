# KickoffAPI Free — secondary-provider preparation

## Current status: standby, not live

This adds **separate KickoffAPI support**, not a second Highlightly/API-Sports key.

- Credential name: `KICKOFF_API_KEY`, in GitHub Actions repository secrets only.
- Profile: `config/kickoff-secondary.json`.
- Own namespace: `kickoff_api`; no key hashes or key-revision quota namespaces.
- Hard local ceiling: **100 requests per UTC day**, **30 per rolling minute**, and any observed monthly limit.
- `verification_enabled: false`, `public_use_enabled: false`.
- No existing primary-provider, model, Android, publishing, timer, recap, news or video workflow changes.
- No API request is made simply by installing this support or running its readiness check.

**No live fallback is wired into the app or posts.** Authentication, actual league/statistics coverage, durable runner checkpoint integration, and free-plan publication permissions remain unverified. Do not describe a successful readiness check as a successful API/data test.

## Configure the secret securely

In the repository's **Settings → Secrets and variables → Actions → New repository secret**, store the value under `KICKOFF_API_KEY`. Do not paste it into chat, source code, issues, a workflow input, public app JavaScript or an APK. Do not replace `HIGHLIGHTLY_API_KEY` or any existing key.

The Arena GitHub connection may not have permission to list or set secrets. A 403 on the secret-list endpoint does not prove the secret is absent. The workspace did not have `KICKOFF_API_KEY` available during implementation; no value was read or copied.

The new **KickoffAPI secondary readiness** workflow is manual-only, main-only, and reads no primary-provider or Facebook secrets. It checks only whether this one secret is present and validates the standby configuration. Its summary reports **zero provider requests** and distinguishes a missing secret from configured standby. It cannot enable public use, verify authentication, purchase credits or publish anything.

## Transport safeguards

`kickoff_api.Client` is a standard-library, isolated v2 factual transport. It allows only account status, league/team references, fixtures, exact league/season standings and fixture statistics. No arbitrary URLs, redirects, predictions, synthetic odds, billing/account mutations or foreign numeric team/league IDs.

- Key travels only in the `x-api-key` header to the fixed HTTPS API origin.
- Verify `/account/status` before factual requests each UTC day. Use numerical daily allowance and usage, not a possibly stale plan-name string.
- Read `X-RateLimit-Daily-*` for daily accounting; unprefixed headers describe the minute window. A paid/unknown allowance is refused by this Free-only profile.
- Import external server usage conservatively. Count uncertain/malformed/failed attempts; never refund them or automatically retry.
- The 100th local request is valid; a 101st is blocked. Key changes do not reset the ledger. UTC rollover is not SAST midnight; cooldowns survive it. Observed monthly exhaustion also blocks calls.
- Require a caller-supplied **durable checkpoint acknowledgement before every physical request**. Missing/corrupt state or an unacknowledged checkpoint fails closed. `initial_state` is explicit first-time initialization, not recovery from missing state.
- A durable pending-attempt marker blocks restarts if a process dies between the pre-call reservation and the post-call checkpoint. Failed checkpoint acknowledgement also poisons that client instance. Neither key changes nor UTC rollover clears this unresolved hold. Reconcile it explicitly with durable evidence; do not delete the ledger or blindly flip the marker. A production recovery procedure is still required.
- Serialize all production callers through one shared host mutex and durable ledger. The module's in-process lock is **not** a distributed persistence implementation. No ephemeral job-local ledger should be presented as a global daily cap; host integration must be completed before live use.
- Bound response bytes and cache entries; metadata carries provider, fetch time and the mandatory credit. Preserve payload source/attribution metadata. Error diagnostics omit raw provider text, exception URLs and credentials.
- Bounded caching avoids duplicate factual requests; a cache hit is not proof of current live status or an independently validated standing. A future consumer must validate identity, season, rank/status fields, freshness and pagination before using data. Empty data means unavailable, not a zero score or nonexistent competition.

The configured transport is deliberately unusable for public output. Tests may opt into verification with synthetic credentials and mocked HTTP, but no production consumer does so.

## Free-plan permission gate

The published terms require a visible linked **Powered by KickoffAPI** credit wherever their Free data is shown. Paid access does not automatically waive upstream attribution. The terms also restrict dataset redistribution/service replication.

Before public integration, confirm permission for this project's public GitHub-hosted JSON, Facebook pictures/captions and videos, and agree on credit placement. We cannot silently remove the credit, infer photo/trademark rights, replace the working primary source or use this key to work around another provider's suspension.

Official references checked during the investigation:

- https://docs.kickoffapi.com/
- https://docs.kickoffapi.com/api-v2-reference.html
- https://kickoffapi.com/pricing.html
- https://kickoffapi.com/terms

Published overage details are not fully consistent across these pages. No credit purchase or assumption of extra allowance is made. Before an authenticated probe, check the account's actual plan/usage and billing settings; the first account-status request itself is an API call.

## Next activation steps (not performed here)

1. Secure secret configuration and zero-call readiness confirmation.
2. Confirm free-plan rights and account usage before spending any request.
3. Integrate the provider's dedicated durable pre-call checkpoint and recovery mechanism into an explicitly authorised, serialized verification host. Do not reuse/rename/reset primary-provider allowances or posting history.
4. Enable a tightly bounded read-only account/coverage probe; review actual PSL and other required league data.
5. Only after approval, add targeted missing-data fallback with provenance and required credit, without changing models or schedules.
