"""Durable jobs, scoped lifecycle and narrowly privileged control discovery."""

from pathlib import Path

from alembic import op

revision = "0003_jobs"
down_revision = "0002_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    directory = Path(__file__).parent
    op.execute((directory / "0003_jobs_schema.sql").read_text())
    op.execute((directory / "0003_jobs_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("JOBS_DOWNGRADE_REQUIRES_REVIEW")
