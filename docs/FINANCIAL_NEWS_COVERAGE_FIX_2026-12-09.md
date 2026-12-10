# Cambodia development-finance coverage — rebased 2026-12-10

## Production evidence

The 9 December ADB Siem Reap financing alert was delayed, not permanently missed: the official ADB item was collected but dropped as too old, while a Cambodian publisher copy was eventually sent after AI relevance evaluation recovered. Other copies were then correctly deduplicated.

The original date-only timestamp issue has since been addressed on `main` by the unified `effective_published_at` handling (PR #315). This rebased change therefore does not reintroduce a separate ADB/World Bank feed-lag allowance or alter the new timestamp model.

## Scope of this change

- Strengthen deterministic fallback when AI providers are unavailable for major development-finance announcements and macroeconomic updates concerning Cambodia.
- Require a recognized development-finance signal plus a multilateral institution or a substantial amount; use Cambodian province/city markers only together with that qualified finance signal.
- Recognize the World Bank productivity/jobs headline pattern while requiring an independent Cambodia relevance signal.
- Expand English, Thai and Chinese discovery queries for ADB, AIIB, World Bank and JICA development-finance coverage.
- Add regression tests for unrelated countries, local microfinance/small grants, Cambodia development-finance announcements and World Bank macroeconomic updates.

## Deliberately unchanged

- The unified timestamp model from PR #315.
- Event deduplication, Telegram delivery, secrets, schedules and production runtime.
- robots.txt handling; no attempt is made to bypass source restrictions.

## Rollout

This branch is based on the latest `main`. Merge and production rollout remain contingent on the current CI gate and independent review passing.