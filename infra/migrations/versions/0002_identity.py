"""Identity and tenant policies, immutable SQL snapshot.

Revision ID: 0002_identity
Revises: 0001_bootstrap
"""

from pathlib import Path

from alembic import op

revision = "0002_identity"
down_revision = "0001_bootstrap"
branch_labels = None
depends_on = None


def upgrade() -> None:
    directory = Path(__file__).parent
    op.execute((directory / "0002_identity_schema.sql").read_text())
    op.execute((directory / "0002_identity_rls.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("IDENTITY_DOWNGRADE_REQUIRES_REVIEW")
