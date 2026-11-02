# Four-picture admission failure and historical-alert separation (2 Nov 2026)

## Investigation

User-reported run: https://github.com/perfectndumiso1-netizen/goals-scanner/actions/runs/41398765255 (06:15:23 UTC / 08:15:23 SAST).

GitHub job 125125767151 establishes:

* Editorial admission and its durable artifact succeeded; admission was `admitted`.
* Prepare failed with **`Invalid watchdog quota hold; no provider request allowed`**.
* Reservation, photo staging and Facebook send steps were skipped. This run did not attempt to create a Facebook post. A successful Page identity GET is not proof of photo-upload permission or delivery.
* Audit added `pipeline:2026-11-02: workflow_step_failed`. Its previous hard-coded attempt count of zero was not the admitted preparation count.
* Run 41400316660 at 08:30 SAST reproduced the same local guard failure.

The package upgrade made admission reserve `5 * max_pages + 6`: **56 at the real configured 10-page ceiling**. Release validation still allowed only the old bulletin maximum, **33**. Even a pristine, valid admission artifact therefore failed before the builder could fetch provider data. Legacy watchdog integration tests explicitly forced `package_mode=False`, so they never exercised this production configuration.

This is a local accounting-contract mismatch, not evidence of a Meta rejection. Previously saved conservative debits are not evidence of actual provider requests either.

## Five November 1 misses are separate historical incidents

The historical annotations and run listings show:

* Watchdog 41282131429 at 08:45 SAST positively confirmed a post.
* The next listed watchdog on November 1, 41300129363, ran at 13:02 SAST, reported match02–match05 expired with zero attempts, and positively confirmed a different, current post.
* Editorial/watchdog runs later confirmed posts at 14:04 and 15:48 SAST. The five misses did not mean all posting failed.
* No timely posting-run entries were found for match09's 16:00–17:00 SAST window; by run 41338064734 at 20:43 SAST it was also expired with zero attempts.
* The previously recorded independent timer deployment was later than those missed daytime windows. November 2 run metadata shows repeated current-window dispatches. Historical scheduler gaps cannot be repaired by replaying old fixtures, and no timer redesign is justified by this new local failure.

The old audit retained these misses as active incidents across days. Consequently otherwise-successful later publications could still make the overall job red, and a new pipeline alert re-listed yesterday's misses without distinguishing them from today's fault.

## Repair

1. `preparation_allowance()` is the single source of truth for both debit calculation and maximum release validation. Four-picture holds up to 56 are valid; legacy 33 and remaining-budget-clipped holds still work.
2. Page/catalog and daily-budget bounds remain fail-closed. Release remains single-use, requires a valid matching UTC accounting day, and cannot underflow or accept malformed counters.
3. Existing CLI ownership/namespace/current-slot checks and the durable admission-before-provider ordering are unchanged. Ordinary preparation releases only this run's checked admission locally. A later run does **not** refund generic failed/crashed attempts. The separate, named pre-provider-rejection reconciliation below requires positive immutable evidence; it is not a crash-refund path.
4. Old terminal expired-slot misses remain verbatim in the journal and `historical_incidents`. They are never labeled delivered. Today's missed slots, preparation failures and old ambiguous publications remain active incidents.
5. Telegram keeps the existing root-cause marker format: already-reported historical causes do not restart every day. Previously unreported historical misses still notify once, explicitly labeled historical. A healthy current audit is not failed solely by old terminal misses.
6. Issue fallback accepts numbered `match01`–`match09` slot IDs and preserves historical/current separation. Unknown publication evidence is never archived as a harmless historical miss.
7. Pipeline failure reports the current admitted preparation count instead of a fabricated universal zero. Audit exposes safe `quota_accounting` metadata, explicitly identifying requests as inclusive of conservative holds.
8. If interrupted preparation holds have consumed the current UTC accounting cap, report `provider_budget_held_after_interrupted_preparation` as a **real current block**. Do not conceal it behind a green job or infer fresh remote allowance.

## Recovery boundaries

The read-only production snapshot (job 125135861864, 08:46 SAST) confirmed accounted requests **100**, remote remaining **unknown**, and the second failed admission's unreleased **44**. This is a genuine current accounting block, not proof of 100 physical provider calls.

`rejected_admissions.py` is a narrowly pinned correction, **not** a generic old/crash-hold refund or quota reset. It can unbook only these two positively proven, unused debits (56 + 44), only on 2 November's UTC day, and only when the live ledger exactly matches the known 100-unit incident. Before any credit it requires BOTH immutable original admission artifacts, exact protected source SHAs, correct repository/run/attempt ownership, successful admission saves, the exact pre-provider guard failure, and every later reservation/staging/send step skipped. The snapshots must prove the entire 0→56→100 debit chain and no publication entries for either rejected run. Missing, changed, expired or ambiguous evidence means **no credit**. Read-only PR inspection verifies this proof without applying it.

Application subtracts just the proven unused admissions, retains remote header/cooldown fields and all publication/attempt history, and records both artifact hashes and run receipts. The existing durable admission-before-provider checkpoint persists the correction before any new source work. A saved reconciliation receipt forbids repeating the credit even after later genuine usage. Neither an expired slot nor any old Facebook post is reopened/replayed. If the old engine marked the still-current slot skipped solely for this false quota exhaustion, it may return to normal admission only with zero attempts, no publication entry, exact current schedule/start and an unexpired one-hour window; this is not a resend or backfill. Arbitrary crashed/unknown holds remain spent. If proof is unavailable, the current block remains visible until the normal UTC rollover; no SAST-midnight reset or key/revision workaround.

No new key, provider allowance increase, permission change, content replay, forced dispatch or manual Facebook mutation is part of this repair. The shared 100/day transport limit, real response-header accounting, cooldowns and genuine UTC rollover remain unchanged.

No existing workflow YAML, timer, posting window, news setting, match-stat model, factual source, graphic count, caption format or media staging protocol is changed. News remains preview-only. A repaired build is not proof of a delivered Facebook post: only acknowledgement and exact publication/media readback can establish that.

## Regression coverage

`tests/test_watchdog_package_admission.py` uses the **real production package configuration**, not the old bulletin fixture. It covers all 1–10 page bounds and remaining-allowance clipping, a serialized 56-unit assess→CLI prepare hand-off, Page preflight failure, old crash-debit preservation, the 100th/no-101st boundary, corrupt/double-release rejection, historical notification migration, late first notification, numbered-slot issue fallback, old unknown-send blocking, actual pipeline attempt counts and UTC-vs-SAST cap reporting. All external I/O is synthetic.

`tests/test_rejected_admission_reconciliation.py` additionally rejects changed source/owner/run/artifact/snapshot proofs, successful/ambiguous sends, other days, remote quota headers, incomplete proof and duplicate credits. Unrelated posts, cooldowns and unknown sends remain unchanged.
