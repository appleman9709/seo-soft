"""Selective JS/PSI observations; original crawl reports stay immutable."""

from pathlib import Path

from alembic import op

revision = "0006_enrichment"
down_revision = "0005_crawl"
branch_labels = None
depends_on = None


def upgrade() -> None:
    source = Path(__file__).parent
    op.execute((source / "0006_enrichment_schema.sql").read_text())
    op.execute((source / "0006_enrichment_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("ENRICHMENT_DOWNGRADE_REQUIRES_REVIEW")
