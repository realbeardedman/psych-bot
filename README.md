# Brain Receipts (@brain.receipts)

Everyday psychology on Instagram: two carousels a week (Tue/Fri, catch-up the next day), each about one well-documented psychological effect.

- **Content:** `effects.json` holds 81 curated effects with their original study and source. The study slide is rendered from this file word for word; the text model only writes the hook, an everyday example, the explanation and tips. Generated text that contains numbers not found in the source material, or touches clinical topics, is rejected.
- **Text:** Google Gemini (second attempt after a pause), fallback Cloudflare Workers AI with a stricter minimum score.
- **Image:** Cloudflare Workers AI (FLUX), photo-style, marked "AI image" on the cover and in the caption. Cover: dark, full-bleed photo, condensed headline (Anton, SIL OFL) with the payoff in coral.
- **Slides:** 7 slides, 1080×1350: hook → name → you've done this → the study → why → how to use it → question.
- **Safety:** publishes only from `publish_repo` and only to `IG_EXPECTED_USERNAME`; reservation in `state/posted.json` before upload; at most one post per day and two per week (`schedule_plan.py`); scheduled runs only with `AUTO_PUBLISH=true`.

## Setup
Secrets: `GEMINI_API_KEY`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `IG_ACCESS_TOKEN`, `IG_USER_ID`
Variables: `IG_EXPECTED_USERNAME`, `AUTO_PUBLISH` (`false` until the first test runs look good)
Settings → Actions → General → Workflow permissions: Read and write.
The repository must be public (Instagram fetches carousel images by URL).

Modes (Actions → Psychology carousel → Run workflow): `testlauf`, `posten`, `startpaket`, `warteschlange_posten`, `verbindung_pruefen`.

## Niche (since 13 Dec 2026)
- Brand core: **myth checks** – viral "psychology facts" debunked with the study as the receipt (`kind: "myth"` in effects.json, 15 curated myths).
- Fixed themes: **shopping** and **work** (`theme` in effects.json).
- Regular posts rotate myth → shopping → myth → work. Season effects and the Friday news hook come first and do not shift the rotation.

