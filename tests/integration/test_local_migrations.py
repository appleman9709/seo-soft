"""Opt-in PostgreSQL migration checks in disposable synthetic databases only."""

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.migration import MigrationContext
from alembic.util.exc import CommandError
from psycopg import sql
from scripts.migrate_local import migration_config, migration_connection
from sqlalchemy import inspect, text

from seo_optimus_backend.local import PROBE_ROLE, LocalServices

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Opt-in local PostgreSQL; creates/drops only own UUID test databases",
)


@pytest.fixture
def database() -> Iterator[str]:
    settings = LocalServices(ROOT)
    name = "seo_optimus_migration_test_" + uuid4().hex
    with psycopg.connect(
        host="127.0.0.1",
        port=settings.config.postgres_port,
        dbname="postgres",
        user="postgres",
        password=settings.operator_password_for_setup(),
        autocommit=True,
        connect_timeout=2,
    ) as admin:
        admin.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(
                sql.Identifier(name)
            )
        )
        try:
            yield name
        finally:
            admin.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )


def test_fresh_migration_extensions_and_no_product_tables(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        assert inspect(connection).get_table_names() == []
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0001_bootstrap")
        assert (
            MigrationContext.configure(connection).get_current_revision()
            == "0001_bootstrap"
        )
        assert inspect(connection).get_table_names() == ["alembic_version"]
        extensions: dict[str, str] = {
            row[0]: row[1]
            for row in connection.exec_driver_sql(
                "SELECT extname, extversion FROM pg_extension"
            )
        }
        assert extensions["vector"] == "0.8.7"
        assert "pgcrypto" in extensions
        assert (
            connection.exec_driver_sql(
                "SELECT '[1,2]'::vector <-> '[1,2]'::vector"
            ).scalar_one()
            == 0
        )
        assert (
            connection.exec_driver_sql(
                "SELECT gen_random_uuid() IS NOT NULL"
            ).scalar_one()
            is True
        )
        command.current(config)


def test_repeated_upgrade_preserves_existing_extension(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        connection.exec_driver_sql("CREATE EXTENSION vector WITH SCHEMA public")
        oid = connection.exec_driver_sql(
            "SELECT oid FROM pg_extension WHERE extname='vector'"
        ).scalar_one()
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        assert (
            connection.exec_driver_sql(
                "SELECT oid FROM pg_extension WHERE extname='vector'"
            ).scalar_one()
            == oid
        )


def test_transaction_failure_rolls_back_and_retry_recovers(database: str) -> None:
    with pytest.raises(RuntimeError, match="synthetic transaction failure"):
        with migration_connection(LocalServices(ROOT), database) as connection:
            config = migration_config(ROOT)
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            raise RuntimeError("synthetic transaction failure")
    with migration_connection(LocalServices(ROOT), database) as connection:
        assert inspect(connection).get_table_names() == []
        assert (
            connection.exec_driver_sql(
                "SELECT count(*) FROM pg_extension "
                "WHERE extname IN ('vector','pgcrypto')"
            ).scalar_one()
            == 0
        )
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        assert (
            MigrationContext.configure(connection).get_current_revision()
            == "0015_gsc_inspections"
        )


def test_unknown_revision_fails_closed(database: str) -> None:
    settings = LocalServices(ROOT)
    with migration_connection(settings, database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with pytest.raises(CommandError):
        with migration_connection(settings, database) as connection:
            connection.exec_driver_sql(
                "UPDATE alembic_version SET version_num='synthetic_unknown'"
            )
            config = migration_config(ROOT)
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    with migration_connection(settings, database) as connection:
        assert (
            MigrationContext.configure(connection).get_current_revision()
            == "0015_gsc_inspections"
        )


def test_usage_upgrade_preserves_previous_job(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0003_jobs")
        reference = uuid4()
        statements = [
            "INSERT INTO users(id,issuer,oidc_sub) VALUES(:id,'synthetic','previous')",
            "INSERT INTO workspaces(id,owner_id,name,timezone,monthly_budget_usd) "
            "VALUES(:id,:id,'synthetic','UTC',3)",
            "INSERT INTO projects(id,workspace_id,name,primary_url,timezone,"
            "default_locale) VALUES(:id,:id,'synthetic','https://example.com/',"
            "'UTC','ru-KZ')",
            "INSERT INTO jobs(id,workspace_id,project_id,type,status,payload,"
            "requested_by,request_id,idempotency_key,request_hash,available_at) "
            "VALUES(:id,:id,:id,'system.checkpoint','queued','{}',:id,:id,:id,"
            "'synthetic',now())",
        ]
        for statement in statements:
            connection.execute(text(statement), {"id": reference})
        command.upgrade(config, "head")
        assert connection.execute(
            text("SELECT status,payload,request_hash FROM jobs WHERE id=:id"),
            {"id": reference},
        ).one() == ("queued", {}, "synthetic")
        budget, stopped = connection.execute(
            text(
                "SELECT monthly_budget_usd,operations_stopped "
                "FROM workspaces WHERE id=:id"
            ),
            {"id": reference},
        ).one()
        assert budget == 3 and stopped is False
        command.check(config)


def test_crawl_upgrade_from_previous_preserves_usage_schema(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0004_usage")
        old_tables = set(inspect(connection).get_table_names())
        assert "usage_reservations" in old_tables and "crawl_runs" not in old_tables
        connection.exec_driver_sql(
            "CREATE TABLE synthetic_crawl_preserved (value integer)"
        )
        connection.exec_driver_sql("INSERT INTO synthetic_crawl_preserved VALUES (42)")
        command.upgrade(config, "head")
        assert old_tables <= set(inspect(connection).get_table_names())
        assert (
            connection.exec_driver_sql(
                "SELECT value FROM synthetic_crawl_preserved"
            ).scalar_one()
            == 42
        )
        connection.exec_driver_sql("DROP TABLE synthetic_crawl_preserved")
        command.check(config)


def test_enrichment_upgrade_preserves_previous_crawl(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0005_crawl")
        previous = set(inspect(connection).get_table_names())
        reference = uuid4()
        statements = [
            "INSERT INTO users(id,issuer,oidc_sub) "
            "VALUES(:id,'synthetic-t07','preserved')",
            "INSERT INTO workspaces(id,owner_id,name,timezone) "
            "VALUES(:id,:id,'synthetic','UTC')",
            "INSERT INTO projects(id,workspace_id,name,primary_url,"
            "timezone,default_locale) "
            "VALUES(:id,:id,'synthetic','https://example.com/','UTC','ru')",
            "INSERT INTO jobs(id,workspace_id,project_id,type,status,payload,"
            "requested_by,"
            "request_id,idempotency_key,request_hash,available_at) VALUES(:id,:id,:id,"
            "'crawl.html','succeeded','{}',:id,:id,:id,'synthetic-t07',now())",
            "INSERT INTO crawl_runs(id,workspace_id,project_id,job_id,"
            "start_url,hosts,source,"
            "mode,limits) VALUES(:id,:id,:id,:id,'https://example.com/','[\"example.com\"]',"
            "'synthetic','full','{}')",
            "INSERT INTO pages(id,workspace_id,project_id,normalized_url,original_url,"
            "url_hash) VALUES(:id,:id,:id,'https://example.com/','https://example.com/','synthetic')",
        ]
        for statement in statements:
            connection.execute(text(statement), {"id": reference})
        command.upgrade(config, "head")
        assert previous <= set(inspect(connection).get_table_names())
        assert (
            connection.execute(
                text("SELECT normalized_url FROM pages WHERE id=:id"), {"id": reference}
            ).scalar_one()
            == "https://example.com/"
        )
        assert (
            connection.execute(
                text("SELECT status FROM jobs WHERE id=:id"), {"id": reference}
            ).scalar_one()
            == "succeeded"
        )
        command.check(config)


def test_audit_upgrade_from_previous_preserves_enrichment(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0006_enrichment")
        reference = uuid4()
        statements = [
            "INSERT INTO users(id,issuer,oidc_sub) VALUES(:id,'synthetic-t08','old')",
            "INSERT INTO workspaces(id,owner_id,name,timezone) "
            "VALUES(:id,:id,'synthetic','UTC')",
            "INSERT INTO projects(id,workspace_id,name,primary_url,timezone,"
            "default_locale) VALUES(:id,:id,'synthetic','https://example.com/','UTC','ru')",
            "INSERT INTO jobs(id,workspace_id,project_id,type,status,payload,"
            "requested_by,request_id,idempotency_key,request_hash,available_at) "
            "VALUES(:id,:id,:id,'crawl.html','succeeded','{}',:id,:id,:id,'old',now())",
            "INSERT INTO crawl_runs(id,workspace_id,project_id,job_id,start_url,hosts,"
            "source,mode,limits) VALUES(:id,:id,:id,:id,'https://example.com/',"
            "'[\"example.com\"]','synthetic','full','{}')",
            "INSERT INTO crawl_frontier(id,workspace_id,project_id,run_id,url,"
            "url_hash,fetch_url,origin,kind,state,depth,available_at) "
            "VALUES(:id,:id,:id,:id,'https://example.com/','synthetic',"
            "'https://example.com/','https://example.com','page','done',0,now())",
            "INSERT INTO crawl_enrichments(id,workspace_id,project_id,job_id,"
            "crawl_run_id,source_complete,candidates,selected) "
            "VALUES(:id,:id,:id,:id,:id,true,0,0)",
        ]
        for statement in statements:
            connection.execute(text(statement), {"id": reference})
        command.upgrade(config, "head")
        assert connection.execute(
            text(
                "SELECT source_complete,candidates FROM crawl_enrichments WHERE id=:id"
            ),
            {"id": reference},
        ).one() == (True, 0)
        assert connection.execute(
            text("SELECT state,discovery FROM crawl_frontier WHERE id=:id"),
            {"id": reference},
        ).one() == ("done", None)
        for table in ("audit_runs", "audit_findings", "audit_issues"):
            enabled, forced = connection.execute(
                text(
                    "SELECT relrowsecurity,relforcerowsecurity FROM pg_class "
                    "WHERE relname=:table"
                ),
                {"table": table},
            ).one()
            assert enabled and forced
        command.check(config)


def test_tasks_upgrade_preserves_audit_report(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0007_audit")
        reference = uuid4()
        statements = [
            "INSERT INTO users(id,issuer,oidc_sub) VALUES(:id,'synthetic-t09','old')",
            "INSERT INTO workspaces(id,owner_id,name,timezone) "
            "VALUES(:id,:id,'synthetic','UTC')",
            "INSERT INTO projects(id,workspace_id,name,primary_url,"
            "timezone,default_locale) "
            "VALUES(:id,:id,'synthetic','https://example.com/','UTC','en')",
            "INSERT INTO jobs(id,workspace_id,project_id,type,status,payload,"
            "requested_by,"
            "request_id,idempotency_key,request_hash,available_at) "
            "VALUES(:id,:id,:id,'crawl.html','succeeded','{}',:id,:id,:id,'old',now())",
            "INSERT INTO crawl_runs(id,workspace_id,project_id,job_id,start_url,hosts,"
            "source,mode,limits) VALUES(:id,:id,:id,:id,'https://example.com/',"
            "'[\"example.com\"]','synthetic','full','{}')",
            "INSERT INTO audit_runs(id,workspace_id,project_id,job_id,crawl_run_id,"
            "registry_version,mode,source_complete,subjects,expected,rules_snapshot) "
            "VALUES(:id,:id,:id,:id,:id,'t08-v2','full',true,1,1,'[]')",
        ]
        for statement in statements:
            connection.execute(text(statement), {"id": reference})
        command.upgrade(config, "head")
        assert connection.execute(
            text(
                "SELECT registry_version,source_complete FROM audit_runs WHERE id=:id"
            ),
            {"id": reference},
        ).one() == ("t08-v2", True)
        for table in ("seo_tasks", "task_comments"):
            assert connection.execute(
                text(
                    "SELECT relrowsecurity AND relforcerowsecurity "
                    "FROM pg_class WHERE relname=:name"
                ),
                {"name": table},
            ).scalar_one()
        command.check(config)


def test_probe_role_cannot_install_bootstrap_extensions(database: str) -> None:
    settings = LocalServices(ROOT)
    with psycopg.connect(
        host="127.0.0.1",
        port=settings.config.postgres_port,
        dbname=database,
        user=PROBE_ROLE,
        password=settings.postgres_password(),
        connect_timeout=2,
    ) as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("CREATE EXTENSION vector")


def test_gsc_upgrade_from_tasks(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0008_tasks")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname='gsc_fixture_connections'"
        ).scalar_one()
        command.check(config)


def test_daily_upgrade_from_gsc(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0009_gsc")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname='gsc_fixture_daily'"
        ).scalar_one()
        command.check(config)


def test_grant_upgrade_from_daily(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0010_gsc_daily")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname='gsc_grants'"
        ).scalar_one()
        command.check(config)


def test_property_upgrade_from_grants(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0011_gsc_grants")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname='gsc_grants'"
        ).scalar_one()
        command.check(config)


def test_grant_daily_upgrade_from_property(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0012_gsc_property")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname='gsc_grant_daily'"
        ).scalar_one()
        command.check(config)


def test_metrics_upgrade_from_grant_daily(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0013_gsc_daily")
        command.upgrade(config, "head")
        assert (
            connection.exec_driver_sql(
                "SELECT cmd FROM pg_policies WHERE tablename='gsc_grant_daily' "
                "AND policyname='gsc_metrics_read'"
            ).scalar_one()
            == "SELECT"
        )
        command.check(config)


def test_inspections_upgrade_from_metrics(database: str) -> None:
    with migration_connection(LocalServices(ROOT), database) as connection:
        config = migration_config(ROOT)
        config.attributes["connection"] = connection
        command.upgrade(config, "0014_gsc_metrics")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname='gsc_inspections'"
        ).scalar_one()
        command.check(config)
