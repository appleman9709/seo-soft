"""Scoped task management and append-only comments."""

from pathlib import Path

from alembic import op

revision = "0008_tasks"
down_revision = "0007_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    source = Path(__file__).parent
    op.execute((source / "0008_tasks_schema.sql").read_text())
    op.execute((source / "0008_tasks_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("TASKS_DOWNGRADE_REQUIRES_REVIEW")
