import re
import secrets
import unicodedata
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from . import db

TEHRAN = ZoneInfo("Asia/Tehran")
PROVIDER = "dirouter"
KPI_TARGET = 10
REFERENCE = re.compile(r"[A-Za-z0-9_-]{5,100}")
SOURCE = re.compile(r"[A-Za-z0-9_-]{1,45}")


def campaign(value):
    return value.lower() if SOURCE.fullmatch(value) else ""


def register(connection, telegram_id, name, username, start=""):
    source = "telegram"
    referred_by = None
    if start.startswith("r_") and SOURCE.fullmatch(start):
        referred_by = connection.scalar(
            sa.select(db.customers.c.id).where(
                db.customers.c.referral_code == start[2:],
                db.customers.c.telegram_id != telegram_id,
            )
        )
        if referred_by:
            source = "referral"
    elif start.startswith("c_") and campaign(start[2:]):
        source = f"campaign:{campaign(start[2:])}"
    elif start == "web":
        source = "website"
    query = db.insert(connection, db.customers).values(
        telegram_id=telegram_id,
        display_name=name[:150],
        username=username[:64] if username else None,
        referral_code=secrets.token_urlsafe(9),
        referred_by=referred_by,
        source=source,
    )
    created = (
        connection.scalar(
            query.on_conflict_do_nothing(index_elements=["telegram_id"]).returning(
                db.customers.c.id
            )
        )
        is not None
    )
    if not created:
        connection.execute(
            db.customers.update()
            .where(db.customers.c.telegram_id == telegram_id)
            .values(
                display_name=name[:150],
                username=username[:64] if username else None,
                last_seen=db.now(),
            )
        )
    customer = db.row(
        connection,
        sa.select(db.customers).where(db.customers.c.telegram_id == telegram_id),
    )
    if created:
        add_event(connection, "registration", customer["source"], customer["id"])
    return customer


def add_event(connection, kind, source, customer_id=None):
    connection.execute(
        db.events.insert().values(kind=kind, source=source, customer_id=customer_id)
    )


def set_customer(connection, customer_id, **values):
    connection.execute(
        db.customers.update().where(db.customers.c.id == customer_id).values(**values)
    )


def claim(connection, customer_id, reference):
    reference = (
        unicodedata.normalize("NFKC", reference)
        .strip()
        .translate(
            str.maketrans(
                "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
                "01234567890123456789",
            )
        )
    )
    if not REFERENCE.fullmatch(reference) or reference.lower().startswith(
        ("sk-", "key_")
    ):
        raise ValueError("فقط شناسه تراکنش را با حروف لاتین یا عدد وارد کنید.")
    query = db.insert(connection, db.provider_purchases).values(
        customer_id=customer_id,
        provider=PROVIDER,
        claimed_reference=reference,
    )
    return (
        connection.scalar(
            query.on_conflict_do_nothing(
                index_elements=["customer_id", "provider", "claimed_reference"],
            ).returning(db.provider_purchases.c.id)
        )
        is not None
    )


def notify(connection, customer_id, message):
    customer = db.row(
        connection, sa.select(db.customers).where(db.customers.c.id == customer_id)
    )
    if customer and customer["notifications"]:
        connection.execute(
            db.outbox.insert().values(
                method="sendMessage",
                payload={"chat_id": customer["telegram_id"], "text": message},
            )
        )


def review_purchase(
    connection,
    purchase_id,
    admin_id,
    decision,
    evidence,
    reference="",
    account="",
    amount_irr=None,
    paid_on="",
):
    purchase = db.row(
        connection,
        sa.select(db.provider_purchases)
        .where(
            db.provider_purchases.c.id == purchase_id,
        )
        .with_for_update(),
    )
    if not purchase:
        raise ValueError("خرید پیدا نشد.")
    customer_id = purchase["customer_id"]
    connection.execute(
        sa.select(db.customers.c.id)
        .where(db.customers.c.id == customer_id)
        .with_for_update()
    )
    if not 10 <= len(evidence) <= 350:
        raise ValueError("مبنای بررسی را در ۱۰ تا ۳۵۰ نویسه وارد کنید.")
    if decision == "verify" and purchase["status"] == "pending":
        try:
            day = date.fromisoformat(paid_on)
        except ValueError:
            raise ValueError(
                "تاریخ پرداخت باید میلادی و به قالب YYYY-MM-DD باشد."
            ) from None
        if day > datetime.now(TEHRAN).date() or day.year < 2000:
            raise ValueError("تاریخ پرداخت خارج از محدوده است.")
        if (
            not REFERENCE.fullmatch(reference)
            or not REFERENCE.fullmatch(account)
            or reference.lower().startswith("sk-")
            or account.lower().startswith("sk-")
            or not amount_irr
            or amount_irr <= 0
        ):
            raise ValueError("شناسه حساب، تراکنش و مبلغ واقعی الزامی است.")
        existing = connection.scalar(
            sa.select(db.provider_accounts.c.reference).where(
                db.provider_accounts.c.customer_id == customer_id,
                db.provider_accounts.c.provider == purchase["provider"],
            )
        )
        if existing and existing != account:
            raise ValueError("شناسه حساب با حساب تأییدشده این مشتری مغایرت دارد.")
        if not existing:
            connection.execute(
                db.provider_accounts.insert().values(
                    customer_id=customer_id,
                    provider=purchase["provider"],
                    reference=account,
                )
            )
        verified = int(datetime.combine(day, time.min, TEHRAN).timestamp())
        values = dict(
            status="verified",
            confirmed_reference=reference,
            amount_irr=amount_irr,
            paid_at=verified,
        )
        set_customer(connection, customer_id, state="verified")
        notice = "خرید شما در دی‌روتر تأیید شد. جزئیات را در «سوابق خرید» ببینید."
    elif decision == "reject" and purchase["status"] == "pending":
        values, notice = (
            {"status": "rejected"},
            "خرید ارسالی تأیید نشد. برای پیگیری با پشتیبانی تماس بگیرید.",
        )
    elif decision == "reverse" and purchase["status"] == "verified":
        values, notice = (
            {"status": "reversed"},
            "وضعیت خرید قبلی شما تغییر کرد. جزئیات را در «سوابق خرید» ببینید.",
        )
    else:
        raise ValueError("تغییر وضعیت در این مرحله مجاز نیست.")
    connection.execute(
        db.provider_purchases.update()
        .where(db.provider_purchases.c.id == purchase_id)
        .values(
            **values,
            reviewed_by=admin_id,
            evidence_note=evidence,
        )
    )
    if decision == "reverse" and not connection.scalar(
        sa.select(db.provider_purchases.c.id)
        .where(
            db.provider_purchases.c.customer_id == customer_id,
            db.provider_purchases.c.status == "verified",
        )
        .limit(1)
    ):
        set_customer(connection, customer_id, state="assisted")
    db.record_audit(
        connection,
        admin_id,
        f"purchase_{decision}",
        purchase_id,
        {"evidence": evidence},
    )
    notify(connection, customer_id, notice)


def snapshot(connection):
    customer = db.customers.c
    purchase = db.provider_purchases.c
    timestamp = db.now()
    registered = connection.scalar(sa.select(sa.func.count()).select_from(db.customers))
    verified = (
        sa.select(
            purchase.customer_id.label("customer_id"),
            sa.func.count().label("purchases"),
            sa.func.sum(purchase.amount_irr).label("volume"),
        )
        .where(purchase.status == "verified")
        .group_by(purchase.customer_id)
        .subquery()
    )
    summary = db.row(
        connection,
        sa.select(
            sa.func.count().label("paying"),
            sa.func.coalesce(sa.func.sum(verified.c.volume), 0).label("volume"),
            sa.func.count(sa.case((verified.c.purchases > 1, 1))).label("repeat"),
        ).select_from(verified),
    )
    counts = dict(
        connection.execute(
            sa.select(
                db.events.c.kind,
                sa.func.count(),
            ).group_by(db.events.c.kind)
        ).all()
    )
    attributed = db.rows(
        connection,
        sa.select(
            customer.source,
            sa.func.count().label("registered"),
            sa.func.count(verified.c.customer_id).label("paid"),
        )
        .select_from(
            db.customers.outerjoin(verified, verified.c.customer_id == customer.id)
        )
        .group_by(
            customer.source,
        )
        .order_by(sa.func.count().desc())
        .limit(100),
    )
    today = datetime.fromtimestamp(timestamp, TEHRAN).date()
    daily = []
    for offset in reversed(range(7)):
        day = today - timedelta(days=offset)
        start = int(datetime.combine(day, time.min, TEHRAN).timestamp())
        daily.append((day.isoformat(), start))
    monthly = today.replace(day=1)
    month_start = int(datetime.combine(monthly, time.min, TEHRAN).timestamp())
    metrics = db.row(
        connection,
        sa.select(
            sa.func.count(sa.case((db.events.c.created_at >= month_start, 1))).label(
                "month_events"
            ),
            sa.func.count(sa.case((db.events.c.created_at >= daily[-1][1], 1))).label(
                "today_events"
            ),
            *[
                sa.func.count(
                    sa.case(
                        (
                            sa.and_(
                                db.events.c.created_at >= start,
                                db.events.c.created_at < start + 86400,
                            ),
                            1,
                        )
                    )
                ).label(f"day_{i}")
                for i, (_, start) in enumerate(daily)
            ],
        ).where(db.events.c.created_at >= min(month_start, daily[0][1])),
    )
    cutoff = timestamp - 30 * 86400
    active = customer.last_seen >= cutoff
    existing = customer.created_at < cutoff
    retention = db.row(
        connection,
        sa.select(
            sa.func.count(sa.case((active, 1))).label("active"),
            sa.func.count(sa.case((existing, 1))).label("eligible"),
            sa.func.count(sa.case((sa.and_(active, existing), 1))).label("retained"),
        ).select_from(db.customers),
    )
    return dict(
        registered=registered,
        paying=summary["paying"],
        repeat=summary["repeat"],
        volume=int(summary["volume"]),
        active=retention["active"],
        retention_rate=100 * retention["retained"] / retention["eligible"]
        if retention["eligible"]
        else None,
        conversion=100 * summary["paying"] / registered if registered else 0.0,
        starts=counts.get("bot_start", 0),
        visits=counts.get("landing_view", 0),
        clicks=counts.get("bot_click", 0),
        target=KPI_TARGET,
        sources=attributed,
        today_events=metrics["today_events"],
        month_events=metrics["month_events"],
        daily=[(day, metrics[f"day_{i}"]) for i, (day, _) in enumerate(daily)],
    )
