# Targeted club-crest and video-standing repair — 2026-11-02

## Scope

Only the requested missing club artwork and standings lookups. No workflow, schedule, market/model, music, upload, deletion, Facebook transport, quota-accounting, reservation, expiry, unknown-send or news-enablement changes. Published posts are not edited or replayed.

## Club artwork

The comparison cards and covers previously had only 129 local crests in six countries. Video match slides bypassed those assets, accepted downloads based on byte length, reused `h1.png`/`a1.png` without checking club identity, and copied the Mr2Odds logo when a badge failed.

- 497 pinned genuine club PNGs in 43 countries, including teams in the wider editorial scope and current app fixtures. Original 129 image files retained unchanged; explicit aliases corrected where needed.
- Offline assets first, then optional public Livescore image preparation from an existing app fixture with both names, country and kickoff matched. No sports API request or key is added.
- The app export adds `fixture_badges` from its already matched Livescore event. Existing app badge fields/cache are unchanged; the new artwork fallback refuses the legacy country-ambiguous name-only cache. Until the normal scanner exports this additive evidence, unknown local clubs omit the fallback rather than risk a wrong crest. No Android code, identity or refresh behaviour changes.
- Four comparison pictures share prepared artwork, as do portrait cover and video slides. The image CDN is fixed, paths are restricted, redirects refused, PNG dimensions/bytes checked, and caches bounded. Artwork failures do not change posting state.
- A failed lookup no longer becomes the app logo or a previous match's badge. Portrait club crests are padded, not stretched into the circular video slot.
- Published-ID, raw/serialized shortlist-key and kickoff-based fixture matching retain country isolation and reject conflicting explicit identity fields.

This is not a promise of every club crest forever. If neither verified local artwork nor the matched app fixture supplies a usable image, the real name remains without a substitute. The external CDN fallback is unit-tested with mocked responses; sandbox tests do not establish its live availability on a production runner.

Artwork provenance and trademark/licensing limitations remain documented in `assets/club-crests/README.md`. No AI-created club crests or new production SVG dependencies.

## Standings

Use the existing app league tables; preserve the app's numbers rather than estimating ranks or adding parallel API requests.

- Country-qualified, reviewed club aliases: Newcastle/Newcastle United; Volos NFC/NFC Volos; Guimaraes/Vitoria de Guimaraes, among others.
- Explicit competition display aliases such as Spain's Segunda División/LaLiga 2 and country spellings such as Turkey/Turkiye.
- Remove country-free/substring league substitution. A cup is not silently relabelled as a domestic league.
- Preserve source identities when multiple files share a display label, e.g. J1 League. Use the matched fixture's `LS:` division; conflicting tables remain unavailable rather than choosing the last file arbitrarily.
- Keep a verified club row when only its opponent is missing. Ambiguous/malformed rows do not produce ranks. Missing data says “Standing unavailable in current data”, not the false assertion “No league table published for this competition”.

### Read-only app-data check

Audited the 48 primary/watchlist candidates in the published app snapshot generated **2026-11-02 10:56**, against downloaded app league files. The previous implementation resolved both club standings for **43/48**; the repaired lookup resolves **48/48**, without sports API requests. The five recovered pairs were:

- Atromitos — Volos NFC
- Valladolid — Leganes
- Newcastle — Everton
- Genclerbirligi — Alanyaspor
- Gil Vicente — Guimaraes

These are candidate-data checks, **not claims that all 48 were selected, filmed or published**. App tables remain the existing reconstructed app tables, not a newly independently verified official-table provider. No football API fallback was needed for this audited missing-standing set. Full downloaded datasets stay ignored under `tmp/crest-standing-audit/`.

## Regression protections

`tests/test_club_artwork_repair.py` covers source identity, country/date/time mismatches, ambiguous fixtures, public image validation/cache/failure, no credential forwarding, shared renderer contexts, overwritten stale slide badges, no app-logo fallback, actual alias failures, cross-country/substring/cup rejection, partial rows, conflicting table sources and honest unavailable text.

Only four video declaration pins were refreshed for this authorised repair: `fetch_badge`, `fixture_for_pick`, `build`, `render_pick_evidence`. Every other protected declaration—including pacing, music, market selection and media handling—retains its previous hash. File-level pins were refreshed only for `shortlist_reel.py` and `reel_insights.py`. The synthetic four-club standings fixture's out-of-range seventh position was corrected to fourth to exercise valid rank validation.

The workflow hash remains `f73083276464185f631416f58e051d5fae3f26685120398c7eda396ba62000a9`.

Final local validation: **1,716 passed, 1 skipped, 8 subtests passed** (`leagues/tests tests tennis/tests`, 91.31 s); **79/79 independent timer tests passed**. All 497 bundled PNG hashes/formats/dimensions and country-qualified aliases validated. No external football API or Facebook publication was used for these checks.
