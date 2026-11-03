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

Rumours are allowed only from the explicitly approved journalism identities/hosts, must have source-body support and league context, and are headed **TRANSFER RUMOUR — UNCONFIRMED**. They are never presented as a completed signing. Public captions are one informative paragraph (30–85 words) of verified story details, normally two or three complete sentences. There is no separate headline, engagement question or hashtag footer. A headline-only/insufficient-detail story is skipped rather than padded with invented facts. Sentences retain source order and are grounded in the verified article; generic rich-text blocks are supported as well as HTML paragraphs and structured article bodies. No URLs, link posts, “according to” or public source boilerplate. Sources, canonical URLs and evidence remain internal. Freshness, canonical identity, body corroboration, quote checks, source bounds and duplicate-story checks remain.

### Photos

Production now acquires **the verified article's declared primary photograph** (JSON-LD/OG), rather than restricting selection to a local CC/reuse-cleared registry. No image search, unrelated stock, AI image, branded substitute or Mr2Odds logo. The report must be current (within 12 hours); the photo is selected for its association with that report, not falsely described as taken today. If no suitable primary photo can be acquired, try the next verified story; **never fall back to a text/link post**.

Acquisition is bounded to four downloads per preparation, at most two declared candidates per story, 8 MiB per image, established publisher/CDN HTTPS hosts and public DNS addresses only. Redirects are revalidated; HTML/SVG, tiny/generic assets, animated or excessive-pixel images are rejected. No authentication, paywall bypass, watermark removal or credit cropping. The full image is retained, with orientation/size normalization only. The owner requested editorial use and accepted the risk: this is recorded as **licence not verified**, never as a fabricated licence or permission grant.

Internal durable evidence includes the article/image URLs, article publication date, selection basis, original and outgoing image hashes. Reservation ownership, five-minute plan expiry, hash checks, a single creation attempt and exact caption/photo-attachment readback remain. The send gate also refuses older link-only plans under the new configuration; it does not reset or resend existing reservations.

## Daily clubs to watch — APIs, not upcoming fixtures

The optional 20:30 list now uses documented Highlightly **`leagues`**, **`standings`** and **`last-five-games?teamId=…`** endpoints. It never reads upcoming app fixtures/detail blobs or requires a club to play today. No API-Sports reactivation, Kickoff activation, new keys or paid plan. This is factual editorial results analysis, isolated from Advisor/prediction models.

Discovery checks the Free plan and account headers, paginates the complete available league catalog (up to 14 pages; an incomplete/changed catalog is refused) and caches it for seven days, with a fresh first-page/plan check on reuse. Daily screening rotates across **four distinct countries' domestic leagues**, selecting up to two standings leaders per league. Youth, national and friendly contexts are excluded. Up to five qualifying clubs are sorted by actual latest-five points, goal difference and goals, with at least three wins. The caption states its screened sample: it is **not an exhaustive worldwide best-club ranking**. The free account's available coverage is not assumed to include every league or to permit every new route until actual responses verify it.

Each club needs exactly five distinct, identified, completed competitive results within 60 days, latest within 14 days. Dates must be timezone-aware. Missing scores, mismatched teams, future matches, AET/penalty-only scores and unsupported histories are not guessed. Full unbeaten runs beyond five are not claimed. Failure of access, quota or required schema stops preparation; no other account/provider/key is tried.

The existing durable shared **100-request/UTC-day** Highlightly ledger, cooldowns and workflow mutex remain authoritative. Club-watch admission now checkpoints a conservative **28-request** preparation hold before provider access, releases it only in that run's memory and checkpoints actual/header-based usage afterward. A hard kill leaves the hold spent; no subsequent run refunds it. Transport separately caps this preparation at 28 requests and still permits the valid 100th request, never a 101st. Prediction slots remain app-only, zero-provider-quota. Missing verified form skips only the optional club post, not a prediction slot.

## Verification status

Offline tests cover the new source priority/compact-array parsing, exact 80% boundary, partial cards, nine-row cap, market/outlier gates, source freshness, immutable slot identities, zero-quota prediction admission, bounded shared-quota club admission, image/checkpoint/public-readback protections, news cadence/rumour labelling, article-photo selection/transport, standalone caption safety, documented form routes, catalog pagination, finished-result identity, point/streak derivation, access stops and crash-debit retention. Historical paused-format regression tests use explicit legacy configurations instead of asserting those formats remain live.

CI/source readiness is not proof of Facebook-visible publication. No old plan is force-resubmitted and no existing post is edited or deleted by this change.

## Explicit single-story publication

An owner-requested immediate example can use the news workflow's `workflow_dispatch` with `publish=true` and an exact approved `story_url`. This verifies only that article and its primary photo and records a separate URL-bound manual reservation. Only this explicit main-branch live dispatch can operate outside normal news timing/quiet windows; daily caps, news/feed spacing, source freshness, duplicate and unresolved holds, durable reservation, expiry/hash checks, one creation attempt and exact readback all remain. The same exact URL must be present at send. Empty input preserves the existing schedule and automatic selection; no old preview plan is replayed.

The paragraph format applies to future preparations only. It neither edits nor republishes the already verified Harry Kane Facebook post. Old prepared captions fail the existing current-format send check instead of being silently rewritten/resubmitted.

## Selective short source links and explicitly requested reposts

The owner subsequently authorized links where useful. Ordinary photo news remains one full paragraph without links; credible rumours now get a short source link, and an explicit manual request may opt in for another story. The link is appended inline as `Read more: https://is.gd/…`; it is not a link-only post. Only genuine is.gd URLs are accepted. One bounded unauthenticated creation request is allowed if no known/cached link exists; no new API keys, paid account or fallback service. Its direct redirect must exactly match the verified original article at acquisition and again before Facebook creation. On an error, changed destination or interstitial, publication stops rather than inventing/truncating a URL or silently pasting the long one. Origin, verified redirect, outgoing caption/hash and cached link remain internal evidence.

A `repost_of` manual input authorizes one revised copy of that exact already-published, readback-verified article. It does not edit/delete the original. The prior ID, canonical story, verified status and original caption hash must match; the new caption must differ. Only the source copy's duplicate/news-interval restriction and manual timing are waived for this explicitly requested replacement example. Other duplicate stories, daily cap, shared-feed spacing, every unknown/reserved hold, media/hash/expiry checks and single-send/readback protections remain. The original post is read back again before a new creation. A recorded repost cannot be requested again for the same original; ambiguous attempts are never automatically resent.

The same existing main-branch workflow additionally accepts the exact `football-news-manual` repository-dispatch event with `client_payload.publish=true`, an approved `story_url`, optional prior `repost_of` and `include_source_link=true`. This uses GitHub's existing contents-authorized repository-event interface rather than requesting broader Actions permissions. It retains the master variable, trusted branch/repository scope, workflow mutex and existing durable news namespace. Wrong events, absent/false publish flags and ordinary pushes cannot select/publish a manual story.

The requested Kane paragraph is reviewed editorial prose with explicit supporting excerpts. Each excerpt must still occur in the freshly fetched primary article; missing evidence makes the paragraph unavailable. The real shortened Kane source URL is https://is.gd/qsuiYP (created and followed to the exact Bundesliga article during implementation); the production runner independently rechecks it before use. This is readiness evidence, not proof of a Facebook repost.
