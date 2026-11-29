"""Internal financial services. No pricing, settlement, or gateway route calls these in Phase 1."""

from dataclasses import dataclass

import sqlalchemy as sa

from . import db

MAX_IRR = 10**15


class FinancialConflict(ValueError):
    pass


def normalize_amount(value: int, unit: str) -> int:
    if type(value) is not int or unit not in ("IRR", "TOMAN"):
        raise FinancialConflict(
            "An integer amount and explicit currency unit are required"
        )
    result = value * (10 if unit == "TOMAN" else 1)
    if not 0 < result <= MAX_IRR:
        raise FinancialConflict("Amount outside accounting limits")
    return result


def rounded_up(numerator, denominator):
    return (numerator + denominator - 1) // denominator


def retail_price(cost_irr, markup_bps):
    if not 0 <= cost_irr <= MAX_IRR or not 0 <= markup_bps <= 100000:
        raise FinancialConflict("Invalid cost or markup")
    return rounded_up(cost_irr * (10000 + markup_bps), 10000)


def charge_for_usage(
    connection, *, customer_id, rule_id, request_id, input_tokens, output_tokens
):
    rule = db.row(
        connection,
        sa.select(db.pricing_rules, db.models.c.provider)
        .join(
            db.models,
            db.models.c.id == db.pricing_rules.c.model_id,
        )
        .where(
            db.pricing_rules.c.id == rule_id,
            db.pricing_rules.c.effective_at <= db.now(),
        ),
    )
    if (
        not rule
        or any(
            type(tokens) is not int or not 0 <= tokens <= 100_000_000
            for tokens in (input_tokens, output_tokens)
        )
        or rule["input_cost_irr_1m"] is None
        or rule["output_cost_irr_1m"] is None
    ):
        raise FinancialConflict(
            "Complete effective pricing and valid token counts are required"
        )
    wholesale = rounded_up(
        input_tokens * rule["input_cost_irr_1m"]
        + output_tokens * rule["output_cost_irr_1m"],
        1_000_000,
    )
    retail = retail_price(wholesale, rule["markup_bps"])
    lock_wallet(connection, customer_id)
    entry = dict(
        customer_id=customer_id,
        pricing_rule_id=rule_id,
        request_id=request_id,
        provider=rule["provider"],
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        wholesale_irr=wholesale,
        retail_irr=retail,
    )
    inserted = connection.scalar(
        db.insert(connection, db.usage)
        .values(**entry)
        .on_conflict_do_nothing(
            index_elements=["request_id"],
        )
        .returning(db.usage.c.id)
    )
    if inserted is None:
        previous = db.row(
            connection, sa.select(db.usage).where(db.usage.c.request_id == request_id)
        )
        if any(previous[key] != value for key, value in entry.items()):
            raise FinancialConflict("Usage retry does not match the original")
        return retail
    if retail:
        post_entry(
            connection,
            customer_id,
            -retail,
            "usage",
            f"use:{request_id}",
            "Metered provider usage",
        )
    return retail


def lock_wallet(connection, customer_id):
    connection.execute(
        db.insert(connection, db.wallets)
        .values(
            customer_id=customer_id,
            balance_irr=0,
        )
        .on_conflict_do_nothing(index_elements=["customer_id"])
    )
    return connection.scalar(
        sa.select(db.wallets.c.balance_irr)
        .where(
            db.wallets.c.customer_id == customer_id,
        )
        .with_for_update()
    )


def post_entry(connection, customer_id, amount, kind, key, reason):
    if (
        type(amount) is not int
        or amount == 0
        or abs(amount) > MAX_IRR
        or not reason.strip()
    ):
        raise FinancialConflict("Invalid ledger entry")
    balance = lock_wallet(connection, customer_id)
    previous = db.row(
        connection, sa.select(db.ledger).where(db.ledger.c.idempotency_key == key)
    )
    if previous:
        fields = ("customer_id", "amount_irr", "kind", "reason")
        if tuple(previous[field] for field in fields) != (
            customer_id,
            amount,
            kind,
            reason,
        ):
            raise FinancialConflict("Ledger retry does not match the original")
        return previous["balance_irr"]
    updated = balance + amount
    if not 0 <= updated <= MAX_IRR:
        raise FinancialConflict(
            "Insufficient funds or balance outside accounting limits"
        )
    connection.execute(
        db.ledger.insert().values(
            customer_id=customer_id,
            amount_irr=amount,
            balance_irr=updated,
            kind=kind,
            idempotency_key=key,
            reason=reason,
        )
    )
    connection.execute(
        db.wallets.update()
        .where(db.wallets.c.customer_id == customer_id)
        .values(
            balance_irr=updated,
        )
    )
    return updated


def adjust_wallet(connection, admin_id, customer_id, amount, key, reason):
    balance = post_entry(
        connection, customer_id, amount, "adjustment", f"adjust:{key}", reason
    )
    db.record_audit(
        connection,
        admin_id,
        "wallet_adjusted",
        customer_id,
        {"amount_irr": amount, "key": key},
    )
    return balance


def create_intent(connection, customer_id, gateway, value, unit, key):
    amount = normalize_amount(value, unit)
    connection.execute(
        db.insert(connection, db.payment_intents)
        .values(
            customer_id=customer_id,
            gateway=gateway,
            amount_irr=amount,
            status="pending",
            idempotency_key=key,
        )
        .on_conflict_do_nothing(index_elements=["customer_id", "idempotency_key"])
    )
    intent = db.row(
        connection,
        sa.select(db.payment_intents)
        .where(
            db.payment_intents.c.customer_id == customer_id,
            db.payment_intents.c.idempotency_key == key,
        )
        .with_for_update(),
    )
    if intent["amount_irr"] != amount or intent["gateway"] != gateway:
        raise FinancialConflict("Payment retry does not match the original")
    return intent["id"]


@dataclass(frozen=True)
class VerifiedGatewayEvent:
    """Construct only after independent gateway authentication and merchant/intent verification."""

    gateway: str
    event_id: str
    external_id: str
    amount: int
    unit: str
    result: str


def reconcile(connection, payment_id, event: VerifiedGatewayEvent):
    amount = normalize_amount(event.amount, event.unit)
    if (
        event.result not in {"settled", "failed", "refunded"}
        or not 1 <= len(event.event_id) <= 100
        or not 1 <= len(event.external_id) <= 100
    ):
        raise FinancialConflict("Invalid event")
    if connection.dialect.name == "sqlite":
        # SQLite ignores FOR UPDATE. Acquire its writer lock before reading the intent.
        connection.execute(
            db.payment_intents.update()
            .where(db.payment_intents.c.id == payment_id)
            .values(
                status=db.payment_intents.c.status,
            ),
        )
    intent = db.row(
        connection,
        sa.select(db.payment_intents)
        .where(
            db.payment_intents.c.id == payment_id,
        )
        .with_for_update(),
    )
    if (
        not intent
        or intent["gateway"] != event.gateway
        or intent["amount_irr"] != amount
    ):
        raise FinancialConflict("Gateway evidence does not match the payment intent")
    evidence = dict(
        payment_id=payment_id,
        gateway=event.gateway,
        event_id=event.event_id,
        result=event.result,
        amount_irr=amount,
        external_id=event.external_id,
    )
    inserted = connection.scalar(
        db.insert(connection, db.reconciliations)
        .values(
            **evidence,
        )
        .on_conflict_do_nothing(index_elements=["gateway", "event_id"])
        .returning(db.reconciliations.c.id)
    )
    if inserted is None:
        original = db.row(
            connection,
            sa.select(db.reconciliations).where(
                db.reconciliations.c.gateway == event.gateway,
                db.reconciliations.c.event_id == event.event_id,
            ),
        )
        if any(original[field] != value for field, value in evidence.items()):
            raise FinancialConflict("Replayed event conflicts with original evidence")
        return intent["status"]
    status = intent["status"]
    customer_id = intent["customer_id"]
    if event.result in {"settled", "failed"} and intent["external_id"] not in (
        None,
        event.external_id,
    ):
        raise FinancialConflict("Gateway transaction reference has changed")
    if event.result == "settled" and status in {"pending", "failed"}:
        connection.execute(
            db.payment_intents.update()
            .where(
                db.payment_intents.c.id == payment_id,
            )
            .values(status="settled", external_id=event.external_id)
        )
        post_entry(
            connection,
            customer_id,
            amount,
            "settlement",
            f"payment:{payment_id}",
            "Verified gateway payment",
        )
        status = "settled"
    elif event.result == "failed" and status == "pending":
        connection.execute(
            db.payment_intents.update()
            .where(
                db.payment_intents.c.id == payment_id,
            )
            .values(status="failed", external_id=event.external_id)
        )
        status = "failed"
    elif event.result == "refunded":
        if status == "refunded":
            existing = db.row(
                connection,
                sa.select(db.refunds).where(db.refunds.c.payment_id == payment_id),
            )
            if existing["external_id"] == event.external_id:
                return status
        if status != "settled" or event.external_id == intent["external_id"]:
            raise FinancialConflict(
                "Full refund requires a separate reference and a settled payment"
            )
        connection.execute(
            db.refunds.insert().values(
                payment_id=payment_id,
                gateway=event.gateway,
                external_id=event.external_id,
                amount_irr=amount,
            )
        )
        post_entry(
            connection,
            customer_id,
            -amount,
            "refund",
            f"refund:{payment_id}",
            "Verified gateway refund",
        )
        connection.execute(
            db.payment_intents.update()
            .where(
                db.payment_intents.c.id == payment_id,
            )
            .values(status="refunded")
        )
        status = "refunded"
    db.record_audit(
        connection, None, "gateway_reconciled", payment_id, {"result": status}
    )
    return status
