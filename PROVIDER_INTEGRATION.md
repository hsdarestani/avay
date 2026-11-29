# DiRouter integration

Public sources observed on 2026-11-29, Tehran time.

- [Official landing and examples](https://ai.apiconsole.ir/)
- [Public models and rates section](https://ai.apiconsole.ir/#models)
- [Public package pricing](https://ai.apiconsole.ir/#pricing)
- [Provider sign-up](https://ai.apiconsole.ir/register)
- [Provider connection guide](https://ai.apiconsole.ir/docs), which redirected to sign-in during unauthenticated inspection
- [Provider full model catalog](https://ai.apiconsole.ir/models), which also redirected to sign-in

| Capability | Confirmed evidence | AVAY behavior |
| --- | --- | --- |
| Developer API | Public example uses `https://ai.apiconsole.ir/api/v1` and Chat Completions. Public copy describes Responses and streaming. | Python, JavaScript and cURL examples point to the provider. Inference was not run without an authorized key. |
| Model list | A direct read-only request to `GET /api/v1/models` returned JSON HTTP 401 with a missing API key message. | Optional authenticated discovery adapter. Its expected OpenAI-compatible `data[].id` response shape was tested against a mock and must be confirmed using an authorized AVAY catalog key. |
| Pricing | The public page shows Hosh model rates and package prices in toman. Some general copy mentions a per-million period while the nearby model rate section specifies per thousand tokens. | The initial dated observation follows the immediate section and flags it as reference pricing. Check pricing semantics in the provider dashboard before refreshing rates or converting model prices to fiat. |
| Availability | Public catalog shows listed models. Listing alone does not prove an inference route is healthy. | Distinguishes the dated public observation from a model seen in authenticated discovery. Newly discovered models are hidden pending review. |
| Accounts and keys | The public site directs customers to registration and describes self-service project keys. | Users manage accounts and keys in DiRouter. AVAY never asks for customer keys. |
| Payments, balance and usage | Public site describes direct credit checkout and customer dashboard reporting. | Links to the customer portal. AVAY records reviewed references and actual amounts, without creating provider balances or usage. |
| Wholesale | No authorized wholesale credentials, endpoints, receipt export or account-management contract were available for this implementation. | No automated customer creation, key provisioning, credit sales, wallet or inference proxy. |

DiRouter's public homepage provides a dated seed, not a contractual quote. Package values captured there were 5,000 Hosh for 1,450,000 toman, 20,000 Hosh for 5,800,000 toman, and 100,000 Hosh for 29,000,000 toman. Live synchronization only makes claims supported by the observed API response. It deliberately leaves tariff and inference-health fields unchanged.

## Pilot verification workflow

1. The customer starts AVAY on Telegram and proceeds to the official DiRouter sign-up or sign-in.
2. The customer completes checkout in DiRouter and submits only its transaction reference in AVAY.
3. An operator checks payment, date, amount and account ownership against a trusted DiRouter statement or authenticated confirmation from DiRouter. Use the established provider contact when no official read API or dashboard permission is available.
4. The operator enters provider account ID, verified transaction ID, date, amount and a short description of the evidence. An uncorroborated customer claim stays pending.
5. If the purchase is refunded or voided, record the provider-confirmed reversal in AVAY. Any actual refund is handled by DiRouter.

Neither public routes nor platform-private UI endpoints were used as a substitute for authorized catalog or account APIs.
