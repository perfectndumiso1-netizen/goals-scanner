# Prediction images, news and club watch

## Owner-authorised replacement

The old hourly 08:00–16:00 four-picture **match-statistics packages are paused**. Their published posts, delivery history, unresolved outcomes, provider counters and evidence are not deleted/reset. The send path also refuses an unsubmitted legacy stats package under the new mode. Existing videos, morning results, Android and Advisor models are unchanged.

SAST (UTC+2) primary editorial times:

| Time | Content |
| --- | --- |
| 07:30 | Morning prediction image |
| 12:30 | Midday prediction image |
| 18:30 | Evening prediction image |
| 20:30 | Optional daily clubs-to-watch image/list |

Each has a same-slot +50 minute backup; the existing watchdog still enforces one immutable slot key and handles bounded recovery. No slot is skipped merely because the old 4/3/2 composition or exactly nine picks is unavailable. One to nine genuine eligible selections are valid. A missing/stale publication, no eligible future matches, unresolved delivery, changed media or unverified publication still blocks sending: the system cannot guarantee three posts by inventing picks or bypassing safety holds.

The existing independent timer deployment is not changed by this work; its intraday coverage remains as deployed. Evening slots have GitHub cron, same-slot backups and the existing all-day GitHub watchdog. No claim of newly deployed independent evening coverage is made.

## Prediction source order

1. Published **Bet Advisor** selections first (including the published group contents, not a new model).
2. Only if fewer than nine distinct fixtures remain, published **Home 80%+ markets**.

The fallback reads the scanner's actual compact `fixtures[].sels` arrays (or expanded objects), not a guessed shortlist field. It filters on actual `p >= 0.80`, before selecting one market per fixture, and mirrors Home's market-relative strength and model/market outlier tests. Only priced, data-qualified, known-time upcoming fixtures are eligible; odds remain at least 1.16. No probability, odds, thresholds, provider data or accumulator price is generated. Home's phone-only league-display preference does not narrow these server-side cards; Australia remains excluded.

There is no mandatory 4-wins/3-goals/2-corners mix now. The approved goals/1X2/corner markets actually present in the two source collections are used; forbidden unders, double chance, team goals, cards, BTTS and Over 0.5 are not introduced. Cards show exact source odds, kickoff time and selection, with responsible-gambling wording. Up to nine rows on one 1080×1350 image; no multi-picture match-stat package.

New fixtures are preferred within each source. Still-upcoming previously shown selections may be reused if needed rather than using an invalid filler. The original morning key/topic are retained to avoid republishing an already attempted morning edition; later editions have distinct keys/captions. Previous stats posts do not consume the new-format four-post allowance, but all spacing/deduplication and unresolved-state protections still apply.

## News switched on, midday–midnight

The news live configuration is enabled, initial-preview bootstrap is disabled, and an existing non-expired news ledger was found before this change. No ledger was created/reset. Publishing still requires the existing repository live variable, durable reservation, Page identity preflight and exact public readback.

There are half-hourly opportunities from **12:00 through 23:30 SAST**, targeting **three unique stories per day**, at least two hours apart. Reel quiet windows, prediction/form-watch spacing and the shared unresolved-feed hold remain. With normal slot delivery, 13:30, 19:30 and 23:00 are eligible examples. These are opportunities/recovery, not 24 separate posts. The daily cap is three. Availability and external site access are not guaranteed; no invented/recycled story is used to satisfy a quota.

Scope: **EPL, PSL, LaLiga, Serie A, Bundesliga and France's Ligue 1** (the owner's “League One” is interpreted as Ligue 1, not England's third division). Sources include the existing official league/club sites plus BBC Sport and Sky Sports for explicitly relevant Premier League reporting. Press conferences/interviews, confirmed signings, team/manager updates and credible transfer reporting are eligible. Pure match reports, awards polls and monthly voting cards are not used to fill this news quota. A fair first article read per source precedes a second candidate, with the same shared 12-article cap. BBC native article IDs and relative same-host Sky canonicals are supported without relaxing URL/identity checks.

Rumours are allowed only from the explicitly approved journalism identities/hosts, must have source-body support and league context, and are headed **TRANSFER RUMOUR — UNCONFIRMED**. They are never presented as a completed signing. Every story links to the original source. Freshness, canonical identity, body corroboration, quote checks, source bounds and duplicate-story checks remain.

### Photos

The photo rights registry is empty. Therefore news uses **attributed text/link posts** until a genuinely reuse-cleared real photo is available. It does not copy article thumbnails, generate AI players, substitute a branded graphic or use the Mr2Odds logo. A future approved CC0/CC-BY asset still requires its hash, evidence, source association and credit; ownership of an official site or permission to delete infringements is not a licence. Text/link posts receive exact caption/publication readback; photo posts additionally require exact attachment identity.

## Daily clubs to watch

The optional 20:30 post reads verified, recent completed results already published by the app, without any football-data API request. Its separate app-only watchdog admission costs zero Highlightly quota. Up to 200 upcoming fixture-detail paths are materialised in one bounded sparse-checkout operation from the pinned data commit. Git may retrieve missing blobs from this same GitHub repository; there are no football-data API calls or per-fixture provider requests.

It lists up to five clubs with a latest-five unbeaten streak of at least four, scoring in five, or an Over-2.5 match-goal streak of at least four. All five results must be within 60 days, with the latest within 14 days. Fixture/team identity, dates, actual scores and competitive-result checks come from the existing app verifier. The list covers **available leagues worldwide**, not just the six news leagues, but is expressly **not an exhaustive global ranking**. Streak lengths are bounded to five and are not falsely labelled a club's full unbeaten record. No 78/80% model estimate is treated as match-history evidence.

If the available archive cannot support a list, the optional club post is not fabricated. This does not consume one of the three prediction slots.

## Verification status

Offline tests cover the new source priority/compact-array parsing, exact 80% boundary, partial cards, nine-row cap, market/outlier gates, source freshness, immutable slot identities, zero provider-quota admission, image/checkpoint/public-readback protections, news cadence/rumour labelling/text safety and factual streak derivation. Historical paused-format regression tests use explicit legacy configurations instead of asserting those formats remain live.

CI/source readiness is not proof of Facebook-visible publication. No old plan is force-resubmitted and no existing post is edited or deleted by this change.
