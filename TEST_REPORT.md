# AVAY test report

## External checks

The official DiRouter landing rendered and showed direct checkout, developer examples, and per-customer account features. Its `/docs` and `/models` browser routes redirected to sign-in. The read-only request to `https://ai.apiconsole.ir/api/v1/models` returned JSON HTTP 401, `invalid_api_key` and a missing key message. There was no authorized credential for live catalog discovery or inference. No payment, prompt, provider account creation, or customer transaction was submitted during verification.

The connected Cloudflare account showed no configured Hyperdrive connections and reported a paid-plan requirement for Containers. No production AVAY or Telegram endpoint was tested.

## Isolated automated checks

The suite uses temporary databases and test-only Telegram identities. Telegram delivery and authenticated DiRouter discovery use explicit mocks. See CI for the run status and the [deployment guide](DEPLOYMENT.md) for release checks that require real credentials and a public HTTPS origin.

| Check | Result |
| --- | --- |
| PostgreSQL 17.12 and SQLite | 23 automated cases passed, including database-paired cases and a currency/markup unit case |
| Telegram | Registration, retry deduplication, menus, referral attribution, support privacy, purchase claims and outbox retry were exercised with fake update payloads and a delivery mock |
| DiRouter | Auth enforcement was observed on the real model route; catalog payload validation, removal and credential encryption were tested with a mock |
| Financial safety | Concurrent callback replay and debits, immutable entries, normalization, insufficient funds, full refunds and usage charge idempotency passed |
| Admin and acquisition | Role restrictions, CSRF, secret handling, payment evidence, duplicate receipts, reversal, KPI and owner-only claim pause passed |
| Chromium | Actual 390 px and 1,440 px viewports on both databases. Navigation, Persian RTL, catalog search, reduced motion, light and dark mode, admin sign-in and finance navigation passed |
| Static validation | Ruff, formatting and shell syntax passed locally. The PR workflow additionally builds the image and validates the Compose setup |

No real customer identities, purchases or usage records were created. Authenticated DiRouter, live Telegram and public HTTPS still require separate acceptance checks.
