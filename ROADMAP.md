# Roadmap

## Pilot exit criterion

Track 10 distinct active verified paying DiRouter customers. Preserve the pilot identities, referrals, attribution and verified external transaction history across later releases. Obtain documented wholesale terms, model rights, a receipt verification channel, and written approval for AVAY to accept independent payment.

## Wholesale onboarding

1. Obtain sandbox and production credentials and the official capability contract. Verify central wallet funding, provider account/key management if supported, metering units, settlement reporting, rate limits, data retention and commercial obligations.
2. Extend `ProviderAdapter` with typed results for wholesale operations, support a second implementation without changing customer records, and test failure behavior. Replace pilot-only management links with capabilities exposed by the verified adapter. Keep direct checkout history as provider activity.
3. Add the merchant checkout integration and authenticated callbacks. Independently query the merchant transaction and verify customer intent, amount and merchant account before calling reconciliation. Validate partial refunds, chargebacks, already-spent refunds, reconciliation exceptions and audit review before public activation. Activate billing in a gated release only after sandbox, isolated live tests and commercial approval.
4. Roll out gateway authentication. Issue high-entropy AVAY keys with a public identifier and protect private key material. Store a keyed digest, show the secret once, and implement scoped revocation, per-customer rate limits, spending limits and request validation.
5. Route only documented and verified endpoints. Start with model discovery and one inference route. Reserve credit first, account for streaming usage and incomplete streams, and finalize against exact usage and price-rule versions. Persist minimal metadata, no prompts by default. Test concurrent billing, cost limits, timeout outcomes, retry behavior, failover and abuse handling before enabling each public route.

## Prior to public availability

Use a provisioned host and approved domain, publish the operator's identity and contact, protect admin access with edge MFA, schedule and verify backups, configure redacted monitoring, verify Telegram and any DiRouter API integration using authorized credentials, and add a supported release and rollback rehearsal.
