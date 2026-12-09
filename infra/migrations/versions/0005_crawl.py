"""Durable HTML crawl frontier, observations, artifacts and rate guard."""

from pathlib import Path

from alembic import op

revision = "0005_crawl"
down_revision = "0004_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    directory = Path(__file__).parent
    op.execute((directory / "0005_crawl_schema.sql").read_text())
    op.execute((directory / "0005_crawl_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("CRAWL_DOWNGRADE_REQUIRES_REVIEW")
