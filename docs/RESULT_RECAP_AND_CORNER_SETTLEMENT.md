# Results-only video recap and cached corner settlement

## Scope

Owner requested a cleaner public video-results post and correction of pending
corner selections in the app. No workflow, automation/timer, schedule, account,
provider, API-budget, video/music, prediction model or betting-threshold changes.
No manually dispatched posting/recovery run and no edits/replays of published posts.

## Public recap

One post still lists the actual recorded editions independently. Each edition has
its result; each recorded selection has its result/status. Known goals display as
`FT 2-1`; corner selections show actual corner counts when the settled Advisor
record has them, never an unrelated goal score presented as corner evidence.
Missing results remain PENDING; losing/void picks are not omitted.

Remove public implementation/accounting prose: generation/grouping explanations,
"no invented payout", mega-accumulator warnings, stake/profit calculations and
internal settlement rules. Original prices and manifests remain frozen internally,
but the public recap is results/status only. Legacy selections without edition
boundaries appear under `OTHER VIDEO RESULTS`, without claiming that the pooled
list is one accumulator or inventing morning/noon/evening boundaries.

This affects newly prepared recaps. Already published captions are not edited or
reposted by this change. Existing reservation hashes, deduplication and expiry
still govern publication.

## Actual corner-result hand-off failure

Read-only inspection found nine past pending corner selections across 30 October,
31 October and 1 November 2026 whose app day fixtures already contained final
corner counts. This is evidence that collection had succeeded for those fixtures,
not proof that every league/match has usable statistics.

Previously `history.Days.fill_scores` enriched the saved day fixture with corners,
but returned only newly found goal-score rows, without those corner fields.
The scanner concatenated those rows behind the primary results. A primary row
with goals but missing corners therefore remained the settlement lookup's first
match; cached corners never reached the Advisor/legacy selection settlers.

The correction:

- Export known final day-fixture goals/corners from the existing cache (last 60
  days, with the saved fixture date/kickoff validated). No added fetch or retry.
- Merge into a **separate settlement frame**, never the training/model frame.
- Match exact date + country + home + away. Fill missing corner counts only when
  final goals agree; do not overwrite existing valid goals or corner counts.
- Ambiguous duplicate identities, conflicting counts/scores, future/unfinalised
  fixtures and invalid counts cannot be combined. Missing is not zero; real zero
  is a valid losing result. Home/away counts are never reversed.
- All existing settlers consume that frame. Advisor retains `hc`/`ac` alongside
  settled results so the video recap can display actual corner totals.
- Existing prices/probabilities and result-code grading rules remain unchanged.
  Picks without adequate evidence stay pending under the existing settlement policy.

The public caption path remains stdlib-only: no pandas/scanner dependency is
introduced into the lightweight Facebook publisher (which installs Pillow only).

## Verification limits

Offline tests cover the full day-cache → merge → app/Advisor/video path, wins and
losses, zero/missing/partial counts, exact identity/goal conflicts, duplicate
records, original-price preservation and clean public wording. A subprocess with
site packages disabled exercises the caption, protecting the publisher's minimal
runtime. Existing main-branch CI still runs normally; no workflow file is changed.

Stored live match history was read through GitHub only. No football-provider or
Facebook mutations were made during verification. App statuses and the next recap
will change only when the existing normal scan/publication path runs successfully;
this patch does not claim that live pending records have already been rewritten.
