from alembic import context

from avay.config import Settings
from avay.db import engine_for, metadata

if context.is_offline_mode():
    raise RuntimeError("Run AVAY migrations against a database connection")
with engine_for(Settings.from_env().database_url).connect() as connection:
    context.configure(
        connection=connection, target_metadata=metadata, render_as_batch=False
    )
    with context.begin_transaction():
        context.run_migrations()
