"""Local Celery worker: dispatch SQL jobs with server-side adapters only."""

import logging
from urllib.parse import quote
from uuid import UUID

from celery import Celery

from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.local import BOOTSTRAP_QUEUE, LocalServices
from seo_optimus_backend.telemetry import Operation, correlation, telemetry


def create_celery(
    settings: LocalServices | None = None, *, google_oauth: GoogleOAuth | None = None
) -> Celery:
    settings = settings or LocalServices()
    password = quote(settings.redis_password(), safe="")
    app = Celery(
        "seo_optimus_bootstrap",
        broker=f"redis://:{password}@127.0.0.1:{settings.config.redis_port}/1",
        backend=f"redis://:{password}@127.0.0.1:{settings.config.redis_port}/2",
    )
    app.conf.update(
        task_default_queue=BOOTSTRAP_QUEUE,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        result_accept_content=["json"],
        result_expires=60,
        task_publish_retry=False,
        broker_connection_timeout=1,
        broker_connection_retry_on_startup=False,
        worker_prefetch_multiplier=1,
        broker_transport_options={"socket_connect_timeout": 1, "socket_timeout": 1},
        redis_socket_connect_timeout=1,
        redis_socket_timeout=1,
        timezone="UTC",
        enable_utc=True,
    )

    @app.task(name="bootstrap.echo", serializer="json")
    def echo(nonce: str) -> str:
        return str(UUID(nonce, version=4))

    @app.task(
        name="jobs.execute",
        shared=False,
        serializer="json",
        acks_late=True,
        reject_on_worker_lost=True,
        ignore_result=True,
    )
    def execute_job(job_id: str) -> None:
        from seo_optimus_backend.identity.repository import local_engine
        from seo_optimus_backend.jobs.runtime import control_engine, execute

        try:
            identifier = UUID(job_id)
            with correlation(job_id=identifier), telemetry().observe(Operation.JOB):
                execute(
                    identifier,
                    local_engine(),
                    control_engine(),
                    google_oauth=google_oauth,
                )
        except Exception:
            # SQL state remains recoverable; never let Celery log raw DB errors.
            logging.getLogger(__name__).warning("JOB_EXECUTION_FAILED")

    return app
