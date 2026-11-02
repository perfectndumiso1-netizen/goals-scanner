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
3. Existing CLI ownership/namespace/current-slot checks and the durable admission-before-provider ordering are unchanged. Only this run's checked admission is released locally. A later run does **not** refund old failed/crashed attempts.
4. Old terminal expired-slot misses remain verbatim in the journal and `historical_incidents`. They are never labeled delivered. Today's missed slots, preparation failures and old ambiguous publications remain active incidents.
5. Telegram keeps the existing root-cause marker format: already-reported historical causes do not restart every day. Previously unreported historical misses still notify once, explicitly labeled historical. A healthy current audit is not failed solely by old terminal misses.
6. Issue fallback accepts numbered `match01`–`match09` slot IDs and preserves historical/current separation. Unknown publication evidence is never archived as a harmless historical miss.
7. Pipeline failure reports the current admitted preparation count instead of a fabricated universal zero. Audit exposes safe `quota_accounting` metadata, explicitly identifying requests as inclusive of conservative holds.
8. If interrupted preparation holds have consumed the current UTC accounting cap, report `provider_budget_held_after_interrupted_preparation` as a **real current block**. Do not conceal it behind a green job or infer fresh remote allowance.

## Recovery boundaries

No ledger reset/bootstrap, old-hold refund, new key, quota/permission change, content replay, forced dispatch or manual Facebook mutation is part of this repair. The shared 100/day transport limit and genuine UTC rollover remain unchanged. If old interrupted admissions have already consumed today's accounted allowance, this patch does not manufacture more allowance: it reports that block, and the normal UTC rollover is the safe automatic boundary. No SAST-midnight reset or key/revision workaround.

No existing workflow YAML, timer, posting window, news setting, match-stat model, factual source, graphic count, caption format or media staging protocol is changed. News remains preview-only. A repaired build is not proof of a delivered Facebook post: only acknowledgement and exact publication/media readback can establish that.

## Regression coverage

`tests/test_watchdog_package_admission.py` uses the **real production package configuration**, not the old bulletin fixture. It covers all 1–10 page bounds and remaining-allowance clipping, a serialized 56-unit assess→CLI prepare hand-off, Page preflight failure, old crash-debit preservation, the 100th/no-101st boundary, corrupt/double-release rejection, historical notification migration, late first notification, numbered-slot issue fallback, old unknown-send blocking, actual pipeline attempt counts and UTC-vs-SAST cap reporting. All external I/O is synthetic.
