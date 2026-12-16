"""Local worker plus restartable SQL outbox/reaper/scheduler control loop."""

from threading import Event, Thread
from uuid import UUID

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc.runtime import google_runtime
from seo_optimus_backend.jobs.runtime import control_loop
from seo_optimus_backend.local import BOOTSTRAP_QUEUE, WORKER_NAME, LocalServices
from seo_optimus_worker.app import create_celery


def main() -> None:
    settings = LocalServices()
    settings.worker_pidfile.parent.mkdir(mode=0o700, exist_ok=True)
    runtime = google_runtime(settings)
    app = create_celery(settings, google_oauth=runtime.adapter if runtime else None)
    if runtime:
        runtime.publish_worker()

    def publish(job_id: UUID) -> None:
        app.send_task("jobs.execute", args=[str(job_id)], queue="control", retry=False)

    stop = Event()
    controller = Thread(
        target=control_loop, args=(stop, publish), daemon=True, name="job-control"
    )
    controller.start()
    try:
        app.worker_main(
            [
                "worker",
                "--pool=solo",
                "--concurrency=1",
                f"--queues={BOOTSTRAP_QUEUE},control",
                f"--hostname={WORKER_NAME}",
                f"--pidfile={settings.worker_pidfile}",
                "--loglevel=WARNING",
                "--without-gossip",
                "--without-mingle",
            ]
        )
    finally:
        stop.set()
        controller.join(timeout=5)


if __name__ == "__main__":
    try:
        main()
    except ConfigurationError:
        raise SystemExit("CONFIG_INVALID (values withheld)") from None
