"""Read saved GSC facts without exposing OAuth grants to project readers."""

from alembic import op

revision = "0014_gsc_metrics"
down_revision = "0013_gsc_daily"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE POLICY gsc_metrics_read ON gsc_grant_daily FOR SELECT
        TO seo_optimus_app USING (
            workspace_id = public.workspace_scope()
            AND project_id = public.project_scope()
            AND public.can_project(workspace_id, project_id)
        )
    """)


def downgrade() -> None:
    op.execute("DROP POLICY gsc_metrics_read ON gsc_grant_daily")
