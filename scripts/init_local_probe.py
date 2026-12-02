"""Provision a local non-admin health login; never use it for tenant data."""

import os
import secrets

import psycopg
from psycopg import sql

from seo_optimus_backend.local import PROBE_ROLE, LocalServices


def main() -> None:
    settings = LocalServices()
    directory = settings.worker_pidfile.parent
    password_file = directory / "postgres_password"
    if directory.is_symlink() or password_file.is_symlink():
        raise ValueError("LOCAL_CREDENTIALS_INVALID")
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise ValueError("LOCAL_CREDENTIALS_INVALID")
    if password_file.exists() and password_file.stat().st_mode & 0o077:
        raise ValueError("LOCAL_CREDENTIALS_INVALID")
    operator_password = settings.operator_password_for_setup()
    with psycopg.connect(
        host="127.0.0.1",
        port=settings.config.postgres_port,
        dbname="seo_optimus",
        user="postgres",
        password=operator_password,
        connect_timeout=2,
    ) as connection:
        # Keep sensitive DDL out of logs in this operator session only.
        connection.execute("SET log_statement = 'none'")
        connection.execute("SET log_min_error_statement = 'panic'")
        connection.execute("SELECT pg_advisory_xact_lock(27002026)")
        exists = connection.execute(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole "
            "FROM pg_roles WHERE rolname = %s",
            (PROBE_ROLE,),
        ).fetchone()
        if exists is not None:
            if any(exists) or not password_file.is_file():
                raise ValueError("LOCAL_PROBE_ROLE_REQUIRES_REVIEW")
        else:
            if not password_file.exists():
                descriptor = os.open(
                    password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
                with os.fdopen(descriptor, "w") as stream:
                    stream.write(secrets.token_hex(32) + "\n")
            if password_file.stat().st_mode & 0o077:
                raise ValueError("LOCAL_CREDENTIALS_INVALID")
            connection.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB "
                    "NOCREATEROLE NOINHERIT NOREPLICATION PASSWORD {}"
                ).format(
                    sql.Identifier(PROBE_ROLE),
                    sql.Literal(settings.postgres_password()),
                )
            )
            connection.execute(
                sql.SQL("GRANT CONNECT ON DATABASE seo_optimus TO {}").format(
                    sql.Identifier(PROBE_ROLE)
                )
            )
    with psycopg.connect(
        host="127.0.0.1",
        port=settings.config.postgres_port,
        dbname="seo_optimus",
        user=PROBE_ROLE,
        password=settings.postgres_password(),
        connect_timeout=2,
    ) as probe:
        if probe.execute("SELECT 1").fetchone() != (1,):
            raise ValueError("LOCAL_PROBE_SETUP_FAILED")
    print("Local health login ready; credentials unchanged on repeated setup.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("LOCAL_PROBE_SETUP_FAILED (details withheld)") from None
