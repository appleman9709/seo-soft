"""Start the local API using the validated environment contract."""

import uvicorn

from seo_optimus_backend.config import ConfigurationError, load_settings


def main() -> None:
    try:
        settings = load_settings()
    except ConfigurationError:
        raise SystemExit("CONFIG_INVALID (values withheld)") from None
    uvicorn.run(
        "seo_optimus_api.main:local_application",
        factory=True,
        host="127.0.0.1",
        port=settings.api_port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
