# Morning Bet Advisor selection image

Owner-requested replacement of the text-only 1X2 bulletin. The existing **07:30 SAST** slot, prediction topic/key, history, approvals and duplicate/unknown-send safeguards remain unchanged. Existing posts are not edited or replayed.

## Public format

One 1080 × 1350 JPEG with nine distinct upcoming fixtures, grouped as:

- Four straight wins (home/away wins only; no draws or double chance).
- Three Over 2.5 goals selections, exactly `O25` (not Over 1.5 or 3.5).
- Two published corners **over** markets. Total, home-team and away-team corner lines are labelled distinctly.

Each row shows the fixture, kickoff in SAST, actual selection and its published individual odds. No combined odds, accumulator calculation, simulated pick, fabricated price, probability display or new model.

Caption:

> Today's bet selections - [day month year]
>
> 4 straight wins · 3 Over 2.5 goals · 2 corners selections.
>
> Odds shown may change before you place your bet.
> Don't put all 9 selections in one slip. Consider them individually.
>
> 18+ · No selection is guaranteed. Bet responsibly.
> #BetAdvisor #FootballPredictions #TodaysBets #ResponsibleGambling

Both the odds-change notice and one-slip warning also appear on the image.

## Source and selection

Read only the already-published Bet Advisor through the existing `advisor_tracking.selections` adapter. Do not read the shortlist as a substitute, call a football-data API, change thresholds, manufacture prices or recompute probabilities. The source must be generated today, within the existing freshness allowance; fixtures must be today and more than ten minutes away. Original valid published odds/probabilities are retained; odds below the standing 1.16 floor and malformed/unpriced candidates are ineligible.

Rank eligible picks by their published probability, with deterministic kickoff/name tie breaks. A small bipartite feasibility check ensures a highly ranked win cannot crowd out the only available Over 2.5/corner fixture when a full distinct nine is otherwise possible. Choose the highest ranked feasible win picks, then goals, then corners.

Require exactly 4/3/2, or skip the morning card honestly with no filler. No draws, unders, double chance, cards, BTTS or team-goal picks may fill a vacancy. Do not relax the model/source rules on a thin day. The supervisor recognises this insufficient-pool outcome as a safe skip, using the existing zero-football-API morning admission.

## Delivery

Use the existing single-photo publication path. Preparation renders `editorial.jpg`, records its SHA-256 and reserves the same morning slot. The existing send gate refuses a missing/changed image; no fallback to text is introduced. Single-photo handling does not use the unrelated two/four-picture staging route.

No workflow, timer, model, Android, provider quota, music/video, news, regular match-package or recap changes. Internal names such as `advisor_1x2` and `advisor-1x2:` remain for routing/history compatibility, not as public headings.

## Regression coverage

Tests check the exact nine-row mix; published-probability ranking; source/freshness/lead time; non-requested market rejection; missing-category safe skip; duplicate/overlapping fixture assignment; exact price/selection labels; phone-sized layout; warnings/date/hashtags; source-only publication without factual-provider approval or quota; and fail-closed image hash validation before any Graph request.

Validation: **1,741 Python tests passed, 1 skipped, 8 subtests passed** (90.98 s), and **79/79 independent timer tests passed**. Publication integration tests use a mocked Page; they verify the single-image plan and tamper rejection, not a real Facebook post.
