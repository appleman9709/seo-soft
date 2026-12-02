"""Local bootstrap extensions; identity and tenant tables belong to T01."""

from alembic import op

revision: str = "0001_bootstrap"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")


def downgrade() -> None:
    # A bootstrap must not remove extensions which might predate this revision.
    raise RuntimeError("BOOTSTRAP_DOWNGRADE_UNSUPPORTED")
