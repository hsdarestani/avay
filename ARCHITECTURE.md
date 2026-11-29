# AVAY architecture

The pilot is a modular FastAPI application with PostgreSQL in production and SQLite for local development. Persian landing and administration pages use server-rendered Jinja templates and shared Vazirmatn assets. Keeping both surfaces in the same application gives forms, sessions and the catalog a single origin. A separate process consumes the PostgreSQL outbox.

```mermaid
flowchart TD
  land["Landing and admin UI"] --> app["FastAPI"]
  tg["Telegram updates"] --> app
  app --> pg[("PostgreSQL")]
  pg --> worker["Telegram outbox worker"]
  worker --> bot["Telegram Bot API"]
  app -. catalog only .-> upstream["DiRouter"]
  customer["Customer SDK and browser"] --> upstream
```

## Ownership of data

| Module | Responsibilities |
| --- | --- |
| Authentication | Argon2id password verification, opaque sessions, expiration, Origin and CSRF checks, roles and rate limits |
| Acquisition | Telegram identity, first-touch campaign and referral, assisted cases, purchase claims, manual provider evidence and KPI |
| Provider and models | Adapter contract, validated catalog discovery, encrypted credentials, visibility, sourced pricing, sync history |
| Support and notifications | Customer-scoped tickets, operations replies, configurable announcements, webhook deduplication and an outbox |
| Finance | Integer rial wallets, ledger, gateway intent state machine, reconciliation, refunds, usage charging and immutable pricing versions |
| Web and admin | Persian server-rendered pages, landing and entry events, role-checked operations, dashboards, readiness |

## Pilot purchase and KPI

```mermaid
stateDiagram-v2
  [*] --> Pending
  Pending --> Verified: Operator confirms payment
  Pending --> Rejected: Evidence fails verification
  Verified --> Reversed: Provider confirms reversal
```

A unique provider transaction and one provider account per customer constrain double counting. A customer contributes once while they have at least one still-verified purchase. The purchase record captures local operator, provider identifiers, observed amount, payment day and evidence notes. Payment stays with the provider. A claim never credits a wallet. Operator review, audit and customer notification are committed together.

Landing visits are server-observed page views with throttling. Starts refer to Telegram `/start` updates. Attribution is first-touch when the Telegram customer is created. An invitation counts when a different user starts from that link. Conversion is distinct paying customers divided by registrations. Activity means Telegram interaction during the prior 30 days. Retention is the share of registrations older than 30 days that interacted during that period. Daily and Gregorian month boundaries use Asia/Tehran.

## Financial invariants

All internal monetary columns use integer rial. Toman inputs multiply by 10 and outputs divide exactly by 10. Catalog Hosh prices are a different unit. The wallet changes inside a transaction protected by a row lock, a nonnegative constraint, a unique idempotency key and an append-only entry. Reconciliation authenticates intent identity, currency, amount and gateway references in the caller contract. Insertion of the verified event, the payment state update and movement of funds share one transaction. The application supports full refunds in the internal state machine. If the balance cannot absorb a refund, the transaction rolls back for future operational review.

Wholesale charges and markups are tied to immutable, effective-dated pricing rules. Token quantities are multiplied by the rial-per-million rates and rounded up to a rial. Basis-point markup is rounded up separately. Usage records store counts and prices without AI prompts. Gross usage margin is the retail charge minus measured wholesale cost. Direct provider checkout volume appears separately from future AVAY usage sales and margins.

## Gateway boundary

The pilot supports direct customer calls to DiRouter. It registers zero customer-facing inference, API-key issuance, payment or refund endpoints. Integrate a new provider adapter and authenticated payment gateway before exposing the future reseller interface. [Roadmap](ROADMAP.md) details the gates.
