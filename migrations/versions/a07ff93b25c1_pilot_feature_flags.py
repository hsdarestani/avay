"""Allow owners to pause claim intake and announcement display."""

import sqlalchemy as sa
from alembic import op

revision = "a07ff93b25c1"
down_revision = "15b6212aa87e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "feature_flags",
        sa.Column("name", sa.String(40), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )


def downgrade():
    op.drop_table("feature_flags")
