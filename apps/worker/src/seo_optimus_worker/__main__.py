"""Start one local bootstrap worker with a PID file for process liveness."""

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.local import BOOTSTRAP_QUEUE, WORKER_NAME, LocalServices
from seo_optimus_worker.app import create_celery


def main() -> None:
    settings = LocalServices()
    settings.worker_pidfile.parent.mkdir(mode=0o700, exist_ok=True)
    create_celery(settings).worker_main(
        [
            "worker",
            "--pool=solo",
            "--concurrency=1",
            f"--queues={BOOTSTRAP_QUEUE}",
            f"--hostname={WORKER_NAME}",
            f"--pidfile={settings.worker_pidfile}",
            "--loglevel=WARNING",
            "--without-gossip",
            "--without-mingle",
        ]
    )


if __name__ == "__main__":
    try:
        main()
    except ConfigurationError:
        raise SystemExit("CONFIG_INVALID (values withheld)") from None
