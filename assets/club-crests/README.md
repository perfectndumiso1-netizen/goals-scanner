# Club crest artwork

Genuine club-identity artwork for football comparison cards, video covers and match slides.

- `manifest.json` pins country, club name, explicit aliases, source blob URL and SHA-256 for every local PNG.
- **499 clubs across 43 countries**, expanded from 129 clubs in six countries. This is a bounded collection, not universal club coverage. The existing 512-entry safety limit remains.
- Original European PNGs: `luukhopman/football-logos`. Additional worldwide club SVG originals: `JoseArroyave/football-logos`, rasterised once into local transparent PNGs. The source Git blob URLs and output hashes are recorded per file. National-team/competition artwork was not selected as club artwork.
- Bundled PNGs are aspect-preserving and at most 256×256. `club_crests.py` checks their path, format, dimensions, size and hash. No SVG renderer or new dependency is needed in production.
- Country plus exact normalised, reviewed aliases are required. Country spelling aliases such as Turkey/Turkiye are explicit. No fuzzy matching or cross-provider numeric-ID conversion.
- For missing local artwork, `crest_sources.py` can prepare a genuine public Livescore PNG **before rendering**, from an app fixture matching **both club names, country and kickoff**. Its `fixture_badges` paths come from that specific matched Livescore event; the legacy global name-only badge cache is not accepted as identity evidence. Arbitrary URLs, redirects, foreign provider IDs, invalid/oversized responses, empty images and ambiguous fixtures are refused. Positive/negative caches are bounded and disposable; they are not publication-state evidence.
- Prepared artwork is scoped to one rendering operation and shared by all four comparison cards and the video cover/match slides. Renderers remain offline. The public image request carries no football API key or Facebook credentials and consumes no football API allowance.
- Unknown/corrupt artwork leaves the real club name visible without another club's crest, an app logo, a flag or an invented badge. Slide filenames are never trusted as cached club identities.
- Source mirrors are not independent proof of a club's permission or a blanket commercial licence. Logos/trademarks remain with their owners. Use is for factual club identification, not affiliation or endorsement; the project owner remains responsible for permitted visual use. Provenance is internal, not a source/assessment footer on public artwork.

New bundled clubs and rebrands require reviewed source artwork and an updated manifest. Never substitute a similarly named club.
