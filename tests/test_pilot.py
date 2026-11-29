import re
from datetime import datetime

import httpx
import pytest
import sqlalchemy as sa

from avay import acquisition as ac
from avay import db, provider, telegram
from avay.config import Settings
from avay.main import create_app
from conftest import ORIGIN, PASSWORD, SECRET

TOKEN_FIELD = re.compile(r'name="csrf" value="([^"]+)"')


def login(client, role="owner"):
    login_page = client.get("/admin/login")
    csrf = TOKEN_FIELD.search(login_page.text)[1]
    response = client.post(
        "/admin/login",
        data={"username": role, "password": PASSWORD, "csrf": csrf},
        headers={"Origin": ORIGIN},
        follow_redirects=False,
    )
    assert response.status_code == 303
    admin = client.get("/admin")
    assert admin.status_code == 200
    return TOKEN_FIELD.search(admin.text)[1]


def update(
    client,
    number,
    sender=123,
    message=None,
    action=None,
    secret=SECRET,
    chat_type="private",
):
    identity = {"id": sender, "first_name": "آزمایش", "username": f"avay_{sender}"}
    chat = {"id": sender, "type": chat_type}
    packet = {"update_id": number}
    if action is None:
        packet["message"] = {
            "chat": chat,
            "message_id": number,
            "from": identity,
            "text": message,
        }
    else:
        packet["callback_query"] = {
            "id": f"callback-{number}",
            "from": identity,
            "message": {"chat": chat, "message_id": 100},
            "data": action,
        }
    return client.post(
        "/webhooks/telegram",
        json=packet,
        headers={"X-Telegram-Bot-Api-Secret-Token": secret},
    )


def last_outbox(connection, topic="editMessageText"):
    return connection.scalar(
        sa.select(db.outbox.c.payload)
        .where(
            db.outbox.c.method == topic,
        )
        .order_by(db.outbox.c.id.desc())
        .limit(1)
    )


def mutate(client, csrf, action, **fields):
    return client.post(
        f"/admin/actions/{action}",
        data={"csrf": csrf, **fields},
        headers={"Origin": ORIGIN},
        follow_redirects=False,
    )


def test_registration_catalog_attribution_and_readiness(instance):
    client, engine, _ = instance
    response = client.get("/?utm_campaign=Fall_Pilot")
    assert response.status_code == 200
    assert "gpt-6.2-sol" in response.text
    assert client.get("/?q=nothing-answers-this").text.count("model-card") == 0
    assert client.get("/start?utm_campaign=Fall_Pilot", follow_redirects=False).headers[
        "location"
    ] == ("https://t.me/AvayTestBot?start=c_fall_pilot")
    assert "/v1" not in client.get("/robots.txt").text
    assert client.get("/readyz").json() == {"status": "ready"}
    assert client.get("/v1/models").status_code == 404
    assert client.post("/v1/chat/completions").status_code == 404
    assert (
        update(client, 100, message="/start c_fall_pilot", secret="wrong").status_code
        == 403
    )
    assert update(client, 101, message="/start c_fall_pilot").status_code == 200
    assert update(client, 101, message="/start c_fall_pilot").status_code == 200
    assert (
        update(client, 102, sender=222, message="/start", chat_type="group").status_code
        == 200
    )
    with engine.connect() as connection:
        first = db.row(connection, sa.select(db.customers))
        assert first["source"] == "campaign:fall_pilot"
        first_code = first["referral_code"]
        reply = last_outbox(connection, "sendMessage")
        assert reply["reply_markup"]["inline_keyboard"][0][0]["text"] == "خرید اعتبار"
    assert (
        update(client, 103, sender=456, message=f"/start r_{first_code}").status_code
        == 200
    )
    assert update(client, 104, sender=456, message="/start c_other").status_code == 200
    assert update(client, 105, action="models").status_code == 200
    with engine.connect() as connection:
        buttons = last_outbox(connection)["reply_markup"]["inline_keyboard"]
        assert buttons[0][0]["text"] == "gpt-6.2-sol"
        assert ac.snapshot(connection)["registered"] == 2
        assert ac.snapshot(connection)["starts"] == 3
        assert ac.snapshot(connection)["clicks"] == 1
        referred = db.row(
            connection, sa.select(db.customers).where(db.customers.c.telegram_id == 456)
        )
        assert (
            referred["source"] == "referral" and referred["referred_by"] == first["id"]
        )
    with engine.begin() as connection:
        connection.execute(
            db.customers.update()
            .where(
                db.customers.c.id == first["id"],
            )
            .values(created_at=db.now() - 45 * 86400)
        )
        assert ac.snapshot(connection)["retention_rate"] == 100
    assert update(client, 106, action="guide").status_code == 200
    assert update(client, 107, action="code_0").status_code == 200
    with engine.connect() as connection:
        assert "<pre>" in last_outbox(connection)["text"]
        assert provider.BASE in last_outbox(connection)["text"]
    assert update(client, 108, action="wallet").status_code == 200
    with engine.connect() as connection:
        assert "دی‌روتر" in last_outbox(connection)["text"]
        assert (
            connection.scalar(sa.select(sa.func.count()).select_from(db.wallets)) == 0
        )


def test_app_without_credentials(database):
    from fastapi.testclient import TestClient

    engine, url = database
    with TestClient(
        create_app(Settings(database_url=url, mode="test"), engine)
    ) as client:
        assert (
            client.get("/start", follow_redirects=False).headers["location"]
            == provider.DIR + "/register"
        )
        assert client.post("/webhooks/telegram", json={}).status_code == 404
        assert client.get("/").is_success


def test_assisted_onboarding_and_paid_customer_requires_verified_evidence(instance):
    client, engine, _ = instance
    assert update(client, 111, message="/start").is_success
    assert update(client, 112, action="onboard").is_success
    assert update(client, 113, action="buy").is_success
    assert update(client, 114, action="claim").is_success
    assert update(client, 115, message="sk-ar-SecretThatMustNeverPersist").is_success
    assert update(client, 116, message="PAY-0001").is_success
    assert update(client, 117, action="claim").is_success
    assert update(client, 118, message="PAY-0001").is_success
    with engine.connect() as connection:
        customer = db.row(connection, sa.select(db.customers))
        assert customer["state"] == "requested"
        purchases = db.rows(connection, sa.select(db.provider_purchases))
        assert len(purchases) == 1 and purchases[0]["status"] == "pending"
        assert ac.snapshot(connection)["paying"] == 0
        purchase_id = purchases[0]["id"]
    csrf = login(client, "operator")
    assert mutate(client, csrf, "assisted", id=str(customer["id"])).status_code == 303
    assert (
        mutate(
            client,
            csrf,
            "purchase",
            id=str(purchase_id),
            decision="verify",
            evidence="",
        ).status_code
        == 400
    )
    payment = {
        "reference": "PAY-0001",
        "account": "ACCOUNT-001",
        "amount": "۱۴۵۰۰۰۰",
        "unit": "TOMAN",
        "paid_on": datetime.now(ac.TEHRAN).date().isoformat(),
        "decision": "verify",
        "evidence": "Operator checked the provider settlement and matched its account",
    }
    assert (
        mutate(client, csrf, "purchase", id=str(purchase_id), **payment).status_code
        == 303
    )
    assert (
        mutate(client, csrf, "purchase", id=str(purchase_id), **payment).status_code
        == 400
    )
    with engine.connect() as connection:
        summary = ac.snapshot(connection)
        assert summary["paying"] == 1 and summary["volume"] == 14_500_000
        assert summary["conversion"] == 100
        assert (
            connection.scalar(sa.select(sa.func.count()).select_from(db.wallets)) == 0
        )
    assert update(client, 119, sender=456, message="/start").is_success
    assert update(client, 120, sender=456, action="claim").is_success
    assert update(client, 121, sender=456, message="PAY-0001").is_success
    with engine.connect() as connection:
        another = connection.scalar(sa.select(sa.func.max(db.provider_purchases.c.id)))
    assert (
        mutate(client, csrf, "purchase", id=str(another), **payment).status_code == 409
    )
    assert (
        mutate(
            client,
            csrf,
            "purchase",
            id=str(purchase_id),
            decision="reverse",
            evidence="Provider confirmed full reversal of the transaction",
        ).status_code
        == 303
    )
    with engine.connect() as connection:
        assert ac.snapshot(connection)["paying"] == 0
        assert connection.scalar(sa.select(sa.func.count()).select_from(db.audit)) >= 4


def test_admin_permissions_csrf_support_and_customer_isolation(instance):
    client, engine, _ = instance
    assert client.get("/admin", follow_redirects=False).status_code == 303
    assert client.post("/admin/actions/announcement").status_code == 401
    csrf = login(client, "analyst")
    assert client.get("/admin/customers").status_code == 403
    assert mutate(client, csrf, "announcement", body="test").status_code == 403
    assert mutate(client, csrf, "logout").status_code == 303
    csrf = login(client, "operator")
    assert (
        client.post(
            "/admin/actions/announcement", data={"csrf": csrf, "body": "test"}
        ).status_code
        == 403
    )
    assert mutate(client, "wrong", "announcement", body="test").status_code == 403
    assert mutate(client, csrf, "credential", credential="unused").status_code == 403
    assert update(client, 130, message="/start").is_success
    assert update(client, 131, action="ticket").is_success
    assert update(
        client, 132, message="<script>alert(1)</script> isolated support"
    ).is_success
    with engine.connect() as connection:
        ticket = db.row(connection, sa.select(db.tickets))
    public_admin = client.get("/admin/support")
    assert "<script>alert(1)</script>" not in public_admin.text
    assert "&lt;script&gt;" in public_admin.text
    assert (
        mutate(
            client,
            csrf,
            "ticket",
            id=str(ticket["id"]),
            reply="Your support request is resolved.",
        ).status_code
        == 303
    )
    assert update(client, 133, sender=456, action=f"ticket_{ticket['id']}").is_success
    with engine.connect() as connection:
        assert "isolated support" not in last_outbox(connection)["text"]
    assert (
        mutate(client, csrf, "announcement", body="اطلاعیه آزمایش").status_code == 303
    )
    assert update(client, 134, sender=456, action="news").is_success
    with engine.connect() as connection:
        assert last_outbox(connection)["text"] == "اطلاعیه آزمایش"
    for path in ("models", "system", "finance", "purchases", "customers"):
        assert client.get(f"/admin/{path}").is_success


def test_catalog_sync_rejects_unverified_data_and_hides_new_models(instance):
    client, engine, settings = instance
    csrf = login(client)
    assert mutate(client, csrf, "sync").status_code == 400
    assert (
        mutate(
            client, csrf, "credential", credential="isolated-provider-catalog-token"
        ).status_code
        == 303
    )
    with engine.connect() as connection:
        ciphertext = connection.scalar(sa.select(db.provider_secrets.c.ciphertext))
        assert "isolated-provider" not in ciphertext
        assert (
            provider.credential(connection, settings.credential_key)
            == "isolated-provider-catalog-token"
        )

    def mock_api(request):
        assert str(request.url) == provider.BASE + "/models"
        assert (
            request.headers["authorization"] == "Bearer isolated-provider-catalog-token"
        )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "provider/demo", "pricing": {"prompt": "ignored"}},
                    {"id": "dc/gpt-6.2-sol"},
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock_api)) as upstream:
        assert provider.sync_catalog(
            engine, settings.credential_key, 1, provider.DiRouter(upstream)
        )
    with engine.connect() as connection:
        existing = provider.catalog(connection, "gpt-6.2-sol")[0]
        assert existing["availability"] == "listed"
        model_id = existing["id"]
        hidden = db.row(
            connection,
            sa.select(db.models).where(db.models.c.upstream_id == "provider/demo"),
        )
        assert not hidden["visible"] and hidden["input_hosh_1k"] is None
    assert (
        mutate(
            client,
            csrf,
            "markup",
            id=str(model_id),
            markup="1000",
            input_cost="1000",
            output_cost="2000",
        ).status_code
        == 303
    )
    prices = client.get("/admin/models").text
    assert "ورودی ۱۱۰ · خروجی ۲۲۰" in prices
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(403))
    ) as upstream:
        with pytest.raises(provider.ProviderError, match="credential_rejected"):
            provider.DiRouter(upstream).discover("isolated")
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"models": []})
        )
    ) as upstream:
        with pytest.raises(provider.ProviderError, match="invalid_model_response"):
            provider.DiRouter(upstream).discover("isolated")


def test_delivery_claim_and_retry(instance):
    client, engine, _ = instance
    assert update(client, 210, message="/start").is_success

    class RateLimitedTelegram:
        def call(self, method, payload):
            assert method == "sendMessage"
            assert payload["chat_id"] == 123
            return 429, {"ok": False, "parameters": {"retry_after": 3}}

    assert telegram.send_next(engine, RateLimitedTelegram())
    assert not telegram.send_next(engine, RateLimitedTelegram())
    with engine.begin() as connection:
        entry = db.row(connection, sa.select(db.outbox))
        assert entry["state"] == "queued" and entry["attempts"] == 1
        connection.execute(db.outbox.update().values(next_at=db.now() - 1))

    class WorkingTelegram:
        def call(self, method, payload):
            return 200, {"ok": True}

    assert telegram.send_next(engine, WorkingTelegram())
    with engine.connect() as connection:
        entry = db.row(connection, sa.select(db.outbox))
        assert entry["state"] == "sent" and entry["payload"] == {}


def test_owner_can_pause_claims_while_a_customer_is_in_the_flow(instance):
    client, engine, _ = instance
    csrf = login(client, "operator")
    assert (
        mutate(client, csrf, "flag", name="purchase_claims", enabled="0").status_code
        == 403
    )
    assert mutate(client, csrf, "logout").status_code == 303
    assert update(client, 301, message="/start").is_success
    assert update(client, 302, action="claim").is_success
    csrf = login(client)
    assert (
        mutate(client, csrf, "flag", name="purchase_claims", enabled="0").status_code
        == 303
    )
    assert update(client, 303, message="PAY-TEST-MID-FLOW").is_success
    with engine.connect() as connection:
        assert (
            connection.scalar(
                sa.select(sa.func.count()).select_from(db.provider_purchases)
            )
            == 0
        )
        assert "متوقف" in last_outbox(connection, "sendMessage")["text"]
    assert (
        mutate(client, csrf, "flag", name="purchase_claims", enabled="1").status_code
        == 303
    )
    assert update(client, 304, action="claim").is_success
    assert update(client, 305, message="PAY-TEST-MID-FLOW").is_success
    with engine.connect() as connection:
        assert connection.scalar(sa.select(db.provider_purchases.c.status)) == "pending"
