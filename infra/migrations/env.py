"""Explicit local connection only; never discover credentials or migrate at startup."""

from alembic import context
from sqlalchemy import Connection

from seo_optimus_backend.audit import models as audit_models
from seo_optimus_backend.crawl import models as crawl_models
from seo_optimus_backend.enrichment import models as enrichment_models
from seo_optimus_backend.gsc import models as gsc_models
from seo_optimus_backend.identity.models import Base
from seo_optimus_backend.jobs import models as jobs_models
from seo_optimus_backend.tasks import models as tasks_models
from seo_optimus_backend.usage import models as usage_models

assert gsc_models.FixtureConnection.metadata is Base.metadata
assert jobs_models.Job.metadata is Base.metadata
assert usage_models.Quote.metadata is Base.metadata
assert crawl_models.Run.metadata is Base.metadata
assert enrichment_models.Enrichment.metadata is Base.metadata
assert audit_models.Audit.metadata is Base.metadata
assert tasks_models.Task.metadata is Base.metadata

config = context.config
target_metadata = Base.metadata

if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
    )
else:
    connection = config.attributes.get("connection")
    if not isinstance(connection, Connection):
        raise RuntimeError("MIGRATION_CONNECTION_REQUIRED")
    context.configure(connection=connection, target_metadata=target_metadata)

with context.begin_transaction():
    context.run_migrations()
