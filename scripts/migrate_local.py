"""Local operator-only Alembic commands. No secrets in URL, argv or error output."""

import argparse
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine
from sqlalchemy.pool import NullPool

from seo_optimus_backend.local import LocalServices


def migration_config(root: Path) -> Config:
    config = Config(str(root / "infra/migrations/alembic.ini"))
    config.set_main_option("script_location", str(root / "infra/migrations"))
    return config


@contextmanager
def migration_connection(
    settings: LocalServices, database: str = "seo_optimus"
) -> Iterator[Connection]:
    if (
        database != "seo_optimus"
        and re.fullmatch(r"seo_optimus_migration_test_[0-9a-f]{32}", database) is None
    ):
        raise ValueError("MIGRATION_DATABASE_INVALID")

    def connect() -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(
            host="127.0.0.1",
            port=settings.config.postgres_port,
            dbname=database,
            user="postgres",
            password=settings.operator_password_for_setup(),
            connect_timeout=2,
            options="-c timezone=UTC",
        )

    engine = create_engine(
        "postgresql+psycopg://",
        creator=connect,
        poolclass=NullPool,
        echo=False,
        hide_parameters=True,
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '30s'")
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(27002027)")
            yield connection
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("upgrade", "current", "check", "sql"))
    args = parser.parse_args()
    try:
        settings = LocalServices()
        config = migration_config(settings.root)
        if args.operation == "sql":
            command.upgrade(config, "head", sql=True)
            return
        with migration_connection(settings) as connection:
            config.attributes["connection"] = connection
            if args.operation == "upgrade":
                command.upgrade(config, "head")
            elif args.operation == "current":
                command.current(config, check_heads=True)
            else:
                command.check(config)
    except Exception:
        raise SystemExit("MIGRATION_FAILED (details withheld)") from None
    print("MIGRATION_OK")


if __name__ == "__main__":
    main()
