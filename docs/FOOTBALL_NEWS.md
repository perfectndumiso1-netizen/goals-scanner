# Isolated, preview-first football news

## Scope and current activation state

`football_news/` and `.github/workflows/football-news.yml` are independent of the existing stats/editorial/recap builders and timers. Existing workflow files, `automation/`, provider/model/settlement code, league coverage and posted content are not modified. News covers Premier League, LaLiga, Serie A, Bundesliga, Ligue 1 and PSL only; this does **not** narrow the existing 25-league stats coverage.

**Live news is disabled in `config/football-news.json`.** Offline synthetic tests alone do not establish real-source coverage. The credential-free PR source preview separately admitted one fresh Liverpool FC article on 2 November 2026; no Page publication was attempted. Other configured endpoints remain conditional on runtime validation; access/HTML/date/structured-data failures mean no story, not an invented substitute. No Facebook post is claimed from a successful build, source request or preview. No football-site requests or Page mutations are needed to run the tests.

Pull requests run a read-only `source-preview` job with no Page credentials, no state restoration/reservations and no live-state artifacts; its report and first eligible card are unpublished. On merge to main the new workflow prepares an unpublished preview. Its separate evening opportunities are 18:30 and 20:30 SAST, with a 45-minute admission window, at most two news posts per SAST day and at least two hours between news attempts. These are conservative initial **news-only** times, not changes to existing posting times. A missing story produces a report, not filler. New workflow push runs always preview; production runs are main-only.

## Evidence and bounded collection

Only the exact configured official league/club domains are eligible; a source name, third-party feed, search wrapper or article headline alone is insufficient. The reader requires:

* HTTPS; no URL credentials, custom ports or query/fragment tracking. At most two redirects within the same approved official host family; no cross-site redirect, access-error retry, provider key or quota fallback.
* A NewsArticle/SportsArticle/Article object, or explicit article-type OpenGraph metadata with a canonical link and original publication timestamp; matching article URL, timezone-aware original publication date within 12 hours, and substantial article body (structured data or a semantic article-content/main container).
* A short, supported news headline with topic overlap in the article. Speculative/rumour/betting/promo headlines and youth/women's stories that would be mislabeled as these men's leagues are excluded. Any quoted headline fragment must occur in the body; no new direct quotes, speaker identities, outrage or conclusions are invented.

At most six article reads across ten configured source listings by default; bounded HTML size and request timeouts. Give each league a turn before extra club sources; rotate the primary club source and league order daily so PSL/Arsenal/Liverpool do not permanently starve others. A site may have moved or may require JavaScript; it remains unverified and is skipped until its adapter is fixed and tested. Having a configured URL does not establish coverage. Article HTML/body is never republished. Retained evidence includes headline, source URL, publication/verification times and content SHA256. Internal source diagnostics may also show candidate article metadata (including unverified dates/titles and body character counts), clearly separate from admitted stories; these are not publication claims.

Caption: concise attributed headline, update attribution/date, topic-specific discussion question, original link and relevant news hashtags. No betting tips or changes to match analysis. No LLM/voice/AI-image dependencies.

## Photos and layout

The default is an original 1080×1350 Mr2Odds typographic card using the existing logo and fonts. It is not a fake player photo, scraped thumbnail, screenshot recreation or another page's branding.

`config/football-news-images.json` starts with **no licensed photos**. Existing reviewed player portraits are NOT imported: identity/kit approval is not copyright clearance. To add a rights-cleared local asset under `assets/news-photos/`, independently verify reuse permission, identity/context and licence; record an entry with:

* `source_id`, `path`, file `sha256`, `depicts`, `credit`;
* `rights_verified: true`, HTTPS `rights_evidence` proving the licence;
* `license` (`CC0` or `CC-BY-4.0`) and its exact Creative Commons `license_url`.

Do not set these fields just because an official site displays a photo or the Page owner likes it. File path/size/hash/licence checks must pass. Reuse only assets appropriate for that source and story, in current club context where a person is shown. Caption credits identify what is pictured, link the licence and, for CC-BY, identify cropping/overlay. Other licences need explicit adapter/legal review; never silently treat them as reusable.

## Durable publishing safeguards

Collection/preview receives no Page secrets. Live requires **all** of: reviewed config `live_enabled: true` with `allow_initial_preview_ledger: false`, the already-existing `FACEBOOK_FEED_PUBLISH` repository variable permitting publishing (read-only; never changed here), and a scheduled or explicitly publish-requested manual run. No new keys, permissions or repository variables are required.

Before enabling live: inspect an actual unpublished card/caption and `report.json` from this workflow, verify the official source/date/headline and any photo rights, confirm state restoration and the publication/readback path in tests. No source has been production-validated merely by this code being merged. Keep the gate off if no verified story is available. Do not use synthetic test/design stories for live validation.

The new workflow shares the existing feed concurrency group without editing the existing workflow or ledger. It restores shared feed history read-only and skips near other feed sends or unresolved shared attempts. Its own `mr2odds-news-state-v1-` artifacts hold reservations, caption/image hashes, evidence, slot ownership and receipts. Unknown/reserved news attempts block subsequent news. An absent/corrupt/unrestorable live ledger is a hard stop, never a reset or live bootstrap. Preview-only initialization is permitted for this new namespace before its first publication via `allow_initial_preview_ledger: true`. This flag must be switched off before the first live enable (configuration validation rejects both true). Keep it false thereafter, including when temporarily disabling publishing: missing history must never be replaced by a new preview seed.

Reservation artifact upload must succeed BEFORE sending. Send is one single-photo creation attempt, after Page identity preflight, ownership/hash/freshness/expiry checks. A short-lived plan expires in five minutes. Locally save unknown status before the request. Mark published only after Meta acknowledges post/photo IDs and readback verifies the Page post, exact caption, publication flag and exact attached photo ID. Missing IDs, mismatches, timeouts and lost responses retain an unknown/reserved block; no blind resend, manual replay, reset/bootstrap, fallback text post or recovery dispatch. An operator must inspect the original Page and receipts before resolving an uncertain attempt. Existing posts are never edited/reposted.

This is conservative at-most-once behavior, not a promise of exactly-once delivery over a network. If the final artifact upload fails, the earlier reserved checkpoint still blocks another attempt. News history is not silently pruned; inspect before the 30-day artifact retention expires, and stop live if valid history is unavailable. Missing artifacts after prolonged inactivity must not be bypassed with a preview reset.

## Run and inspect

```sh
python -m football_news.cli source-preview  # no durable state or Page operations
python -m football_news.cli prepare
python -m pytest tests/test_football_news.py -q
```

Local prepare is preview-only by default. Output under ignored `tmp/football-news/`: `news.jpg` and `caption.txt` if a story qualifies; `report.json` always on a normal completed prepare. A `no_fresh_verified_unique_story` report is **not** a source-ready/live-success claim. GitHub artifacts preserve the preview/report for seven days and separate durable state for thirty days. Do not upload credentials or raw provider/Page response bodies.

All test news is synthetic. A local design preview, if shown, is explicitly labeled fictional and is not evidence of real news collection or Facebook delivery.
