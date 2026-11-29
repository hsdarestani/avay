from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


def now() -> int:
    return int(datetime.now(UTC).timestamp())


metadata = MetaData()
Id = BigInteger().with_variant(Integer, "sqlite")


def table(name, *columns):
    return Table(name, metadata, *columns)


def identity():
    return Column("id", Id, primary_key=True)


def timestamp(name="created_at"):
    return Column(name, BigInteger, nullable=False, default=now)


def ref(name, target, **kwargs):
    return Column(name, Id, ForeignKey(target), **kwargs)


admins = table(
    "admins",
    identity(),
    Column("username", String(80), unique=True, nullable=False),
    Column("password_hash", String(255), nullable=False),
    Column("role", String(20), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    timestamp(),
    CheckConstraint("role in ('owner', 'operator', 'analyst')"),
)
sessions = table(
    "admin_sessions",
    Column("digest", String(64), primary_key=True),
    ref("admin_id", "admins.id", nullable=False),
    Column("csrf", String(64), nullable=False),
    Column("expires_at", BigInteger, nullable=False, index=True),
)
customers = table(
    "customers",
    identity(),
    Column("telegram_id", BigInteger, nullable=False, unique=True),
    Column("username", String(64)),
    Column("display_name", String(150), nullable=False),
    Column("referral_code", String(24), nullable=False, unique=True),
    ref("referred_by", "customers.id"),
    Column("source", String(70), nullable=False),
    Column("state", String(20), nullable=False, default="new"),
    Column("conversation", String(30)),
    Column("notifications", Boolean, nullable=False, default=True),
    timestamp(),
    timestamp("last_seen"),
    CheckConstraint("state in ('new','requested','assisted','verified')"),
)
provider_accounts = table(
    "provider_accounts",
    identity(),
    ref("customer_id", "customers.id", nullable=False),
    Column("provider", String(40), nullable=False),
    Column("reference", String(180), nullable=False),
    timestamp(),
    UniqueConstraint("provider", "reference"),
    UniqueConstraint("customer_id", "provider"),
)
provider_purchases = table(
    "provider_purchases",
    identity(),
    ref("customer_id", "customers.id", nullable=False, index=True),
    Column("provider", String(40), nullable=False),
    Column("claimed_reference", String(100), nullable=False),
    Column("confirmed_reference", String(100)),
    Column("status", String(20), nullable=False, default="pending"),
    Column("amount_irr", BigInteger),
    Column("paid_at", BigInteger),
    timestamp(),
    ref("reviewed_by", "admins.id"),
    Column("evidence_note", String(350)),
    UniqueConstraint("customer_id", "provider", "claimed_reference"),
    UniqueConstraint("provider", "confirmed_reference"),
    CheckConstraint("status in ('pending','verified','rejected','reversed')"),
)
models = table(
    "models",
    identity(),
    Column("provider", String(40), nullable=False),
    Column("upstream_id", String(200), nullable=False),
    Column("name", String(150), nullable=False),
    Column("family", String(60), nullable=False),
    Column("category", String(60), nullable=False),
    Column("description", String(400), nullable=False),
    Column("availability", String(24), nullable=False),
    Column("pricing_source", String(250)),
    Column("observed_on", String(10)),
    Column("input_hosh_1k", Numeric(20, 8)),
    Column("output_hosh_1k", Numeric(20, 8)),
    Column("visible", Boolean, nullable=False, default=False),
    timestamp("updated_at"),
    UniqueConstraint("provider", "upstream_id"),
)
events = table(
    "events",
    identity(),
    Column("kind", String(30), nullable=False, index=True),
    Column("source", String(70), nullable=False),
    ref("customer_id", "customers.id", index=True),
    timestamp(),
)
Index("ix_events_time", events.c.created_at)
tickets = table(
    "tickets",
    identity(),
    ref("customer_id", "customers.id", nullable=False, index=True),
    Column("body", String(1200), nullable=False),
    Column("reply", String(1200)),
    Column("status", String(15), nullable=False, default="open"),
    timestamp(),
)
notes = table(
    "customer_notes",
    identity(),
    ref("customer_id", "customers.id", nullable=False, index=True),
    ref("admin_id", "admins.id", nullable=False),
    Column("body", String(500), nullable=False),
    timestamp(),
)
audit = table(
    "audit_log",
    identity(),
    ref("admin_id", "admins.id"),
    Column("action", String(60), nullable=False),
    Column("target", String(120), nullable=False),
    Column("detail", sa.JSON, nullable=False),
    timestamp(),
)
updates = table(
    "telegram_updates",
    Column("id", BigInteger, primary_key=True, autoincrement=False),
    timestamp(),
)
outbox = table(
    "notification_outbox",
    identity(),
    Column("method", String(30), nullable=False),
    Column("payload", sa.JSON, nullable=False),
    Column("attempts", Integer, nullable=False, default=0),
    Column("state", String(20), nullable=False, default="queued"),
    timestamp("next_at"),
    Column("error_code", String(60)),
    timestamp(),
)
Index("ix_outbox_state_due", outbox.c.state, outbox.c.next_at)
announcements = table(
    "announcements",
    identity(),
    Column("body", String(600), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    timestamp(),
)
feature_flags = table(
    "feature_flags",
    Column("name", String(40), primary_key=True),
    Column("enabled", Boolean, nullable=False),
)
provider_secrets = table(
    "provider_secrets",
    Column("provider", String(40), primary_key=True),
    Column("ciphertext", Text, nullable=False),
    timestamp("updated_at"),
)
provider_jobs = table(
    "provider_jobs",
    identity(),
    Column("provider", String(40), nullable=False),
    Column("kind", String(30), nullable=False),
    Column("result", String(60), nullable=False),
    Column("affected", Integer, nullable=False, default=0),
    timestamp(),
)
rate_windows = table(
    "rate_windows",
    Column("scope", String(30), primary_key=True),
    Column("key", String(64), primary_key=True),
    Column("bucket", BigInteger, primary_key=True),
    Column("count", Integer, nullable=False),
)
wallets = table(
    "wallets",
    ref("customer_id", "customers.id", primary_key=True),
    Column("balance_irr", BigInteger, nullable=False, default=0),
    CheckConstraint("balance_irr >= 0"),
)
payment_intents = table(
    "payment_intents",
    identity(),
    ref("customer_id", "customers.id", nullable=False, index=True),
    Column("gateway", String(30), nullable=False),
    Column("external_id", String(100)),
    Column("amount_irr", BigInteger, nullable=False),
    Column("status", String(20), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    timestamp(),
    UniqueConstraint("customer_id", "idempotency_key"),
    UniqueConstraint("gateway", "external_id"),
    CheckConstraint("amount_irr > 0"),
    CheckConstraint("status in ('pending','failed','settled','refunded')"),
)
ledger = table(
    "ledger",
    identity(),
    ref("customer_id", "wallets.customer_id", nullable=False, index=True),
    Column("kind", String(30), nullable=False),
    Column("amount_irr", BigInteger, nullable=False),
    Column("balance_irr", BigInteger, nullable=False),
    Column("idempotency_key", String(120), nullable=False, unique=True),
    Column("reason", String(350), nullable=False),
    timestamp(),
    CheckConstraint("amount_irr <> 0 and balance_irr >= 0"),
)
refunds = table(
    "refunds",
    identity(),
    ref("payment_id", "payment_intents.id", nullable=False, unique=True),
    Column("external_id", String(100), nullable=False),
    Column("gateway", String(30), nullable=False),
    Column("amount_irr", BigInteger, nullable=False),
    timestamp(),
    UniqueConstraint("gateway", "external_id"),
    CheckConstraint("amount_irr > 0"),
)
reconciliations = table(
    "reconciliations",
    identity(),
    ref("payment_id", "payment_intents.id", nullable=False),
    Column("gateway", String(30), nullable=False),
    Column("event_id", String(100), nullable=False),
    Column("result", String(20), nullable=False),
    Column("amount_irr", BigInteger, nullable=False),
    Column("external_id", String(100), nullable=False),
    timestamp(),
    UniqueConstraint("gateway", "event_id"),
)
pricing_rules = table(
    "pricing_rules",
    identity(),
    ref("model_id", "models.id", nullable=False),
    timestamp(),
    Column("markup_bps", Integer, nullable=False),
    Column("input_cost_irr_1m", BigInteger),
    Column("output_cost_irr_1m", BigInteger),
    Column("effective_at", BigInteger, nullable=False),
    ref("admin_id", "admins.id", nullable=False),
    CheckConstraint("markup_bps >= 0 and markup_bps <= 100000"),
)
usage = table(
    "usage_records",
    identity(),
    ref("customer_id", "wallets.customer_id", nullable=False, index=True),
    ref("pricing_rule_id", "pricing_rules.id", nullable=False),
    Column("request_id", String(120), unique=True, nullable=False),
    Column("provider", String(40), nullable=False),
    Column("input_tokens", BigInteger, nullable=False),
    Column("output_tokens", BigInteger, nullable=False),
    Column("wholesale_irr", BigInteger, nullable=False),
    Column("retail_irr", BigInteger, nullable=False),
    timestamp(),
    CheckConstraint(
        "input_tokens >= 0 and output_tokens >= 0 and wholesale_irr >= 0 and retail_irr >= wholesale_irr"
    ),
)


def engine_for(url):
    engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")

    return engine


def insert(connection, target):
    factory = pg_insert if connection.dialect.name == "postgresql" else sqlite_insert
    return factory(target)


def row(connection, statement):
    return connection.execute(statement).mappings().first()


def rows(connection, statement):
    return connection.execute(statement).mappings().all()


def record_audit(connection, admin_id, action, target, detail=None):
    connection.execute(
        audit.insert().values(
            admin_id=admin_id,
            action=action,
            target=str(target),
            detail=detail or {},
        )
    )
