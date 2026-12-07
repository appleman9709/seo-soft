"""Scoped provider quotes, atomic budgets, durable intent and reconciliation."""

from pathlib import Path

from alembic import op

revision = "0004_usage"
down_revision = "0003_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    directory = Path(__file__).parent
    op.execute(
        "ALTER TABLE workspaces ADD COLUMN operations_stopped "
        "boolean NOT NULL DEFAULT false"
    )
    op.execute(
        "ALTER TABLE projects ADD COLUMN operations_stopped "
        "boolean NOT NULL DEFAULT false"
    )
    op.execute((directory / "0004_usage_schema.sql").read_text())
    op.execute((directory / "0004_usage_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("USAGE_DOWNGRADE_REQUIRES_REVIEW")
