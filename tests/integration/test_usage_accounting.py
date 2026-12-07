"""T03 PostgreSQL/RLS and provider crash fixtures. All money/data are synthetic."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session
from test_tenant_isolation import (
    PROJECT,
    WORKSPACE,
    auth,
    client_for,
)
from test_tenant_isolation import (
    identity_engine as identity_engine,
)
from test_tenant_isolation import (
    jobs_control as jobs_control,
)

from seo_optimus_backend.identity.repository import set_scope, worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job, JobStep
from seo_optimus_backend.jobs.runtime import execute, tick
from seo_optimus_backend.jobs.service import get_job
from seo_optimus_backend.usage.contracts import (
    ProviderRequest,
    RateCard,
    Receipt,
    ReceiptState,
)
from seo_optimus_backend.usage.gateway import CallContext, FixtureAdapter, Registry
from seo_optimus_backend.usage.models import (
    FixtureReceipt,
    ProviderCall,
    Quote,
    Reservation,
)
from seo_optimus_backend.usage.runtime import prepare, run

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Requires local disposable DB opt-in",
)


def setup(
    client: TestClient, *, cap: str = "1", workspace_cap: str = "2"
) -> tuple[str, str, UUID]:
    assert isinstance(client.app, FastAPI)
    client.app.state.provider_registry = Registry(enabled=True)
    actor = UUID(client.get("/api/v1/me", headers=auth("owner")).json()["id"])
    w = client.post(
        "/api/v1/workspaces",
        headers=auth("owner"),
        json={**WORKSPACE, "monthly_budget_usd": workspace_cap},
    )
    assert w.status_code == 201, w.text
    wid = w.json()["id"]
    p = client.post(
        f"/api/v1/workspaces/{wid}/projects",
        headers=auth("owner"),
        json={**PROJECT, "monthly_budget_usd": cap},
    )
    assert p.status_code == 201, p.text
    return wid, p.json()["id"], actor


def payload(
    client: TestClient,
    pid: str,
    *,
    units: int = 10,
    scenario: str = "success",
    account: str = "owner",
) -> dict[str, object]:
    request = {"model": "fixture-check-v1", "units": units, "scenario": scenario}
    q = client.post(
        f"/api/v1/projects/{pid}/jobs/quote", headers=auth(account), json=request
    )
    assert q.status_code == 201, q.text
    return {"type": "provider.fixture", "quote_id": q.json()["id"], "request": request}


def submit(
    client: TestClient,
    pid: str,
    data: dict[str, object],
    *,
    key: str | None = None,
    account: str = "owner",
) -> str:
    response = client.post(
        f"/api/v1/projects/{pid}/jobs",
        headers={**auth(account), "Idempotency-Key": key or str(uuid4())},
        json=data,
    )
    assert response.status_code == 202, response.text
    assert response.json()["cost"]["mode"] == "synthetic"
    assert response.json()["cost"]["actual_usd"] is None
    return response.json()["id"]  # type: ignore[no-any-return]


def job(client: TestClient, pid: str, jid: str) -> dict[str, object]:
    response = client.get(f"/api/v1/projects/{pid}/jobs/{jid}", headers=auth("owner"))
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def due(engine: Engine, actor: UUID, pid: str, jid: str) -> None:
    with worker_repository(
        engine,
        actor_id=actor,
        project_id=UUID(pid),
        permission=Permission.EDIT,
        request_id=uuid4(),
    ) as repo:
        row = get_job(repo, UUID(pid), UUID(jid), edit=True)
        row.available_at = datetime.now(UTC) - timedelta(seconds=1)


def test_cost_success_partial_idempotency_and_pagination(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = setup(client, cap="0.20", workspace_cap="0.20")
        data, key = payload(client, pid, units=10, scenario="partial"), str(uuid4())
        jid = submit(client, pid, data, key=key)
        path = f"/api/v1/projects/{pid}"
        usage = client.get(path + "/usage", headers=auth("owner")).json()
        assert (
            Decimal(usage["held_usd"]) == Decimal("0.1") and usage["actual_usd"] is None
        )
        assert submit(client, pid, data, key=key) == jid
        assert (
            client.post(
                path + "/jobs",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json=data,
            ).json()["code"]
            == "QUOTE_CONSUMED"
        )
        changed = {**data, "request": {"model": "fixture-check-v1", "units": 11}}
        assert (
            client.post(
                path + "/jobs",
                headers={**auth("owner"), "Idempotency-Key": key},
                json=changed,
            ).json()["code"]
            == "IDEMPOTENCY_CONFLICT"
        )
        execute(UUID(jid), identity_engine, jobs_control, Registry(enabled=True))
        execute(UUID(jid), identity_engine, jobs_control, Registry(enabled=True))
        out = job(client, pid, jid)
        assert out["status"] == "partial"
        assert out["cost"]["actual_usd"] == "0.090000"  # type: ignore[index]
        assert Decimal(out["cost"]["held_usd"]) == 0  # type: ignore[index]
        assert client.get(path + "/usage", headers=auth("owner")).json()["complete"]
        record = client.get(
            path + "/usage/ledger?limit=1", headers=auth("owner")
        ).json()
        assert len(record["items"]) == 1 and record["items"][0]["units"] == 9
        assert record["items"][0]["receipt_key"].startswith("fixture:")
        assert (
            client.get(
                path + "/usage/ledger?limit=201", headers=auth("owner")
            ).status_code
            == 422
        )
        # New retry requires its own quote. Settled history never gets overwritten.
        assert (
            client.post(
                path + f"/jobs/{jid}/retry",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
            ).json()["code"]
            == "NEW_QUOTE_REQUIRED"
        )
        fresh = payload(client, pid, units=10, scenario="partial")
        retried = client.post(
            path + f"/jobs/{jid}/retry",
            headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
            json=fresh,
        )
        assert retried.status_code == 202, retried.text
        assert retried.json()["retry_of"] == jid
        # 95% exposure emits the persistent 80% notice for both cap scopes.
        notices = client.get(path + "/usage/notices", headers=auth("owner")).json()[
            "items"
        ]
        assert {(n["scope_kind"], n["threshold"]) for n in notices} == {
            ("workspace", 80),
            ("project", 80),
        }
        workspace = client.get(
            f"/api/v1/workspaces/{wid}/usage", headers=auth("owner")
        ).json()
        assert Decimal(workspace["known_actual_usd"]) == Decimal("0.09")


def test_concurrent_project_and_shared_workspace_caps(identity_engine: Engine) -> None:
    with client_for(identity_engine) as client:
        wid, pid, _ = setup(client, cap="0.10", workspace_cap="0.15")
        one, two = payload(client, pid), payload(client, pid)

        def reserve(data: dict[str, object]) -> int:
            return client.post(
                f"/api/v1/projects/{pid}/jobs",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json=data,
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(reserve, [one, two])) == [202, 409]
        second = client.post(
            f"/api/v1/workspaces/{wid}/projects",
            headers=auth("owner"),
            json={**PROJECT, "monthly_budget_usd": "1"},
        ).json()["id"]
        q = payload(client, second, units=5)
        submit(client, second, q)
        # Reservations in another project cannot exceed the same workspace cap.
        assert (
            client.post(
                f"/api/v1/projects/{second}/jobs/quote",
                headers=auth("owner"),
                json={"model": "fixture-check-v1", "units": 1},
            ).json()["code"]
            == "WORKSPACE_BUDGET_EXCEEDED"
        )
        assert Decimal(
            client.get(f"/api/v1/workspaces/{wid}/usage", headers=auth("owner")).json()[
                "held_usd"
            ]
        ) == Decimal("0.15")
        # Both settings routes must reject cap decreases below unresolved exposure.
        p = client.get(f"/api/v1/projects/{pid}", headers=auth("owner"))
        assert (
            client.patch(
                f"/api/v1/projects/{pid}",
                headers={**auth("owner"), "If-Match": p.headers["etag"]},
                json={**PROJECT, "monthly_budget_usd": "0.09"},
            ).json()["code"]
            == "BUDGET_BELOW_EXPOSURE"
        )
        w = client.get(f"/api/v1/workspaces/{wid}", headers=auth("owner"))
        assert (
            client.put(
                f"/api/v1/workspaces/{wid}/budget",
                headers={**auth("owner"), "If-Match": w.headers["etag"]},
                json={"monthly_budget_usd": "0.14", "operations_stopped": False},
            ).json()["code"]
            == "BUDGET_BELOW_EXPOSURE"
        )


def test_lost_receipt_unknown_cancel_kill_and_owner_reconciliation(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = setup(client)
        path = f"/api/v1/projects/{pid}"
        lost = submit(
            client, pid, payload(client, pid, scenario="timeout_after_accept")
        )
        registry = Registry(enabled=True)
        execute(UUID(lost), identity_engine, jobs_control, registry)
        out = job(client, pid, lost)
        assert out["error_code"] == "PROVIDER_OUTCOME_UNKNOWN"
        assert out["cost"]["actual_usd"] is None  # type: ignore[index]
        # Cancel and kill cannot discard a receipt that may have been billed.
        client.post(path + f"/jobs/{lost}/cancel", headers=auth("owner"))
        p = client.get(path, headers=auth("owner"))
        stop = client.put(
            path + "/budget",
            headers={**auth("owner"), "If-Match": p.headers["etag"]},
            json={"monthly_budget_usd": "1", "operations_stopped": True},
        )
        assert stop.status_code == 200, stop.text
        assert (
            client.post(
                path + "/jobs/quote",
                headers=auth("owner"),
                json={"model": "fixture-check-v1", "units": 1},
            ).json()["code"]
            == "OPERATIONS_STOPPED"
        )
        reconciled = client.post(
            path + f"/jobs/{lost}/reconcile", headers=auth("owner")
        )
        assert reconciled.status_code == 200, reconciled.text
        assert reconciled.json()["status"] == "canceled"
        assert Decimal(reconciled.json()["cost"]["actual_usd"]) == Decimal("0.1")
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            receipt = repo.session.scalars(select(FixtureReceipt)).one()
            assert receipt.attempts == 1
        # Workspace stop is a separate owner switch and requires If-Match.
        assert (
            client.put(
                f"/api/v1/workspaces/{wid}/budget",
                headers=auth("owner"),
                json={"monthly_budget_usd": "2", "operations_stopped": True},
            ).status_code
            == 428
        )


def test_unknown_exhaustion_crash_before_submit_and_no_blind_retry(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = setup(client, cap="0.20")
        registry = Registry(enabled=True)
        unknown = submit(client, pid, payload(client, pid, scenario="unknown"))
        execute(UUID(unknown), identity_engine, jobs_control, registry)
        for _ in range(3):
            due(identity_engine, actor, pid, unknown)
            execute(UUID(unknown), identity_engine, jobs_control, registry)
        out = job(client, pid, unknown)
        assert (
            out["status"] == "failed"
            and out["error_code"] == "PROVIDER_OUTCOME_UNKNOWN"
        )
        assert Decimal(out["cost"]["held_usd"]) == Decimal("0.1")  # type: ignore[index]
        fresh = payload(client, pid, units=10, scenario="unknown")
        retry = client.post(
            f"/api/v1/projects/{pid}/jobs/{unknown}/retry",
            headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
            json=fresh,
        )
        assert retry.json()["code"] == "PROVIDER_OUTCOME_UNKNOWN"
        crashed = submit(client, pid, payload(client, pid))
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            row = get_job(repo, UUID(pid), UUID(crashed), edit=True)
            lease = prepare(repo, row, registry)
            assert lease and lease.submit
        # Crash after intent commit but before submit. Once fenced, recovery may
        # only query receipts, even when the provider has no record yet.
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            current = repo.session.scalars(
                select(JobStep).where(JobStep.job_id == UUID(crashed))
            ).one()
            current.lease_until = datetime.now(UTC) - timedelta(seconds=1)
        tick(identity_engine, jobs_control, lambda _: None)
        due(identity_engine, actor, pid, crashed)
        execute(UUID(crashed), identity_engine, jobs_control, registry)
        run(identity_engine, actor, UUID(pid), UUID(crashed), lease, registry)
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            receipts = list(repo.session.scalars(select(FixtureReceipt)))
            assert len(receipts) == 1 and receipts[0].attempts == 1
        assert job(client, pid, crashed)["error_code"] == "PROVIDER_OUTCOME_UNKNOWN"


@pytest.mark.parametrize(
    "scenario,expected,attempts",
    [
        ("rate_limit_once", "succeeded", 2),
        ("unauthorized_once", "succeeded", 2),
        ("forbidden", "failed", 1),
        ("malformed", "succeeded", 1),
    ],
)
def test_typed_retries_only_after_confirmed_rejection(
    identity_engine: Engine,
    jobs_control: Engine,
    scenario: str,
    expected: str,
    attempts: int,
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = setup(client)
        jid = submit(client, pid, payload(client, pid, scenario=scenario))
        registry = Registry(enabled=True)
        execute(UUID(jid), identity_engine, jobs_control, registry)
        due(identity_engine, actor, pid, jid)
        execute(UUID(jid), identity_engine, jobs_control, registry)
        out = job(client, pid, jid)
        assert out["status"] == expected, out
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            assert (
                repo.session.scalars(select(FixtureReceipt)).one().attempts == attempts
            )
        if scenario == "forbidden":
            assert out["error_code"] == "PROVIDER_FORBIDDEN"
            assert Decimal(out["cost"]["held_usd"]) == 0  # type: ignore[index]


def test_expired_quote_rate_change_period_and_unsent_cancel(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = setup(client)
        data = payload(client, pid)
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            q = repo.session.get(Quote, UUID(str(data["quote_id"])))
            assert q is not None
            q.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        response = client.post(
            f"/api/v1/projects/{pid}/jobs",
            headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
            json=data,
        )
        assert response.json()["code"] == "QUOTE_EXPIRED"
        # Cancel before intent proves zero charge and releases the hold.
        jid = submit(client, pid, payload(client, pid))
        out = client.post(
            f"/api/v1/projects/{pid}/jobs/{jid}/cancel", headers=auth("owner")
        ).json()
        assert out["status"] == "canceled" and Decimal(out["cost"]["actual_usd"]) == 0
        execute(UUID(jid), identity_engine, jobs_control, Registry(enabled=True))
        # A changed rate after reservation prevents even the first submission.
        changed = submit(client, pid, payload(client, pid))
        registry = Registry(enabled=True)
        registry.rate = registry.rate.model_copy(
            update={"version": "synthetic-changed"}
        )
        execute(UUID(changed), identity_engine, jobs_control, registry)
        assert job(client, pid, changed)["error_code"] == "QUOTE_MISMATCH"
        old = submit(client, pid, payload(client, pid))
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            row = repo.session.scalars(
                select(Reservation).where(Reservation.job_id == UUID(old))
            ).one()
            row.month_utc = datetime(2020, 1, 1).date()
        execute(UUID(old), identity_engine, jobs_control, Registry(enabled=True))
        assert job(client, pid, old)["error_code"] == "BUDGET_PERIOD_CHANGED"
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            assert list(repo.session.scalars(select(FixtureReceipt))) == []


def test_scope_roles_forced_rls_revocation_and_disabled_provider(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = setup(client)
        path = f"/api/v1/projects/{pid}"
        assert client.get(path + "/usage", headers=auth("colleague")).status_code == 404
        colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
        member = f"/api/v1/workspaces/{wid}/members"
        assert (
            client.put(
                member,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "viewer"},
            ).status_code
            == 200
        )
        assert (
            client.put(
                path + "/members", headers=auth("owner"), json={"user_id": colleague}
            ).status_code
            == 204
        )
        assert client.get(path + "/usage", headers=auth("colleague")).status_code == 200
        assert (
            client.get(
                f"/api/v1/workspaces/{wid}/usage", headers=auth("colleague")
            ).status_code
            == 403
        )
        assert (
            client.post(
                path + "/jobs/quote",
                headers=auth("colleague"),
                json={"model": "fixture-check-v1", "units": 1},
            ).status_code
            == 403
        )
        client.put(
            member, headers=auth("owner"), json={"user_id": colleague, "role": "editor"}
        )
        jid = submit(
            client, pid, payload(client, pid, account="colleague"), account="colleague"
        )
        client.put(
            member, headers=auth("owner"), json={"user_id": colleague, "role": "viewer"}
        )
        execute(UUID(jid), identity_engine, jobs_control, Registry(enabled=True))
        out = job(client, pid, jid)
        assert (
            out["error_code"] == "JOB_PERMISSION_REVOKED"
            and Decimal(out["cost"]["held_usd"]) == 0  # type: ignore[index]
        )
        with Session(identity_engine) as session, session.begin():
            tables = session.execute(
                text(
                    "SELECT relname,relrowsecurity,relforcerowsecurity,"
                    "pg_get_userbyid(relowner) FROM pg_class WHERE relname IN "
                    "('usage_quotes','usage_reservations','usage_ledger','provider_calls',"
                    "'provider_fixture_receipts','usage_notices')"
                )
            ).all()
            assert len(tables) == 6
            assert all(r[1] and r[2] and r[3] == "seo_optimus_migrate" for r in tables)
            assert list(session.scalars(select(Reservation))) == []
            assert list(session.scalars(select(Quote))) == []
            set_scope(session, actor=actor, workspace=UUID(wid), project=UUID(pid))
            assert len(list(session.scalars(select(Reservation)))) == 1
        assert isinstance(client.app, FastAPI)
        client.app.state.provider_registry = Registry()
        assert (
            client.post(
                path + "/jobs/quote",
                headers=auth("owner"),
                json={"model": "fixture-check-v1", "units": 1},
            ).json()["code"]
            == "PROVIDER_DISABLED"
        )


class SyntheticCrash(BaseException):
    pass


class CrashAfterReceipt(FixtureAdapter):
    async def submit(
        self, context: CallContext, request: ProviderRequest, rate: RateCard
    ) -> Receipt:
        await super().submit(context, request, rate)
        raise SyntheticCrash()


class AlwaysReject(FixtureAdapter):
    async def submit(
        self, context: CallContext, request: ProviderRequest, rate: RateCard
    ) -> Receipt:
        return Receipt(
            state=ReceiptState.REJECTED,
            actual_usd=Decimal(0),
            error_code="PROVIDER_RATE_LIMIT",
            retry_after_seconds=10,
        )


class SyntheticOvercharge(FixtureAdapter):
    async def submit(
        self, context: CallContext, request: ProviderRequest, rate: RateCard
    ) -> Receipt:
        observed = await super().submit(context, request, rate)
        return observed.model_copy(update={"actual_usd": Decimal("0.11")})


def test_observed_overcharge_is_recorded_and_rate_interval_prevents_submit(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = setup(client, cap="0.10")
        jid = submit(client, pid, payload(client, pid))
        execute(
            UUID(jid),
            identity_engine,
            jobs_control,
            Registry(enabled=True, adapter=SyntheticOvercharge()),
        )
        out = job(client, pid, jid)
        assert (
            out["status"] == "failed" and out["error_code"] == "PROVIDER_COST_EXCEEDED"
        )
        assert Decimal(out["cost"]["actual_usd"]) == Decimal("0.11")  # type: ignore[index]
        assert (
            client.post(
                f"/api/v1/projects/{pid}/jobs/quote",
                headers=auth("owner"),
                json={"model": "fixture-check-v1", "units": 1},
            ).json()["code"]
            == "PROJECT_BUDGET_EXCEEDED"
        )
        assert isinstance(client.app, FastAPI)
        registry = Registry(enabled=True)
        registry.rate = registry.rate.model_copy(update={"min_interval_seconds": 60})
        client.app.state.provider_registry = registry
        _, second, _ = setup(client)
        client.app.state.provider_registry = registry
        first = submit(client, second, payload(client, second, units=1))
        waiting = submit(client, second, payload(client, second, units=1))
        execute(UUID(first), identity_engine, jobs_control, registry)
        execute(UUID(waiting), identity_engine, jobs_control, registry)
        assert job(client, second, waiting)["status"] == "retry_wait"
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(second),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            assert (
                repo.session.scalar(
                    select(ProviderCall).where(ProviderCall.job_id == UUID(waiting))
                )
                is None
            )


def test_provider_receipt_commit_gap_fencing_and_unknown_month_carry(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = setup(client, cap="0.10")
        jid = submit(client, pid, payload(client, pid))
        with pytest.raises(SyntheticCrash):
            execute(
                UUID(jid),
                identity_engine,
                jobs_control,
                Registry(enabled=True, adapter=CrashAfterReceipt()),
            )
        # The outer transaction rolled back, but the external fixture accepted.
        # Expired lease recovery reconciles that receipt once; no duplicate submit.
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            intent = repo.session.scalars(select(ProviderCall)).one()
            assert intent.status == "prepared" and intent.attempts == 1
            lease = repo.session.scalars(select(JobStep)).one()
            lease.lease_until = datetime.now(UTC) - timedelta(seconds=1)
            reservation = repo.session.scalars(select(Reservation)).one()
            # An unresolved hold from a previous month continues to consume cap.
            reservation.month_utc = datetime(2020, 1, 1).date()
        denied = client.post(
            f"/api/v1/projects/{pid}/jobs/quote",
            headers=auth("owner"),
            json={"model": "fixture-check-v1", "units": 1},
        )
        assert denied.json()["code"] == "PROJECT_BUDGET_EXCEEDED"
        tick(identity_engine, jobs_control, lambda _: None)
        due(identity_engine, actor, pid, jid)
        execute(
            UUID(jid), identity_engine, jobs_control, Registry()
        )  # Switch disabled: receipt reads still permitted.
        assert job(client, pid, jid)["status"] == "succeeded"
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            assert repo.session.scalars(select(FixtureReceipt)).one().attempts == 1


def test_worker_kill_revocation_after_acceptance_and_owner_receipt(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = setup(client)
        path = f"/api/v1/projects/{pid}"
        queued = submit(client, pid, payload(client, pid))
        ws = client.get(f"/api/v1/workspaces/{wid}", headers=auth("owner"))
        stop = client.put(
            f"/api/v1/workspaces/{wid}/budget",
            headers={**auth("owner"), "If-Match": ws.headers["etag"]},
            json={"monthly_budget_usd": "2", "operations_stopped": True},
        )
        assert stop.status_code == 200
        execute(UUID(queued), identity_engine, jobs_control, Registry(enabled=True))
        out = job(client, pid, queued)
        assert out["error_code"] == "OPERATIONS_STOPPED"
        assert Decimal(out["cost"]["held_usd"]) == 0  # type: ignore[index]
        client.put(
            f"/api/v1/workspaces/{wid}/budget",
            headers={**auth("owner"), "If-Match": stop.headers["etag"]},
            json={"monthly_budget_usd": "2", "operations_stopped": False},
        )
        colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
        member = f"/api/v1/workspaces/{wid}/members"
        client.put(
            member, headers=auth("owner"), json={"user_id": colleague, "role": "editor"}
        )
        client.put(
            path + "/members", headers=auth("owner"), json={"user_id": colleague}
        )
        lost = submit(
            client,
            pid,
            payload(client, pid, scenario="timeout_after_accept", account="colleague"),
            account="colleague",
        )
        execute(UUID(lost), identity_engine, jobs_control, Registry(enabled=True))
        client.delete(path + f"/members/{colleague}", headers=auth("owner"))
        execute(UUID(lost), identity_engine, jobs_control, Registry(enabled=True))
        out = job(client, pid, lost)
        assert (
            out["error_code"] == "JOB_PERMISSION_REVOKED"
            and out["cost"]["actual_usd"] is None  # type: ignore[index]
        )
        assert Decimal(out["cost"]["held_usd"]) == Decimal("0.1")  # type: ignore[index]
        result = client.post(path + f"/jobs/{lost}/reconcile", headers=auth("owner"))
        assert result.status_code == 200 and result.json()["status"] == "succeeded", (
            result.text
        )
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            assert repo.session.scalars(select(FixtureReceipt)).one().attempts == 1


def test_max_attempts_rate_delay_inflight_and_cross_project_workspace_race(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = setup(client, workspace_cap="0.1")
        other = client.post(
            f"/api/v1/workspaces/{wid}/projects",
            headers=auth("owner"),
            json={**PROJECT, "monthly_budget_usd": "1"},
        ).json()["id"]
        one, two = payload(client, pid), payload(client, other)

        def reserve(item: tuple[str, dict[str, object]]) -> tuple[int, str]:
            project, data = item
            r = client.post(
                f"/api/v1/projects/{project}/jobs",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json=data,
            )
            return r.status_code, project

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(reserve, [(pid, one), (other, two)]))
        assert sorted(code for code, _ in results) == [202, 409]
        winner = next(project for code, project in results if code == 202)
        jid = client.get(
            f"/api/v1/projects/{winner}/jobs", headers=auth("owner")
        ).json()["items"][0]["id"]
        registry = Registry(enabled=True, adapter=AlwaysReject())
        for attempt in range(3):
            due(identity_engine, actor, winner, jid)
            execute(UUID(jid), identity_engine, jobs_control, registry)
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(winner),
                permission=Permission.EDIT,
                request_id=uuid4(),
            ) as repo:
                intent = repo.session.scalars(select(ProviderCall)).one()
                assert intent.attempts == attempt + 1
                row = repo.session.get(Job, UUID(jid))
                assert row is not None
                if attempt < 2:
                    assert (row.available_at - datetime.now(UTC)).total_seconds() > 9
        out = job(client, winner, jid)
        assert out["status"] == "failed" and out["error_code"] == "PROVIDER_RATE_LIMIT"
        assert Decimal(out["cost"]["held_usd"]) == 0  # type: ignore[index]
        # In-flight holds block an additional submit, without consuming an attempt.
        registry = Registry(enabled=True)
        registry.rate = registry.rate.model_copy(update={"max_in_flight": 1})
        assert isinstance(client.app, FastAPI)
        client.app.state.provider_registry = registry
        pending = submit(
            client, winner, payload(client, winner, units=5, scenario="unknown")
        )
        waiting = submit(client, winner, payload(client, winner, units=5))
        execute(UUID(pending), identity_engine, jobs_control, registry)
        execute(UUID(waiting), identity_engine, jobs_control, registry)
        assert job(client, winner, waiting)["status"] == "retry_wait"
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(winner),
            permission=Permission.EDIT,
            request_id=uuid4(),
        ) as repo:
            assert (
                repo.session.scalar(
                    select(ProviderCall).where(ProviderCall.job_id == UUID(waiting))
                )
                is None
            )
