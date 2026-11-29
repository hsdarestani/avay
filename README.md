# AVAY · آوای

AVAY is a Persian marketplace and onboarding service for developers using AI APIs. During the pilot, customers open an individual DiRouter account, buy directly from DiRouter, and connect with their own DiRouter key. AVAY helps them get started and records real provider purchases reviewed by an operator. The pilot target is 10 distinct verified paying customers.

## Start locally

Use Python 3.12. Local development uses SQLite. Production uses PostgreSQL 17.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
python -m avay.cli create-admin owner
uvicorn avay.main:create_app --factory --no-access-log
```

Open [the landing page](http://localhost:8000) and [the admin panel](http://localhost:8000/admin). Set `PUBLIC_URL` to the exact browser origin if it differs. Copy `.env.example` to `.env` for Compose. For a direct local process, export values in your shell. The application does not read dotenv files directly.

## Surfaces

| Surface | Pilot behavior |
| --- | --- |
| Persian web landing | Search, categories, source-attributed model rates, package prices in toman, integration examples, policies, and tracked Telegram entry |
| Telegram | Registration, profile, onboarding, purchase claims and history, models, links to provider wallet/keys/usage, referrals, support, and announcements |
| Admin | KPI, attribution, customers, purchase review, support replies, catalog curation, encrypted catalog credential, audit records, financial records |
| Shared backend | Provider adapter, outbox, and internal wallet, ledger, pricing, usage and reconciliation services |

## Verification

```bash
python -m pytest -q
python -m ruff check avay migrations tests
python -m ruff format --check avay migrations tests
```

Set `AVAY_TEST_POSTGRES_URL` to a **dedicated local or CI PostgreSQL cluster** using an account with database creation rights. The suite creates and deletes its own randomly named databases there. For actual Chromium, install it with `python -m playwright install chromium` and set `AVAY_TEST_BROWSER=1`. An installed executable can be specified with `AVAY_TEST_CHROMIUM`.

## Operator documentation

- [Architecture](ARCHITECTURE.md) and [roadmap](ROADMAP.md)
- [Deployment](DEPLOYMENT.md) and [security](SECURITY.md)
- [DiRouter integration](PROVIDER_INTEGRATION.md)
- [Admin guide](ADMIN_GUIDE.md) and [test report](TEST_REPORT.md)
