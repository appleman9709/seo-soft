"""Local operator: provision isolated DB groups/login and a private mock signing key."""

import os
import secrets

import psycopg
from psycopg import sql

from seo_optimus_backend.local import APP_ROLE, CONTROL_ROLE, LocalServices


def main() -> None:
    settings = LocalServices()
    directory = settings.worker_pidfile.parent
    if directory.is_symlink():
        raise ValueError("IDENTITY_SETUP_INVALID")
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise ValueError("IDENTITY_SETUP_INVALID")
    for filename in ("app_password", "auth_key", "control_password"):
        path = directory / filename
        if path.is_symlink():
            raise ValueError("IDENTITY_SETUP_INVALID")
        if not path.exists():
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as stream:
                stream.write(secrets.token_hex(32) + "\n")
    settings.auth_key()
    password = settings.app_password()
    with psycopg.connect(
        host="127.0.0.1",
        port=settings.config.postgres_port,
        dbname="seo_optimus",
        user="postgres",
        password=settings.operator_password_for_setup(),
        connect_timeout=2,
    ) as connection:
        connection.execute("SET log_statement = 'none'")
        connection.execute("SET log_min_error_statement = 'panic'")
        connection.execute("SELECT pg_advisory_xact_lock(27002028)")
        for role in (
            "seo_optimus_app",
            "seo_optimus_migrate",
            "seo_optimus_backup",
            APP_ROLE,
            CONTROL_ROLE,
        ):
            existing = connection.execute(
                "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, "
                "rolreplication, rolcanlogin FROM pg_roles WHERE rolname=%s",
                (role,),
            ).fetchone()
            if existing is not None:
                if any(existing[:5]) or existing[5] != (
                    role in {APP_ROLE, CONTROL_ROLE}
                ):
                    raise ValueError("IDENTITY_ROLE_REQUIRES_REVIEW")
            else:
                connection.execute(
                    sql.SQL(
                        "CREATE ROLE {} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB "
                        "NOCREATEROLE NOREPLICATION"
                    ).format(sql.Identifier(role))
                )
                if role in {APP_ROLE, CONTROL_ROLE}:
                    connection.execute(
                        sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                            sql.Identifier(role),
                            sql.Literal(
                                password
                                if role == APP_ROLE
                                else settings.control_password()
                            ),
                        )
                    )
            inherited = connection.execute(
                "SELECT parent.rolname, m.admin_option FROM pg_auth_members m "
                "JOIN pg_roles parent ON parent.oid=m.roleid "
                "JOIN pg_roles child ON child.oid=m.member WHERE child.rolname=%s",
                (role,),
            ).fetchall()
            if any(
                parent != "seo_optimus_app" or admin or role != APP_ROLE
                for parent, admin in inherited
            ):
                raise ValueError("IDENTITY_ROLE_REQUIRES_REVIEW")
        connection.execute(
            sql.SQL("GRANT seo_optimus_app TO {}").format(sql.Identifier(APP_ROLE))
        )
        connection.execute(
            sql.SQL("GRANT CONNECT ON DATABASE seo_optimus TO {}").format(
                sql.Identifier(APP_ROLE)
            )
        )
        connection.execute(
            sql.SQL("GRANT CONNECT ON DATABASE seo_optimus TO {}").format(
                sql.Identifier(CONTROL_ROLE)
            )
        )
    for role, credential in (
        (APP_ROLE, password),
        (CONTROL_ROLE, settings.control_password()),
    ):
        with psycopg.connect(
            host="127.0.0.1",
            port=settings.config.postgres_port,
            dbname="seo_optimus",
            user=role,
            password=credential,
            connect_timeout=2,
        ) as connection:
            if connection.execute("SELECT 1").fetchone() != (1,):
                raise ValueError("IDENTITY_LOGIN_INVALID")
    print("LOCAL_IDENTITY_READY (existing credentials preserved)")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("IDENTITY_SETUP_FAILED (details withheld)") from None
