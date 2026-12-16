"""Local GSC authorization lifecycle. No live credentials."""

from pathlib import Path

from alembic import op

revision = "0009_gsc"
down_revision = "0008_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade() -> None:
    raise RuntimeError("GSC_DOWNGRADE_REQUIRES_REVIEW")
