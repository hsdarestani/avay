# AVAY Admin Guide

Open `/admin` on the AVAY deployment. An administrator account is created interactively from the app container. There are no built-in credentials.

| Role | Access |
| --- | --- |
| Owner | Operator capabilities, DiRouter catalog credential, synchronization and internal future pricing |
| Operator | Customers, evidence review, catalog curation, support tickets, announcements, finance and audit readouts |
| Analyst | Aggregate dashboard only |

## Pilot workflow

1. Check **مشتریان** for Telegram identity, first-touch source, onboarding state and recent history. Start assistance and leave an internal note when needed.
2. When the customer submits a claim, find it in **بررسی خرید**. Verify the provider account, transaction, amount and day independently using a provider-authorized source.
3. Select toman or rial to match the observed amount. Enter the verified account reference, official transaction ID, Tehran payment day in Gregorian form, and a short evidence note. Verify only a settled, genuine transaction. Pending and rejected claims count zero. Reversals remove the purchase from the current KPI.
4. Use **نمای کلی** to see the progress toward 10, first-touch conversion, repeat purchase count, active customers and provider purchase volume.

## Models and support

- An owner can store the dedicated catalog credential and invoke discovery under **تنظیمات و گزارش‌ها**. The sync results are visible to operators. No provider credential is displayed back.
- Under **مدل‌ها و تعرفه‌ها**, review hidden discoveries before publishing. Set a category and a useful Persian description. Record prices only after verifying the visible source and period. Internal future pricing and markups do not affect pilot rates.
- Use **پشتیبانی** to respond to tickets. Saving a response closes the ticket and queues a notice if enabled. Every customer sees only their own ticket history.
- The owner can pause purchase-claim intake or announcement display under **امکانات آزمایشی**. Pausing intake preserves existing claims and purchase history.
- Publish or archive announcements in **تنظیمات و گزارش‌ها**. Published announcements appear in the Telegram menu. They are not blasted automatically.
- Open **مالی** to inspect independent payment records and metered margin where available. The provider purchase review workflow does not post to the AVAY wallet, and no AVAY financial action is exposed in the pilot.

## Escalation

Treat repeated provider or Telegram errors as operational incidents. Review the dashboard status and redacted logs. Verify the catalog key and provider configuration without placing credentials in a ticket. When verification or receipt coverage is uncertain, leave the purchase pending.
