"""Grant-backed Search Analytics facts."""

from pathlib import Path

from alembic import op

revision = "0013_gsc_daily"
down_revision = "0012_gsc_property"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade() -> None:
    raise RuntimeError("GSC_DOWNGRADE_REQUIRES_REVIEW")
