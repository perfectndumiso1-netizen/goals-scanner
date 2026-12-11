# Mr2Odds free AI research engine

## Non-negotiable operating rules

- No OpenAI, Gemini, or other paid inference API.
- No AI API key or AI-provider secret in Android, Supabase, or GitHub.
- Use downloadable open-weight models; benchmark Qwen and Gemma before selecting a production model.
- Kaggle free GPU notebooks are optional batch compute, not a 24/7 service. Jobs must remain queued when a GPU session is unavailable.
- GitHub Actions schedules collection, validation, and publication within the repository's free usage limits.
- Supabase is the durable queue, evidence, article, and version store.
- The existing Android app continues to read published JSON from the `data` branch. Android must not connect directly to Supabase or hold server credentials.
- Preserve the existing fixture identity: `date|country|home|away`. Never create a parallel fixture ID.

## Pipeline

1. Synchronise fixtures using the existing fixture ID.
2. Queue eligible upcoming fixtures in Supabase.
3. Collect reputable club, competition, federation, RSS, and established journalism sources.
4. Store source URL, publication time, retrieval time, canonical URL, content hash, and verification state.
5. Build a compact, source-attributed evidence packet for each fixture.
6. Run the selected open-weight model in an available Kaggle GPU session.
7. Validate article structure and every factual claim against collected evidence. Never invent quotes, injuries, lineups, or statistics.
8. Save the article and a version-specific source map in Supabase.
9. Publish safe, approved article JSON to the existing GitHub `data` branch.
10. The existing Android News section displays the article and its sources.

## Article evidence labels

- Verified: supported by an official source or sufficiently corroborated evidence.
- Reported: attributed to a named reputable publisher but not independently confirmed.
- Conflicting: credible sources disagree; present the disagreement, do not choose arbitrarily.
- Unavailable: no reliable evidence found. Do not fill the gap with a model guess.

Confirmed starting lineups must only be described as confirmed when an official source has published them. Predicted lineups must be labelled as predictions.

## Phase gates

- Phase 1: schema hardening and secure Supabase access.
- Phase 2: fixture synchronisation and durable queue.
- Phase 3: source collection, canonicalisation, deduplication, and evidence storage.
- Phase 4: Qwen/Gemma benchmark and Kaggle execution proof-of-concept.
- Phase 5: grounded article generation, validation, and versioning.
- Phase 6: publish article JSON to the existing `data` branch.
- Phase 7: integrate article content into the existing Match Center News section.
- Phase 8: end-to-end tests, real-fixture audit, and release build.

No phase should silently weaken the existing betting model, scanner, fixture identity, or Android navigation.
