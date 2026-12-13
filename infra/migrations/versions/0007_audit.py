"""Deterministic audit reports and explicit discovery/robot provenance."""

from pathlib import Path

from alembic import op

revision = "0007_audit"
down_revision = "0006_enrichment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    source = Path(__file__).parent
    op.execute((source / "0007_audit_schema.sql").read_text())
    op.execute((source / "0007_audit_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("AUDIT_DOWNGRADE_REQUIRES_REVIEW")
