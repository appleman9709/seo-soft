"""Task mutation, tenant boundary and append-only comment integration tests."""

import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_audit_runtime import crawl, drain, start
from test_crawl_runtime import cleanup_artifacts
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.identity.repository import worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.tasks.models import Comment, Task

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Disposable local PostgreSQL and synthetic crawl required",
)


def test_issue_to_task_scope_version_assignment_and_comment_replay(
    identity_engine: Engine,
    jobs_control: Engine,
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
            overview = f"/api/v1/projects/{pid}/overview"
            fixture = overview + "?source=fixture"
            empty = client.get(fixture, headers=auth("owner")).json()
            assert empty["audit"] is None and empty["gsc"] is None
            source = crawl(client, pid, identity_engine, jobs_control, noindex=True)
            audit = start(client, pid, source)
            drain(client, pid, audit, identity_engine, jobs_control)
            report_path = f"/api/v1/projects/{pid}/audits/{audit}"
            before = client.get(report_path, headers=auth("owner")).json()
            assert client.get(overview, headers=auth("owner")).json()["audit"] is None
            summary = client.get(fixture, headers=auth("owner")).json()["audit"]
            assert summary["id"] == str(audit) and summary["source"] == "synthetic"
            assert summary["coverage"] == before["coverage"]
            assert summary["open_count"] == before["issues"] > 0
            assert len(summary["top_issues"]) == min(5, before["issues"])
            issue = client.get(report_path + "/issues", headers=auth("owner")).json()[
                "items"
            ][0]
            base = f"/api/v1/projects/{pid}/tasks"
            created = client.post(
                base, headers=auth("owner"), json={"issue_id": issue["id"]}
            )
            assert created.status_code == 201, created.text
            task = created.json()
            assert task["issue_id"] == issue["id"] and task["status"] == "open"
            assert created.headers["etag"] == '"1"'
            assert (
                client.post(
                    base, headers=auth("owner"), json={"issue_id": issue["id"]}
                ).json()["id"]
                == task["id"]
            )
            task_path = f"{base}/{task['id']}"
            assert (
                client.patch(
                    task_path,
                    headers=auth("owner"),
                    json={"status": "done", "assignee_id": None},
                ).status_code
                == 428
            )
            assert (
                client.patch(
                    task_path,
                    headers={**auth("owner"), "If-Match": '"9"'},
                    json={"status": "done", "assignee_id": None},
                ).status_code
                == 409
            )
            assert (
                client.patch(
                    task_path,
                    headers={**auth("owner"), "If-Match": '"1"'},
                    json={"status": "done", "assignee_id": str(uuid4())},
                ).status_code
                == 422
            )
            colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
            members = f"/api/v1/workspaces/{wid}/members"
            client.put(
                members,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "viewer"},
            )
            client.put(
                f"/api/v1/projects/{pid}/members",
                headers=auth("owner"),
                json={"user_id": colleague},
            )
            assert client.get(task_path, headers=auth("colleague")).status_code == 200
            assert (
                client.post(
                    base, headers=auth("colleague"), json={"issue_id": issue["id"]}
                ).status_code
                == 403
            )
            client.put(
                members,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "editor"},
            )
            changed = client.patch(
                task_path,
                headers={**auth("colleague"), "If-Match": '"1"'},
                json={"status": "in_progress", "assignee_id": colleague},
            )
            assert changed.status_code == 200 and changed.headers["etag"] == '"2"'
            assert changed.json()["assignee_id"] == colleague
            findings = client.get(
                report_path + "/findings",
                headers=auth("owner"),
                params={"rule_id": issue["rule_id"], "result": "fail"},
            ).json()["items"]
            assert findings
            filters = {
                "rule_id": issue["rule_id"],
                "priority": issue["priority"],
                "url": findings[0]["url"],
                "task_status": "in_progress",
            }
            filtered = client.get(
                report_path + "/issues", headers=auth("owner"), params=filters
            )
            assert [row["id"] for row in filtered.json()["items"]] == [issue["id"]]
            export = client.get(
                report_path + "/export", headers=auth("owner"), params=filters
            )
            assert export.status_code == 200 and issue["rule_id"] in export.text
            for invalid_filter in (
                {"url": "https://invalid.example/not-observed"},
                {"task_status": "open"},
            ):
                params = {**filters, **invalid_filter}
                assert (
                    client.get(
                        report_path + "/issues", headers=auth("owner"), params=params
                    ).json()["items"]
                    == []
                )
                assert (
                    issue["rule_id"]
                    not in client.get(
                        report_path + "/export", headers=auth("owner"), params=params
                    ).text
                )
            comment_key = {**auth("colleague"), "Idempotency-Key": str(uuid4())}
            comment = client.post(
                task_path + "/comments",
                headers=comment_key,
                json={"body": "Synthetic review"},
            )
            assert comment.status_code == 201
            assert (
                client.post(
                    task_path + "/comments",
                    headers=comment_key,
                    json={"body": "Synthetic review"},
                ).json()["id"]
                == comment.json()["id"]
            )
            assert (
                client.post(
                    task_path + "/comments",
                    headers=comment_key,
                    json={"body": "Different"},
                ).status_code
                == 409
            )
            assert (
                len(
                    client.get(task_path + "/comments", headers=auth("owner")).json()[
                        "items"
                    ]
                )
                == 1
            )
            other = client.post(
                f"/api/v1/workspaces/{wid}/projects",
                headers=auth("owner"),
                json=PROJECT,
            ).json()["id"]
            assert (
                client.get(
                    f"/api/v1/projects/{other}/tasks/{task['id']}",
                    headers=auth("owner"),
                ).status_code
                == 404
            )
            assert (
                client.post(
                    f"/api/v1/projects/{other}/tasks",
                    headers=auth("owner"),
                    json={"issue_id": issue["id"]},
                ).status_code
                == 404
            )
            with Session(identity_engine) as session, session.begin():
                assert list(session.scalars(select(Task))) == []
                assert list(session.scalars(select(Comment))) == []
            with pytest.raises(DBAPIError):
                with worker_repository(
                    identity_engine,
                    actor_id=actor,
                    project_id=UUID(pid),
                    permission=Permission.EDIT,
                    request_id=uuid4(),
                ) as repo:
                    repo.session.execute(
                        update(Comment)
                        .where(Comment.id == UUID(comment.json()["id"]))
                        .values(body="tampered")
                    )
            with pytest.raises(DBAPIError):
                with worker_repository(
                    identity_engine,
                    actor_id=actor,
                    project_id=UUID(pid),
                    permission=Permission.EDIT,
                    request_id=uuid4(),
                ) as repo:
                    repo.session.execute(
                        update(Task)
                        .where(Task.id == UUID(task["id"]))
                        .values(assignee_id=uuid4())
                    )
            client.delete(
                f"/api/v1/projects/{pid}/members/{colleague}", headers=auth("owner")
            )
            assert client.get(task_path, headers=auth("colleague")).status_code == 404
            assert client.get(fixture, headers=auth("colleague")).status_code == 404
            assert (
                client.patch(
                    task_path,
                    headers={**auth("owner"), "If-Match": changed.headers["etag"]},
                    json={"status": "done", "assignee_id": None},
                ).status_code
                == 200
            )
            updated = client.get(fixture, headers=auth("owner")).json()["audit"]
            assert updated["open_count"] == before["issues"] - 1
            assert all(item["id"] != issue["id"] for item in updated["top_issues"])
            assert client.get(report_path, headers=auth("owner")).json() == before
        finally:
            cleanup_artifacts(identity_engine, actor, pid)
