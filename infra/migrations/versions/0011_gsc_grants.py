"""Project-scoped Google OAuth grant references."""

from pathlib import Path

from alembic import op

revision = "0011_gsc_grants"
down_revision = "0010_gsc_daily"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade() -> None:
    raise RuntimeError("GSC_DOWNGRADE_REQUIRES_REVIEW")
