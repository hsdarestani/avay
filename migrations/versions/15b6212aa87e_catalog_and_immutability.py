"""Install append-only guards and the source-attributed pilot catalog."""

import sqlalchemy as sa
from alembic import op

revision = "15b6212aa87e"
down_revision = "7cb283c97351"
branch_labels = None
depends_on = None

APPEND_ONLY = (
    "ledger",
    "reconciliations",
    "refunds",
    "usage_records",
    "audit_log",
    "pricing_rules",
)
CATALOG = (
    (
        "dc/gpt-6.2-sol",
        "gpt-6.2-sol",
        "استدلال",
        "مدل متنی با قابلیت استدلال و ورودی تصویر و فایل، طبق فهرست دی‌روتر.",
        "2",
        "10",
    ),
    (
        "dc/gpt-5.6-sol",
        "gpt-5.6-sol",
        "استدلال",
        "گزینه متنی با قابلیت استدلال، پردازش تصویر و PDF.",
        "4",
        "20",
    ),
    (
        "dc/gpt-5.6-terra",
        "gpt-5.6-terra",
        "چندرسانه‌ای",
        "برای ورودی متن، تصویر و فایل‌های PDF.",
        "2",
        "12",
    ),
    (
        "dc/gpt-6-astra",
        "gpt-6-astra",
        "برنامه‌نویسی",
        "برای برنامه‌نویسی و استدلال؛ با پشتیبانی از ورودی تصویر.",
        "10",
        "50",
    ),
    (
        "dc/gpt-6-luna",
        "gpt-6-luna",
        "چندرسانه‌ای",
        "گزینه کم‌هزینه‌تر در این فهرست، با ورودی تصویر و PDF.",
        "0.1",
        "0.5",
    ),
    (
        "dc/gpt-6-sol",
        "gpt-6-sol",
        "استدلال",
        "برای متن و استدلال؛ با ورودی تصویر و فایل.",
        "2",
        "10",
    ),
    (
        "dc/gpt-6.1-sol",
        "gpt-6.1-sol",
        "استدلال",
        "مدل متن و تصویر با امکان ورودی فایل.",
        "2",
        "10",
    ),
    (
        "dc/gpt-6.1-terra",
        "gpt-6.1-terra",
        "چندرسانه‌ای",
        "مدل چندوجهی با ورودی تصویر و فایل.",
        "2",
        "12",
    ),
)


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION avay_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Table % is append-only', TG_TABLE_NAME; END; $$
        """)
    for name in APPEND_ONLY:
        if bind.dialect.name == "postgresql":
            op.execute(
                f"CREATE TRIGGER {name}_immutable BEFORE UPDATE OR DELETE ON {name} "
                "FOR EACH ROW EXECUTE FUNCTION avay_append_only()"
            )
        else:
            for operation in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER {name}_no_{operation.lower()} BEFORE {operation} ON {name} "
                    "BEGIN SELECT RAISE(ABORT, 'append-only table'); END"
                )
    for model_id, name, category, description, price_in, price_out in CATALOG:
        bind.execute(
            sa.text("""
            INSERT INTO models (provider, upstream_id, name, family, category, description,
                 availability, pricing_source, observed_on, input_hosh_1k, output_hosh_1k, visible, updated_at)
            VALUES ('dirouter', :upstream_id, :name, 'OpenAI', :category, :description,
                 'public_snapshot', 'https://ai.apiconsole.ir/#models', '2026-11-29',
                 CAST(:price_in AS NUMERIC), CAST(:price_out AS NUMERIC), true, 1795975200)
        """),
            dict(
                upstream_id=model_id,
                name=name,
                category=category,
                description=description,
                price_in=price_in,
                price_out=price_out,
            ),
        )


def downgrade():
    raise RuntimeError(
        "Preserve AVAY records and append-only guards. Restore a backup for rollback."
    )
