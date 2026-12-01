# V7.7 Football Intelligence
- Team Intelligence: four/six-axis radar, comparison, home/away WDL, goals, recent form, 60+ metric schema, source/date/sample size, missing values null. League-relative normalization; no invented ratings.
- Role Intelligence: 40+ role taxonomy, positions vs roles vs duties, animations, basketball/baseball analogies, role-specific metrics, lineup compatibility, recommendation. No unvalidated prediction coefficients.
- Football Banter: GOAT vote, normalized custom weights, sourced career stats, comments, memes, historical XI, quiz, rule-based referee. Local prototype is not global voting. Shared features require isolated storage, rate limits, reporting, moderation, safe text rendering and privacy controls. No paid AI API.
- Academy: Traditional Chinese, beginner/pro modes, mobile and accessibility.
- Release gate: independent free service only, verify quota, CI and mobile browser tests, existing V7.5/V7.6 untouched, no shared prediction database writes, no deployment before tests pass.

## RC1 preview gate
- Deploy only an independently pinned, CI-passing revision; do not merge into main or V7.6.
- Free Render service only after confirming shared account usage and spending settings. No paid resources or database provisioning.
- Set MATCHDAY_CLOUD=1; leave BANTER_SUBMISSIONS_ENABLED and GOAT_CLICKS_ENABLED off, and omit database/secret values until independent production storage and permissions are tested.
- Check /api/ready, /api/health edition 7.7-rc1, /api/preview-status, navigation, prediction regression, and mobile pages after deployment.
- Preview limitations: historical role examples, illustrative animations, missing event data N/A, local learning records, pending legal audio/image assets. No validated quantitative position ranking yet. Do not label configuration status as database connectivity.
