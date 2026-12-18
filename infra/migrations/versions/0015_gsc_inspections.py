"""Scoped, append-only URL Inspection results."""

from pathlib import Path

from alembic import op

revision = "0015_gsc_inspections"
down_revision = "0014_gsc_metrics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade() -> None:
    raise RuntimeError("GSC_DOWNGRADE_REQUIRES_REVIEW")
