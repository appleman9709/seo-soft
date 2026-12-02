"""Explicit local connection only; never discover credentials or migrate at startup."""

from alembic import context
from sqlalchemy import Connection, MetaData

config = context.config
# No product tables until T01. Extensions are managed explicitly by the revision.
target_metadata = MetaData()

if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
    )
else:
    connection = config.attributes.get("connection")
    if not isinstance(connection, Connection):
        raise RuntimeError("MIGRATION_CONNECTION_REQUIRED")
    context.configure(connection=connection, target_metadata=target_metadata)

with context.begin_transaction():
    context.run_migrations()
