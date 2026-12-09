"""Real app login + forced RLS in disposable synthetic databases only."""

import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from scripts.backup_drill import dump, restore, seal, unseal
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
from seo_optimus_backend.jobs.models import Job, JobEvent, JobStep, Outbox, Schedule
from seo_optimus_backend.jobs.runtime import dispatch, execute, tick
from seo_optimus_backend.jobs.schemas import JobStatus
from seo_optimus_backend.jobs.service import (
    checkpoint,
    claim,
    get_job,
    recover,
)
from seo_optimus_backend.local import APP_ROLE, CONTROL_ROLE, LocalServices
from seo_optimus_backend.storage import (
    BUCKET,
    Kind,
    ScopedStorage,
    StorageError,
    local_s3,
)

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
                command.upgrade(config, "0002_identity")
                preserved_user = uuid4()
                connection.execute(
                    text(
                        "INSERT INTO users(id,issuer,oidc_sub) "
                        "VALUES(:id,'synthetic-previous-revision','preserved')"
                    ),
                    {"id": preserved_user},
                )
                command.upgrade(config, "head")
                assert (
                    connection.execute(
                        text("SELECT count(*) FROM users WHERE id=:id"),
                        {"id": preserved_user},
                    ).scalar_one()
                    == 1
                )
                connection.execute(
                    text("DELETE FROM users WHERE id=:id"), {"id": preserved_user}
                )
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
                pool_size=4,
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
        access_path = f"/api/v1/projects/{pid}/access"
        assert client.get(access_path).status_code == 401
        assert client.get(access_path, headers=owner).json() == {
            "role": "owner",
            "permissions": ["admin", "approve", "edit", "read"],
        }
        assert client.get(access_path, headers=other).status_code == 404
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
        assert client.get(access_path, headers=other).json() == {
            "role": "viewer",
            "permissions": ["read"],
        }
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
            access = client.get(access_path, headers=other).json()
            assert access["role"] == role
            assert str(permission) not in access["permissions"]
            assert "read" in access["permissions"]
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
        assert client.get(access_path, headers=other).status_code == 404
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


@pytest.fixture
def jobs_control(identity_engine: Engine) -> Iterator[Engine]:
    with identity_engine.connect() as connection:
        database = connection.exec_driver_sql("SELECT current_database()").scalar_one()
    settings = LocalServices(ROOT)

    def connect() -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(
            host="127.0.0.1",
            port=settings.config.postgres_port,
            dbname=database,
            user=CONTROL_ROLE,
            password=settings.control_password(),
            connect_timeout=2,
        )

    engine = create_engine(
        "postgresql+psycopg://", creator=connect, hide_parameters=True
    )
    try:
        yield engine
    finally:
        engine.dispose()


def job_project(client: TestClient) -> tuple[str, str, UUID]:
    headers = auth("owner")
    actor = UUID(client.get("/api/v1/me", headers=headers).json()["id"])
    wid = client.post("/api/v1/workspaces", headers=headers, json=WORKSPACE).json()[
        "id"
    ]
    pid = client.post(
        f"/api/v1/workspaces/{wid}/projects", headers=headers, json=PROJECT
    ).json()["id"]
    return wid, pid, actor


def test_jobs_idempotency_events_cancel_retry_and_scope(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        path, headers = (
            f"/api/v1/projects/{pid}/jobs",
            {**auth("owner"), "Idempotency-Key": str(uuid4())},
        )
        payload = {"units": 5, "batch_size": 2}
        first = client.post(path, headers=headers, json=payload)
        assert first.status_code == 202, first.text
        jid = first.json()["id"]
        assert first.headers["location"] == path + "/" + jid
        assert first.json()["deadline_at"] is None and first.json()["synthetic"]
        assert client.post(path, headers=headers, json=payload).json()["id"] == jid
        assert (
            client.post(path, headers=headers, json={"units": 6}).json()["code"]
            == "IDEMPOTENCY_CONFLICT"
        )
        assert client.post(path, headers=auth("owner"), json=payload).status_code == 422
        assert client.get(path, headers=auth("colleague")).status_code == 404
        assert (
            client.get(
                path + "/" + jid + "/events", headers=auth("colleague")
            ).status_code
            == 404
        )
        assert (
            client.get(
                path, headers=auth("owner"), params={"status": "unknown"}
            ).status_code
            == 422
        )
        for _ in range(3):
            execute(UUID(jid), identity_engine, jobs_control)
        # Duplicate delivery must not duplicate result/progress.
        execute(UUID(jid), identity_engine, jobs_control)
        result = client.get(path + "/" + jid, headers=auth("owner")).json()
        assert result["status"] == "succeeded" and result["progress"]["processed"] == 5
        page = client.get(
            path + "/" + jid + "/events/poll",
            headers=auth("owner"),
            params={"limit": 2},
        ).json()
        assert page["next_cursor"] == 2
        reconnect = client.get(
            path + "/" + jid + "/events",
            headers={**auth("owner"), "Last-Event-ID": "2"},
        )
        assert "text/event-stream" in reconnect.headers["content-type"]
        assert "id: 1\n" not in reconnect.text and "id: 3\n" in reconnect.text
        assert (
            client.get(
                path + "/" + jid + "/events",
                headers={**auth("owner"), "Last-Event-ID": "-1"},
            ).status_code
            == 422
        )
        canceled = client.post(
            path, headers={**headers, "Idempotency-Key": str(uuid4())}, json={}
        ).json()["id"]
        assert (
            client.post(
                path + "/" + canceled + "/cancel", headers=auth("owner")
            ).json()["status"]
            == "canceled"
        )
        execute(UUID(canceled), identity_engine, jobs_control)
        assert (
            client.post(path + "/" + canceled + "/retry", headers=headers).status_code
            == 409
        )
        expired = client.post(
            path,
            headers={**headers, "Idempotency-Key": str(uuid4())},
            json={
                "deadline_at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
            },
        ).json()["id"]
        execute(UUID(expired), identity_engine, jobs_control)
        assert (
            client.get(path + "/" + expired, headers=auth("owner")).json()["status"]
            == "partial"
        )
        retryheaders = {**headers, "Idempotency-Key": str(uuid4())}
        retried = client.post(path + "/" + expired + "/retry", headers=retryheaders)
        assert retried.status_code == 202 and retried.json()["retry_of"] == expired
        assert (
            client.post(path + "/" + expired + "/retry", headers=retryheaders).json()[
                "id"
            ]
            == retried.json()["id"]
        )
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            original = get_job(repo, UUID(pid), UUID(expired), edit=True)
            original.provider_outcome_unknown = True
        assert (
            client.post(
                path + "/" + expired + "/retry",
                headers={**headers, "Idempotency-Key": str(uuid4())},
            ).json()["code"]
            == "PROVIDER_OUTCOME_UNKNOWN"
        )
        # Viewer and approver can read, cannot enqueue/cancel/schedule.
        colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
        client.put(
            f"/api/v1/projects/{pid}/members",
            headers=auth("owner"),
            json={"user_id": colleague},
        )  # no membership yet
        for role in ("viewer", "approver"):
            assert (
                client.put(
                    f"/api/v1/workspaces/{wid}/members",
                    headers=auth("owner"),
                    json={"user_id": colleague, "role": role},
                ).status_code
                == 200
            )
            assert (
                client.put(
                    f"/api/v1/projects/{pid}/members",
                    headers=auth("owner"),
                    json={"user_id": colleague},
                ).status_code
                == 204
            )
            assert client.get(path, headers=auth("colleague")).status_code == 200
            assert (
                client.post(
                    path,
                    headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                    json={},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    path + "/" + jid + "/cancel", headers=auth("colleague")
                ).status_code
                == 403
            )


def test_jobs_crash_recovery_fencing_and_outbox_gap(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        path = f"/api/v1/projects/{pid}/jobs"
        jid = UUID(
            client.post(
                path,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={"units": 5, "batch_size": 2},
            ).json()["id"]
        )
        execute(jid, identity_engine, jobs_control)  # durable first checkpoint
        with identity_engine.connect() as connection:
            database = connection.exec_driver_sql(
                "SELECT current_database()"
            ).scalar_one()
        # A real short-lived worker claims/commits then dies abruptly, outside
        # the API process. No finally/rollback can disguise lease recovery.
        code = """
import os, psycopg
from uuid import UUID, uuid4
from sqlalchemy import create_engine
from seo_optimus_backend.local import LocalServices, APP_ROLE
from seo_optimus_backend.identity.repository import worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.service import get_job, claim
s=LocalServices()
e=create_engine("postgresql+psycopg://",creator=lambda:psycopg.connect(host="127.0.0.1",port=s.config.postgres_port,dbname=os.environ["SYNTHETIC_DATABASE"],user=APP_ROLE,password=s.app_password()))
project=UUID(os.environ["SYNTHETIC_PROJECT"])
with worker_repository(e,actor_id=UUID(os.environ["SYNTHETIC_ACTOR"]),
    project_id=project,permission=Permission.EDIT,request_id=uuid4()) as r:
    assert claim(r,get_job(r,project,UUID(os.environ["SYNTHETIC_JOB"]),edit=True))
os._exit(23)
"""
        crashed = subprocess.run(
            [sys.executable, "-c", code],
            env={
                **os.environ,
                "SYNTHETIC_DATABASE": database,
                "SYNTHETIC_ACTOR": str(actor),
                "SYNTHETIC_PROJECT": pid,
                "SYNTHETIC_JOB": str(jid),
            },
            capture_output=True,
            timeout=10,
        )
        assert crashed.returncode == 23, (
            "Synthetic worker did not reach committed claim"
        )
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            row = get_job(repo, UUID(pid), jid, edit=True)
            assert row.processed == 2
            current = repo.session.scalars(
                select(JobStep).where(JobStep.job_id == jid)
            ).one()
            stale = current.lease_token
            current.lease_until = datetime.now(UTC) - timedelta(seconds=1)
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            row = get_job(repo, UUID(pid), jid, edit=True)
            recover(repo, row)
            assert row.status == JobStatus.RETRY_WAIT
            row.available_at = datetime.now(UTC) - timedelta(seconds=1)
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            row = get_job(repo, UUID(pid), jid, edit=True)
            recover(repo, row)
            fresh = claim(repo, row)
            assert fresh and stale and fresh != stale
            assert not checkpoint(repo, row, stale, 4)
            assert checkpoint(repo, row, fresh, 4)
        delivered: list[UUID] = []

        def lost_ack(job_id: UUID) -> None:
            delivered.append(job_id)
            raise RuntimeError("synthetic publish/commit gap")

        with pytest.raises(RuntimeError):
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=uuid4(),
            ) as repo:
                out = repo.session.scalars(
                    select(Outbox).where(
                        Outbox.job_id == jid, Outbox.published_at.is_(None)
                    )
                ).first()
                assert out
                oid = out.id
                dispatch(repo, oid, lost_ack)
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            dispatch(repo, oid, delivered.append)
        assert delivered == [jid, jid]
        for delivery in delivered:
            execute(delivery, identity_engine, jobs_control)
        assert (
            client.get(path + "/" + str(jid), headers=auth("owner")).json()["progress"][
                "processed"
            ]
            == 5
        )


def test_jobs_scheduler_revocation_and_control_privileges(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, _ = job_project(client)
        path = f"/api/v1/projects/{pid}"
        spec = {
            "job": {"units": 2},
            "interval_seconds": 60,
            "next_run_at": (datetime.now(UTC) - timedelta(seconds=61)).isoformat(),
            "timezone": "Asia/Almaty",
            "enabled": True,
        }
        scheduled = client.post(path + "/schedules", headers=auth("owner"), json=spec)
        assert scheduled.status_code == 201, scheduled.text
        sid = scheduled.json()["id"]
        assert (
            client.patch(
                path + "/schedules/" + sid, headers=auth("owner"), json=spec
            ).status_code
            == 428
        )
        assert (
            client.patch(
                path + "/schedules/" + sid,
                headers={**auth("owner"), "If-Match": '"9"'},
                json=spec,
            ).status_code
            == 409
        )
        tick(identity_engine, jobs_control, lambda jid: None)
        tick(identity_engine, jobs_control, lambda jid: None)
        assert (
            len(client.get(path + "/jobs", headers=auth("owner")).json()["items"]) == 1
        )
        # An owner can revise the configuration and intentionally reuse a prior
        # window. That is a new versioned intent, not a conflicting old run key.
        revision = client.get(path + "/schedules", headers=auth("owner")).json()[
            "items"
        ][0]["version"]
        changed = client.patch(
            path + "/schedules/" + sid,
            headers={**auth("owner"), "If-Match": f'"{revision}"'},
            json={**spec, "job": {"units": 3}},
        )
        assert changed.status_code == 200, changed.text
        tick(identity_engine, jobs_control, lambda jid: None)
        tick(identity_engine, jobs_control, lambda jid: None)
        assert (
            len(client.get(path + "/jobs", headers=auth("owner")).json()["items"]) == 2
        )
        # Revoked original submitter must never execute, even when the queue
        # already contains their job. Control can fail only unauthorized work.
        other = auth("colleague")
        actor = client.get("/api/v1/me", headers=other).json()["id"]
        client.put(
            f"/api/v1/workspaces/{wid}/members",
            headers=auth("owner"),
            json={"user_id": actor, "role": "editor"},
        )
        client.put(path + "/members", headers=auth("owner"), json={"user_id": actor})
        job = client.post(
            path + "/jobs", headers={**other, "Idempotency-Key": str(uuid4())}, json={}
        ).json()["id"]
        client.put(
            f"/api/v1/workspaces/{wid}/members",
            headers=auth("owner"),
            json={"user_id": actor, "role": "viewer"},
        )
        execute(UUID(job), identity_engine, jobs_control)
        result = client.get(path + "/jobs/" + job, headers=auth("owner")).json()
        assert (
            result["status"] == "failed"
            and result["error_code"] == "JOB_PERMISSION_REVOKED"
        )
        with jobs_control.begin() as connection:
            # The control role cannot fail an authorized job.
            authorized = client.get(path + "/jobs", headers=auth("owner")).json()[
                "items"
            ]
            authorized_id = next(j["id"] for j in authorized if j["id"] != job)
            connection.execute(
                text("SELECT public.job_deny('job',:id)"), {"id": UUID(authorized_id)}
            )
        assert (
            client.get(path + "/jobs/" + authorized_id, headers=auth("owner")).json()[
                "status"
            ]
            == "queued"
        )
        client.delete(
            f"/api/v1/workspaces/{wid}", headers={**auth("owner"), "If-Match": '"1"'}
        )
        tick(
            identity_engine,
            jobs_control,
            lambda jid: pytest.fail("Revoked scope must not publish"),
        )
    for statement in (
        "SELECT * FROM jobs",
        "UPDATE jobs SET status='failed'",
        "SET ROLE seo_optimus_app",
    ):
        with pytest.raises(DBAPIError):
            with jobs_control.begin() as connection:
                connection.exec_driver_sql(statement)
    for statement in (
        "SELECT * FROM public.job_pointers()",
        "SELECT public.job_deny('job',gen_random_uuid())",
        "DELETE FROM job_events",
        "UPDATE job_events SET seq=0",
    ):
        with pytest.raises(DBAPIError):
            with identity_engine.begin() as connection:
                connection.exec_driver_sql(statement)
    with identity_engine.connect() as connection:
        for table in (Job, JobStep, JobEvent, Outbox, Schedule):
            assert connection.execute(select(table)).all() == []


def test_jobs_concurrent_submission_cancel_checkpoint_and_recovery_limit(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    from seo_optimus_backend.jobs.schemas import CheckpointInput
    from seo_optimus_backend.jobs.service import cancel, submit

    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        project, key = UUID(pid), uuid4()

        def enqueue(_: int) -> UUID:
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=project,
                permission=Permission.EDIT,
                request_id=uuid4(),
            ) as repo:
                return submit(
                    repo, project, CheckpointInput(units=5, batch_size=2), key
                ).id

        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(enqueue, range(8)))
        assert len(set(ids)) == 1
        jid = ids[0]
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=project,
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            job = get_job(repo, project, jid, edit=True)
            token = claim(repo, job)
            assert token
            cancel(repo, job)
            assert job.status == JobStatus.RUNNING and job.cancel_requested
            assert checkpoint(repo, job, token, 2)
            assert job.status == JobStatus.CANCELED and job.processed == 2
        execute(jid, identity_engine, jobs_control)
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=project,
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            job = submit(repo, project, CheckpointInput(), uuid4())
            for _ in range(4):
                token = claim(repo, job)
                assert token
                current = repo.session.scalars(
                    select(JobStep).where(JobStep.job_id == job.id)
                ).one()
                current.lease_until = datetime.now(UTC) - timedelta(seconds=1)
                recover(repo, job)
                if job.status == JobStatus.FAILED:
                    break
                job.available_at = datetime.now(UTC) - timedelta(seconds=1)
                recover(repo, job)
            assert (
                job.status == JobStatus.FAILED
                and job.error_code == "JOB_RECOVERY_EXHAUSTED"
            )
            unknown = submit(repo, project, CheckpointInput(), uuid4())
            assert claim(repo, unknown)
            unknown.provider_outcome_unknown = True
            current = repo.session.scalars(
                select(JobStep).where(JobStep.job_id == unknown.id)
            ).one()
            current.lease_until = datetime.now(UTC) - timedelta(seconds=1)
            recover(repo, unknown)
            assert (
                unknown.status == JobStatus.FAILED
                and unknown.error_code == "PROVIDER_OUTCOME_UNKNOWN"
            )
        path = f"/api/v1/projects/{project}/jobs"
        for _ in range(20):
            response = client.post(
                path,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={},
            )
            assert response.status_code == 202, response.text
        assert (
            client.post(
                path,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={},
            ).json()["code"]
            == "JOB_QUOTA_EXCEEDED"
        )


def test_private_objects_and_encrypted_disposable_restore(
    identity_engine: Engine,
) -> None:
    """Real S3 + dump/restore, with no application DB or foreign object deletion."""
    from cryptography.exceptions import InvalidTag

    from seo_optimus_backend.identity.auth import DevVerifier
    from seo_optimus_backend.identity.repository import authorized_repository

    started = monotonic()
    settings = LocalServices(ROOT)
    headers = auth("owner")
    with client_for(identity_engine) as client:
        created_workspace = client.post(
            "/api/v1/workspaces", headers=headers, json=WORKSPACE
        )
        assert created_workspace.status_code == 201, created_workspace.text
        workspace = created_workspace.json()["id"]
        project = client.post(
            f"/api/v1/workspaces/{workspace}/projects", headers=headers, json=PROJECT
        ).json()["id"]
        foreign = client.post(
            f"/api/v1/workspaces/{workspace}/projects", headers=headers, json=PROJECT
        ).json()["id"]
        key = str(uuid4())
        job = client.post(
            f"/api/v1/projects/{project}/jobs",
            headers={**headers, "Idempotency-Key": key},
            json={"units": 5},
        ).json()
    principal = DevVerifier("synthetic-only-key-" + "x" * 64).verify(
        headers["Authorization"].split(" ")[1]
    )
    s3 = local_s3(settings)
    ref = None
    object_key = ""
    destination = "seo_optimus_restore_test_" + uuid4().hex
    restored_engine: Engine | None = None
    with psycopg.connect(
        host="127.0.0.1",
        port=settings.config.postgres_port,
        dbname="postgres",
        user="postgres",
        password=settings.operator_password_for_setup(),
        autocommit=True,
    ) as admin:
        try:
            with authorized_repository(identity_engine, principal, uuid4()) as repo:
                storage = ScopedStorage(repo, UUID(project), s3)
                ref = storage.prepare(
                    uuid4(), Kind.BACKUP, b"synthetic object backup content"
                )
                storage.put(ref, b"synthetic object backup content")
                object_key = storage.key(ref)
                storage.put(
                    ref, b"synthetic object backup content"
                )  # Conditional replay; no overwrite.
                with pytest.raises(AccessError):
                    ScopedStorage(repo, UUID(foreign), s3).readback(ref)
                forged = ref.model_copy(
                    update={"expires_at": ref.expires_at + timedelta(days=1)}
                )
                with pytest.raises(StorageError, match="STORAGE_CHECKSUM_MISMATCH"):
                    storage.signed_read(forged)
                with pytest.raises(StorageError, match="STORAGE_LINK_INVALID"):
                    storage.signed_read(ref, ttl=301)
                url = storage.signed_read(ref, ttl=10)
                from urllib.request import urlopen

                with urlopen(url, timeout=3) as response:
                    assert response.read() == b"synthetic object backup content"
                    assert (
                        response.headers["Content-Type"] == "application/octet-stream"
                    )
                    assert response.headers["Content-Disposition"] == "attachment"
                # Anonymous exact object URL cannot read the private object.
                from urllib.error import HTTPError

                with pytest.raises(HTTPError) as error:
                    urlopen(url.split("?")[0], timeout=3)
                assert error.value.code == 403
                error.value.close()
                original_object = storage.readback(ref)
                expired = ref.model_copy(
                    update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)}
                )
                with pytest.raises(StorageError, match="STORAGE_EXPIRED"):
                    storage.readback(expired)
            with client_for(identity_engine) as client:
                viewer = client.get("/api/v1/me", headers=auth("colleague")).json()[
                    "id"
                ]
                assert (
                    client.put(
                        f"/api/v1/workspaces/{workspace}/members",
                        headers=headers,
                        json={"user_id": viewer, "role": "viewer"},
                    ).status_code
                    == 200
                )
                assert (
                    client.put(
                        f"/api/v1/projects/{project}/members",
                        headers=headers,
                        json={"user_id": viewer},
                    ).status_code
                    == 204
                )
                viewer_principal = DevVerifier("synthetic-only-key-" + "x" * 64).verify(
                    auth("colleague")["Authorization"].split(" ")[1]
                )
                with authorized_repository(
                    identity_engine, viewer_principal, uuid4()
                ) as repo:
                    viewer_storage = ScopedStorage(repo, UUID(project), s3)
                    assert viewer_storage.readback(ref) == original_object
                    with pytest.raises(AccessError) as denied:
                        viewer_storage.prepare(uuid4(), Kind.RAW, b"synthetic")
                    assert denied.value.status == 403
                client.put(
                    f"/api/v1/workspaces/{workspace}/members",
                    headers=headers,
                    json={"user_id": viewer, "role": "viewer", "status": "disabled"},
                )
                with authorized_repository(
                    identity_engine, viewer_principal, uuid4()
                ) as repo:
                    with pytest.raises(AccessError):
                        ScopedStorage(repo, UUID(project), s3).signed_read(ref)
            with identity_engine.connect() as connection:
                source = str(
                    connection.execute(text("SELECT current_database()")).scalar_one()
                )
            original_dump = dump(source)
            with TemporaryDirectory(prefix="seo-encrypted-drill-") as temporary:
                archive = Path(temporary) / "backup.aesgcm"
                encryption_key = seal(archive, original_dump, original_object)
                assert archive.stat().st_mode & 0o777 == 0o600
                assert original_object not in archive.read_bytes()
                restored_dump, restored_object = unseal(archive, encryption_key)
                assert (
                    restored_dump == original_dump
                    and restored_object == original_object
                )
                altered = bytearray(archive.read_bytes())
                altered[-1] ^= 1
                archive.write_bytes(altered)
                with pytest.raises(InvalidTag):
                    unseal(archive, encryption_key)
            admin.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(
                    sql.Identifier(destination)
                )
            )
            restore(destination, restored_dump)

            def connect_restored() -> psycopg.Connection[tuple[object, ...]]:
                return psycopg.connect(
                    host="127.0.0.1",
                    port=settings.config.postgres_port,
                    dbname=destination,
                    user=APP_ROLE,
                    password=settings.app_password(),
                    connect_timeout=2,
                )

            restored_engine = create_engine(
                "postgresql+psycopg://", creator=connect_restored, hide_parameters=True
            )
            with client_for(restored_engine) as client:
                assert (
                    client.get(f"/api/v1/projects/{project}", headers=headers).json()[
                        "primary_url"
                    ]
                    == PROJECT["primary_url"]
                )
                assert (
                    client.get(
                        f"/api/v1/projects/{project}/jobs/{job['id']}", headers=headers
                    ).json()["status"]
                    == "queued"
                )
                assert (
                    client.post(
                        f"/api/v1/projects/{project}/jobs",
                        headers={**headers, "Idempotency-Key": key},
                        json={"units": 5},
                    ).json()["id"]
                    == job["id"]
                )
                assert (
                    client.get(
                        f"/api/v1/projects/{project}", headers=auth("colleague")
                    ).status_code
                    == 404
                )
            # Lose only this fixture's object, then recover the encrypted backup.
            s3.delete_object(Bucket=BUCKET, Key=object_key)
            with authorized_repository(restored_engine, principal, uuid4()) as repo:
                storage = ScopedStorage(repo, UUID(project), s3)
                with pytest.raises(StorageError):
                    storage.readback(ref)
                storage.put(ref, restored_object)
                assert storage.readback(ref) == original_object
            assert (
                monotonic() - started < 240
            )  # Synthetic drill guard, not production RTO proof.
        finally:
            if object_key:
                s3.delete_object(Bucket=BUCKET, Key=object_key)
            s3.close()
            if restored_engine:
                restored_engine.dispose()
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(destination)
                )
            )
