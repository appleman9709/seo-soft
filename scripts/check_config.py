"""Offline configuration validation; never print configuration or secret values."""

import argparse

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.local import LocalServices


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-secrets", action="store_true")
    args = parser.parse_args()
    try:
        services = LocalServices()
        if args.check_secrets:
            services.postgres_password()
            services.redis_password()
            services.storage_credentials()
    except ConfigurationError:
        raise SystemExit("CONFIG_INVALID (values withheld)") from None
    print("CONFIG_VALID" if not args.check_secrets else "CONFIG_AND_LOCAL_FILES_VALID")


if __name__ == "__main__":
    main()
