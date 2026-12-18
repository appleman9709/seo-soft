from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from seo_optimus_api.identity import Repo
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.overview import Overview, OverviewQuery, overview

router = APIRouter(prefix="/api/v1/projects/{project_id}")


@router.get("/overview", operation_id="getProjectOverview")
def project_overview(
    project_id: UUID,
    params: Annotated[OverviewQuery, Query()],
    request: Request,
    repo: Repo,
) -> Overview:
    if params.source == "fixture" and not request.app.state.dev_auth_enabled:
        raise AccessError()
    return overview(repo, project_id, params)
