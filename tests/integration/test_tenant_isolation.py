"""Real app login + forced RLS in disposable synthetic databases only."""

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from scripts.migrate_local import migration_config, migration_connection
from sqlalchemy import Engine, create_engine, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from seo_optimus_api.main import create_app
from seo_optimus_backend.identity.auth import DevVerifier
from seo_optimus_backend.identity.models import Domain, Market, Project
from seo_optimus_backend.identity.repository import (
    AccessError,
    set_scope,
    worker_repository,
)
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.local import APP_ROLE, LocalServices

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Requires explicit local disposable DB opt-in",
)
PROJECT = {
    "name": "Synthetic project",
    "primary_url": "https://example.com/",
    "default_locale": "ru-KZ",
    "timezone": "Asia/Almaty",
    "monthly_budget_usd": "0",
}
WORKSPACE = {"name": "Synthetic workspace", "timezone": "UTC"}


@pytest.fixture
def identity_engine() -> Iterator[Engine]:
    settings = LocalServices(ROOT)
    database = "seo_optimus_migration_test_" + uuid4().hex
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
                sql.Identifier(database)
            )
        )
        engine: Engine | None = None
        try:
            # Verify real previous-version upgrade and preserve preexisting data.
            with migration_connection(settings, database) as connection:
                config = migration_config(ROOT)
                config.attributes["connection"] = connection
                command.upgrade(config, "0001_bootstrap")
                connection.exec_driver_sql(
                    "CREATE TABLE synthetic_preserved (value integer)"
                )
                connection.exec_driver_sql(
                    "INSERT INTO synthetic_preserved VALUES (42)"
                )
                command.upgrade(config, "head")
                assert (
                    connection.exec_driver_sql(
                        "SELECT value FROM synthetic_preserved"
                    ).scalar_one()
                    == 42
                )
                connection.exec_driver_sql("DROP TABLE synthetic_preserved")
                command.upgrade(config, "head")
                command.check(config)
                assert set(inspect(connection).get_table_names()) >= {
                    "users",
                    "projects",
                    "markets",
                }

            def connect() -> psycopg.Connection[tuple[object, ...]]:
                return psycopg.connect(
                    host="127.0.0.1",
                    port=settings.config.postgres_port,
                    dbname=database,
                    user=APP_ROLE,
                    password=settings.app_password(),
                    connect_timeout=2,
                )

            engine = create_engine(
                "postgresql+psycopg://",
                creator=connect,
                pool_size=1,
                max_overflow=0,
                hide_parameters=True,
            )
            yield engine
        finally:
            if engine:
                engine.dispose()
            admin.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                    sql.Identifier(database)
                )
            )


def client_for(engine: Engine) -> TestClient:
    verifier = DevVerifier("synthetic-only-key-" + "x" * 64)
    app = create_app(
        identity_engine=engine, token_verifier=verifier, dev_auth_enabled=True
    )
    app.state.txt_resolver = lambda hostname: []
    return TestClient(app)


def auth(account: str) -> dict[str, str]:
    return {
        "Authorization": "Bearer "
        + DevVerifier("synthetic-only-key-" + "x" * 64).issue(account)
    }


def test_api_tenant_membership_revocation_roles_and_worker(
    identity_engine: Engine,
) -> None:
    with client_for(identity_engine) as client:
        owner, other = auth("owner"), auth("colleague")
        me = client.get("/api/v1/me", headers=owner).json()["id"]
        colleague = client.get("/api/v1/me", headers=other).json()["id"]
        w = client.post("/api/v1/workspaces", headers=owner, json=WORKSPACE)
        assert w.status_code == 201, w.text
        wid = w.json()["id"]
        p = client.post(
            f"/api/v1/workspaces/{wid}/projects", headers=owner, json=PROJECT
        )
        assert p.status_code == 201, p.text
        pid = p.json()["id"]
        foreign = client.post(
            "/api/v1/workspaces", headers=other, json=WORKSPACE
        ).json()["id"]
        assert {
            row["id"]
            for row in client.get("/api/v1/workspaces", headers=other).json()["items"]
        } == {foreign}
        assert client.get(f"/api/v1/projects/{pid}", headers=other).status_code == 404
        assert (
            client.get(f"/api/v1/workspaces/{wid}/projects", headers=other).status_code
            == 404
        )
        member_path = f"/api/v1/workspaces/{wid}/members"
        assert (
            client.put(
                member_path,
                headers=owner,
                json={"user_id": colleague, "role": "viewer"},
            ).status_code
            == 200
        )
        assert client.get(f"/api/v1/projects/{pid}", headers=other).status_code == 404
        assert (
            client.put(
                f"/api/v1/projects/{pid}/members",
                headers=owner,
                json={"user_id": colleague},
            ).status_code
            == 204
        )
        assert client.get(f"/api/v1/projects/{pid}", headers=other).status_code == 200
        assert (
            client.delete(
                f"/api/v1/projects/{pid}/members/{colleague}", headers=owner
            ).status_code
            == 204
        )
        assert client.get(f"/api/v1/projects/{pid}", headers=other).status_code == 404
        assert (
            client.put(
                f"/api/v1/projects/{pid}/members",
                headers=owner,
                json={"user_id": colleague},
            ).status_code
            == 204
        )
        assert (
            client.patch(
                f"/api/v1/projects/{pid}",
                headers={**other, "If-Match": '"1"'},
                json=PROJECT,
            ).status_code
            == 403
        )
        for role, permission in (
            ("viewer", Permission.EDIT),
            ("approver", Permission.EDIT),
            ("editor", Permission.APPROVE),
        ):
            assert (
                client.put(
                    member_path,
                    headers=owner,
                    json={"user_id": colleague, "role": role},
                ).status_code
                == 200
            )
            with pytest.raises(AccessError) as error:
                with worker_repository(
                    identity_engine,
                    actor_id=UUID(colleague),
                    project_id=UUID(pid),
                    permission=permission,
                    request_id=uuid4(),
                ):
                    pytest.fail("Role must not gain extra permission")
            assert error.value.status == 403
        with worker_repository(
            identity_engine,
            actor_id=UUID(me),
            project_id=UUID(pid),
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            assert repo.project_id == UUID(pid)
        assert (
            client.put(
                member_path,
                headers=owner,
                json={"user_id": colleague, "role": "editor", "status": "disabled"},
            ).status_code
            == 200
        )
        assert client.get(f"/api/v1/projects/{pid}", headers=other).status_code == 404
        with pytest.raises(AccessError):
            with worker_repository(
                identity_engine,
                actor_id=UUID(colleague),
                project_id=UUID(pid),
                permission=Permission.READ,
                request_id=uuid4(),
            ):
                pytest.fail("Revoked worker must fail")
        assert (
            client.put(
                member_path, headers=owner, json={"user_id": me, "role": "viewer"}
            ).status_code
            == 409
        )


def test_settings_proof_conflicts_pagination_and_soft_delete(
    identity_engine: Engine,
) -> None:
    with client_for(identity_engine) as client:
        headers = auth("owner")
        wid = client.post("/api/v1/workspaces", headers=headers, json=WORKSPACE).json()[
            "id"
        ]
        path = f"/api/v1/workspaces/{wid}/projects"
        ids = [
            client.post(
                path, headers=headers, json={**PROJECT, "name": f"Synthetic {i}"}
            ).json()["id"]
            for i in range(3)
        ]
        first = client.get(path, headers=headers, params={"limit": 2}).json()
        last = client.get(
            path, headers=headers, params={"limit": 2, "cursor": first["next_cursor"]}
        ).json()
        assert {p["id"] for p in first["items"] + last["items"]} == set(ids)
        assert last["next_cursor"] is None
        assert (
            client.get(path, headers=headers, params={"limit": 201}).status_code == 422
        )
        pid = ids[0]
        resource = f"/api/v1/projects/{pid}"
        assert client.patch(resource, headers=headers, json=PROJECT).status_code == 428
        changed = client.patch(
            resource,
            headers={**headers, "If-Match": '"1"'},
            json={**PROJECT, "name": "Updated"},
        )
        assert changed.status_code == 200, changed.text
        assert changed.headers["etag"] == '"2"'
        assert (
            client.patch(
                resource, headers={**headers, "If-Match": '"1"'}, json=PROJECT
            ).status_code
            == 409
        )
        assert (
            client.post(
                path, headers=headers, json={**PROJECT, "workspace_id": str(uuid4())}
            ).status_code
            == 422
        )
        domain = client.post(
            resource + "/domains",
            headers=headers,
            json={"hostname": "EXAMPLE.COM", "scope": "owned"},
        )
        assert domain.status_code == 201, domain.text
        assert domain.json()["verified_at"] is None
        domain_id = domain.json()["id"]
        assert (
            client.post(
                resource + "/domains",
                headers=headers,
                json={"hostname": "example.com", "scope": "owned"},
            ).status_code
            == 409
        )
        proof = "seo-optimus-verification=" + domain.json()["verification_token"]
        assert isinstance(client.app, FastAPI)
        client.app.state.txt_resolver = lambda host: [proof]
        verified = client.post(
            resource + f"/domains/{domain_id}/verify", headers=headers
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["verified_at"] is not None
        assert (
            client.post(
                resource + f"/domains/{domain_id}/verify", headers=headers
            ).status_code
            == 429
        )
        market = {
            "engine": "google",
            "country": "KZ",
            "location_code": "Almaty",
            "language": "ru",
            "device": "mobile",
        }
        assert (
            client.post(resource + "/markets", headers=headers, json=market).status_code
            == 201
        )
        assert (
            len(client.get(resource + "/markets", headers=headers).json()["items"]) == 1
        )
        market_id = client.get(resource + "/markets", headers=headers).json()["items"][
            0
        ]["id"]
        assert (
            client.patch(
                resource + f"/markets/{market_id}",
                headers=headers,
                json={**market, "enabled": False},
            ).json()["enabled"]
            is False
        )
        assert (
            client.delete(
                f"/api/v1/projects/{ids[1]}/markets/{market_id}", headers=headers
            ).status_code
            == 404
        )
        assert (
            client.delete(
                resource + f"/markets/{market_id}", headers=headers
            ).status_code
            == 204
        )
        assert client.get(resource + "/markets", headers=headers).json()["items"] == []
        updated_domain = client.patch(
            resource + f"/domains/{domain_id}",
            headers=headers,
            json={"hostname": "new.example.com", "scope": "owned"},
        )
        assert updated_domain.status_code == 200, updated_domain.text
        assert updated_domain.json()["verified_at"] is None
        assert (
            updated_domain.json()["verification_token"]
            != domain.json()["verification_token"]
        )
        wrong_proof = client.post(
            resource + f"/domains/{domain_id}/verify", headers=headers
        )
        assert (
            wrong_proof.status_code == 200 and wrong_proof.json()["verified_at"] is None
        )
        assert (
            client.post(
                f"/api/v1/projects/{ids[1]}/domains/{domain_id}/verify", headers=headers
            ).status_code
            == 404
        )
        assert (
            client.delete(
                resource + f"/domains/{domain_id}", headers=headers
            ).status_code
            == 204
        )
        assert (
            client.delete(resource, headers={**headers, "If-Match": '"2"'}).status_code
            == 204
        )
        assert client.get(resource, headers=headers).status_code == 404
        assert len(client.get(path, headers=headers).json()["items"]) == 2
        assert (
            client.delete(
                f"/api/v1/workspaces/{wid}", headers={**headers, "If-Match": '"1"'}
            ).status_code
            == 204
        )
        assert (
            client.get(f"/api/v1/workspaces/{wid}", headers=headers).status_code == 404
        )


def test_missing_scope_pool_reuse_fk_and_least_privilege(
    identity_engine: Engine,
) -> None:
    with client_for(identity_engine) as client:
        owner, other = auth("owner"), auth("colleague")
        actor = UUID(client.get("/api/v1/me", headers=owner).json()["id"])
        wid = UUID(
            client.post("/api/v1/workspaces", headers=owner, json=WORKSPACE).json()[
                "id"
            ]
        )
        foreign_wid = UUID(
            client.post("/api/v1/workspaces", headers=other, json=WORKSPACE).json()[
                "id"
            ]
        )
        pid = UUID(
            client.post(
                f"/api/v1/workspaces/{wid}/projects", headers=owner, json=PROJECT
            ).json()["id"]
        )
    for _ in range(2):
        with Session(identity_engine) as session, session.begin():
            assert session.scalars(select(Project)).all() == []
            assert session.scalars(select(Domain)).all() == []
            set_scope(session, actor=actor, workspace=wid, project=pid)
            assert len(session.scalars(select(Project)).all()) == 1
            assert session.scalar(text("SELECT current_user")) == APP_ROLE
            assert (
                session.scalar(
                    text(
                        "SELECT rolsuper OR rolbypassrls FROM pg_roles "
                        "WHERE rolname=current_user"
                    )
                )
                is False
            )
    with pytest.raises(DBAPIError):
        with Session(identity_engine) as session, session.begin():
            set_scope(session, actor=actor, workspace=wid, project=pid)
            session.add(
                Market(
                    id=uuid4(),
                    workspace_id=foreign_wid,
                    project_id=pid,
                    engine="google",
                    country="KZ",
                    location_code="Almaty",
                    language="ru",
                    device="desktop",
                )
            )
            session.flush()
    for statement in (
        "CREATE TABLE public.synthetic_forbidden (id integer)",
        "SET ROLE seo_optimus_migrate",
        "UPDATE audit_events SET action='tampered'",
        "DELETE FROM audit_events",
    ):
        with pytest.raises(DBAPIError):
            with identity_engine.begin() as connection:
                connection.exec_driver_sql(statement)
    with identity_engine.begin() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM projects")).scalar_one() == 0
        )
        database = connection.exec_driver_sql("SELECT current_database()").scalar_one()
    with pytest.raises(DBAPIError) as failure:
        with migration_connection(LocalServices(ROOT), database) as connection:
            connection.execute(
                insert(Market).values(
                    id=uuid4(),
                    workspace_id=foreign_wid,
                    project_id=pid,
                    engine="google",
                    country="KZ",
                    location_code="Almaty",
                    language="ru",
                    device="desktop",
                )
            )
    assert isinstance(failure.value.orig, psycopg.Error)
    assert failure.value.orig.sqlstate == "23503"


def test_fresh_identity_install_and_rls_flags(identity_engine: Engine) -> None:
    with identity_engine.begin() as connection:
        rows = connection.exec_driver_sql(
            "SELECT relname, relrowsecurity, relforcerowsecurity, "
            "pg_get_userbyid(relowner) FROM pg_class WHERE relname IN "
            "('users','workspaces','memberships','projects','project_members',"
            "'markets','project_domains','audit_events')"
        ).all()
        assert len(rows) == 8
        assert all(
            row[1] and row[2] and row[3] == "seo_optimus_migrate" for row in rows
        )
