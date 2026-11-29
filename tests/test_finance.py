from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from avay import acquisition, db, finance, security


def add_customer(engine):
    with engine.begin() as connection:
        return acquisition.register(connection, 1234, "test", None)["id"]


def event(key, result, external_id="transaction-a", amount=1000, unit="IRR"):
    return finance.VerifiedGatewayEvent(
        "test_gateway", key, external_id, amount, unit, result
    )


def test_money_pricing_guardrails():
    assert finance.normalize_amount(100, "TOMAN") == 1000
    assert finance.normalize_amount(101, "IRR") == 101
    assert finance.retail_price(101, 1000) == 112
    for invalid in (0, -5, 1.7, True, 10**16):
        with pytest.raises(finance.FinancialConflict):
            finance.normalize_amount(invalid, "IRR")
    with pytest.raises(finance.FinancialConflict):
        finance.normalize_amount(100, "TMN")


def test_payment_state_machine_wallet_and_immutable_ledger(database):
    engine, _ = database
    customer_id = add_customer(engine)
    with engine.begin() as connection:
        payment_id = finance.create_intent(
            connection, customer_id, "test_gateway", 100, "TOMAN", "attempt"
        )
        assert payment_id == finance.create_intent(
            connection, customer_id, "test_gateway", 1000, "IRR", "attempt"
        )
        assert (
            finance.reconcile(connection, payment_id, event("failed", "failed"))
            == "failed"
        )
        assert (
            finance.reconcile(connection, payment_id, event("settled", "settled"))
            == "settled"
        )
        assert (
            finance.reconcile(connection, payment_id, event("settled", "settled"))
            == "settled"
        )
        assert (
            finance.reconcile(connection, payment_id, event("again", "settled"))
            == "settled"
        )
    with pytest.raises(finance.FinancialConflict), engine.begin() as connection:
        finance.reconcile(connection, payment_id, event("settled", "failed"))
    with pytest.raises(finance.FinancialConflict), engine.begin() as connection:
        finance.reconcile(
            connection, payment_id, event("mismatch", "settled", amount=150)
        )
    with engine.connect() as connection:
        assert connection.scalar(sa.select(db.wallets.c.balance_irr)) == 1000
        assert connection.scalar(sa.select(sa.func.count()).select_from(db.ledger)) == 1
    with pytest.raises(sa.exc.DBAPIError), engine.begin() as connection:
        connection.execute(db.ledger.update().values(reason="tamper"))
    with pytest.raises(sa.exc.DBAPIError), engine.begin() as connection:
        connection.execute(db.ledger.delete())
    with engine.begin() as connection:
        assert (
            finance.reconcile(
                connection, payment_id, event("refunded", "refunded", "refund-a")
            )
            == "refunded"
        )
        assert (
            finance.reconcile(
                connection, payment_id, event("refunded", "refunded", "refund-a")
            )
            == "refunded"
        )
        assert (
            finance.reconcile(connection, payment_id, event("late", "settled"))
            == "refunded"
        )
        assert connection.scalar(sa.select(db.wallets.c.balance_irr)) == 0
        assert connection.scalar(sa.select(sa.func.count()).select_from(db.ledger)) == 2
        assert (
            connection.scalar(sa.select(sa.func.count()).select_from(db.refunds)) == 1
        )


def test_parallel_settlement_and_debits(database):
    engine, _ = database
    customer_id = add_customer(engine)
    with engine.begin() as connection:
        payment = finance.create_intent(
            connection, customer_id, "test_gateway", 1000, "IRR", "once"
        )

    def settle(_):
        with engine.begin() as connection:
            return finance.reconcile(
                connection, payment, event("same-event", "settled")
            )

    def debit(index):
        try:
            with engine.begin() as connection:
                finance.post_entry(
                    connection,
                    customer_id,
                    -300,
                    "usage",
                    f"use:{index}",
                    "isolated test",
                )
            return True
        except finance.FinancialConflict:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(settle, range(8))) == ["settled"] * 8
        assert sum(pool.map(debit, range(8))) == 3
    with engine.connect() as connection:
        assert connection.scalar(sa.select(db.wallets.c.balance_irr)) == 100
        assert connection.scalar(sa.select(sa.func.sum(db.ledger.c.amount_irr))) == 100


def test_usage_cannot_charge_without_balance_and_is_idempotent(database):
    engine, _ = database
    customer_id = add_customer(engine)
    with engine.begin() as connection:
        security.make_admin(
            connection, "owner", "isolated_test_admin_password", "owner"
        )
        model_id = connection.scalar(sa.select(db.models.c.id).limit(1))
        rule_id = connection.execute(
            db.pricing_rules.insert()
            .values(
                model_id=model_id,
                admin_id=1,
                effective_at=db.now(),
                input_cost_irr_1m=300_000,
                output_cost_irr_1m=600_000,
                markup_bps=2000,
            )
            .returning(db.pricing_rules.c.id)
        ).scalar_one()
    metered = dict(
        customer_id=customer_id,
        rule_id=rule_id,
        request_id="sample",
        input_tokens=20,
        output_tokens=10,
    )
    with pytest.raises(finance.FinancialConflict), engine.begin() as connection:
        finance.charge_for_usage(connection, **metered)
    with engine.begin() as connection:
        assert connection.scalar(sa.select(sa.func.count()).select_from(db.usage)) == 0
        finance.adjust_wallet(
            connection, 1, customer_id, 100, "adjustment-1", "isolated test"
        )
        assert finance.charge_for_usage(connection, **metered) == 15
        assert finance.charge_for_usage(connection, **metered) == 15
        assert connection.scalar(sa.select(db.wallets.c.balance_irr)) == 85
        assert connection.scalar(sa.select(db.usage.c.wholesale_irr)) == 12
        assert connection.scalar(sa.select(sa.func.count()).select_from(db.usage)) == 1
