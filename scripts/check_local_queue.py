"""Send one synthetic UUID through the real local Celery worker; no eager mode."""

from uuid import uuid4

from seo_optimus_backend.local import BOOTSTRAP_QUEUE
from seo_optimus_worker.app import create_celery


def main() -> None:
    nonce = str(uuid4())
    with create_celery() as app:
        result = app.send_task(
            "bootstrap.echo",
            args=[nonce],
            queue=BOOTSTRAP_QUEUE,
            expires=15,
        )
        try:
            if result.get(timeout=8, propagate=True) != nonce:
                raise ValueError("QUEUE_ROUNDTRIP_MISMATCH")
        finally:
            result.forget()
    print("QUEUE_ROUNDTRIP_OK (synthetic UUID, real local worker)")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("QUEUE_ROUNDTRIP_FAILED (details withheld)") from None
