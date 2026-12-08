# Cambodia source fallback review — 2026-12-08

## Scope and safety
- Staging-only proposal. No production workflow, secrets, Telegram credentials, live state, or deployed runtime were changed.
- Continue honoring publisher `robots.txt`; do not proxy, disguise, or bypass restrictions.
- Google News and AKP robots restrictions remain policy constraints, not defects to work around.

## Existing source coverage found in `main`
- `sources.py` already defines official Telegram channels `mefcambodia` (MEF), `modgovkhm` (Ministry of National Defence), and `ministryofinformation`.
- Existing Telegram public-web reader `web_reader.py` reads public channels using `https://t.me/s/<username>`; no Telegram API session is needed for public channels.
- Existing one-time migrations already add Ministry of Information and multiple official channels for legacy state, but the inspected migration blocks did not explicitly guarantee MEF and MOD for older states with a non-empty channel list and no prior channel-seed metadata.
- Existing Cambodia topic feed list already includes the main Cambodian publishers (Fresh News, AKP, DAP, Kampuchea Thmey, Thmey Thmey, Koh Santepheap, Post Khmer, CNC, Khmer Times, Cambodianess, CamboJA, CC Times, Jianhua Daily). Do not duplicate these as new feeds.

## Verified candidates
- **RFI Khmer — `@RFI_Km`**: public Telegram channel page identifies itself as the official RFI Khmer channel, links to `rfi.fr/km/`, has a Telegram verification mark, and carries Khmer-language Cambodia and international reporting. It is supplementary editorial coverage, not an official Cambodian government source.
- **Koh Santepheap Daily — `@kohsantepheapdaily`**: public Telegram channel has a verification mark, identifies the publisher, and links to `kohsantepheapdaily.com.kh`. A separate public channel monitor showed posts dated 2026-12-07, including Cambodia policy/economy and border-adjacent topics. It is an existing publisher in the RSS/site source list; Telegram is an additional delivery path, not a new publisher.
- External public checks: `https://t.me/s/RFI_Km`, `https://t.me/s/kohsantepheapdaily`, and the publisher links. Both channels contain mixed topic content, so existing Cambodia topic relevance filtering remains necessary.

## Staging changes in this PR
1. Add `@RFI_Km` and `@kohsantepheapdaily` to `DEFAULT_CHANNELS` as non-official media sources.
2. Add one-time legacy-state migrations for `mefcambodia` and `modgovkhm`, ensuring older state files receive the two important official channels without duplicates.
3. Add one-time migration for both Khmer media channels for existing states.
4. Add a regression test that loads a legacy non-empty state twice and checks all four channels exist exactly once.

## RSS decision
- No new RSS endpoint is added in this PR. MEF website feed endpoints could not be verified as working/accessible from the available checks.
- Existing RSS/source autodiscovery remains in place for currently configured publishers.
- Khmer Times `/feed/` has conflicting third-party health reports (working historically vs. non-responsive since 2026-12-03); do not treat it as a verified fallback until the bot's own source probe confirms HTTP, robots permission, valid RSS parsing and fresh items.
- Do not add a general French RFI RSS to the Cambodia-only feed: it is a broad international feed, not a Khmer/Cambodia-specific feed, and could create noise.

## Acceptance gates
- CI must pass on this branch/PR.
- Confirm the added channels are polled in a test run with the public web reader and that RFI items are filtered correctly for the Cambodia topic.
- No production deployment or state mutation is authorized by this PR. Merge/deploy is a separate decision after test evidence.
