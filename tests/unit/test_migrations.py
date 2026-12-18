"""Offline Alembic graph/SQL/guards. No credentials or database required."""

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from scripts.migrate_local import migration_config, migration_connection

from seo_optimus_backend.local import LocalServices

ROOT = Path(__file__).resolve().parents[2]


def test_single_bootstrap_head_and_offline_sql() -> None:
    config = migration_config(ROOT)
    assert ScriptDirectory.from_config(config).get_heads() == ["0015_gsc_inspections"]
    stream = StringIO()
    config.output_buffer = stream
    command.upgrade(config, "0001_bootstrap", sql=True)
    result = stream.getvalue()
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto" in result
    assert "CREATE EXTENSION IF NOT EXISTS vector" in result
    assert "CREATE TABLE alembic_version" in result
    assert "CREATE TABLE projects" not in result
    assert "CREATE TABLE jobs" not in result
    assert "PASSWORD" not in result


def test_identity_sql_includes_forced_rls_and_no_jobs() -> None:
    config = migration_config(ROOT)
    stream = StringIO()
    config.output_buffer = stream
    command.upgrade(config, "0002_identity", sql=True)
    sql = stream.getvalue()
    for table in (
        "users",
        "workspaces",
        "memberships",
        "projects",
        "project_members",
        "markets",
        "project_domains",
        "audit_events",
    ):
        assert f"CREATE TABLE {table}" in sql
        assert f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY" in sql
    assert "CREATE TABLE jobs" not in sql
    assert "PASSWORD" not in sql


def test_online_alembic_requires_explicit_connection() -> None:
    with pytest.raises(RuntimeError, match="MIGRATION_CONNECTION_REQUIRED"):
        command.upgrade(migration_config(ROOT), "head")


def test_audit_sql_is_append_only_scoped_and_previous_revision_immutable() -> None:
    config = migration_config(ROOT)
    stream = StringIO()
    config.output_buffer = stream
    command.upgrade(config, "0006_enrichment:0007_audit", sql=True)
    sql = stream.getvalue()
    for table in ("audit_runs", "audit_findings", "audit_issues"):
        assert f"CREATE TABLE {table}" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "GRANT SELECT,INSERT" in sql and "GRANT UPDATE" not in sql
    assert "ADD COLUMN discovery" in sql
    assert "PASSWORD" not in sql
    with pytest.raises(RuntimeError, match="AUDIT_DOWNGRADE_REQUIRES_REVIEW"):
        command.downgrade(config, "0007_audit:0006_enrichment", sql=True)


def test_migration_database_guard_precedes_credentials(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_INVALID"):
        with migration_connection(LocalServices(tmp_path), "arbitrary_remote_database"):
            pytest.fail("Must reject database name before connecting")


def test_bootstrap_downgrade_cannot_remove_preexisting_extensions() -> None:
    config = migration_config(ROOT)
    config.output_buffer = StringIO()
    with pytest.raises(RuntimeError, match="BOOTSTRAP_DOWNGRADE_UNSUPPORTED"):
        command.downgrade(config, "0001_bootstrap:base", sql=True)


def test_cli_missing_credentials_fails_without_traceback(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/migrate_local.py"), "upgrade"],
        cwd=ROOT,
        env={**os.environ, "SEO_LOCAL_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 1
    assert result.stderr.strip() == "MIGRATION_FAILED (details withheld)"
    assert result.stdout == ""
