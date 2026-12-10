from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import select

from seo_optimus_api.identity import Cursor, Limit, Repo
from seo_optimus_api.jobs import Key, accepted
from seo_optimus_backend.crawl.schemas import RawLink
from seo_optimus_backend.enrichment.models import Item
from seo_optimus_backend.enrichment.schemas import (
    EnrichInput,
    EnrichOut,
    ItemOut,
    Method,
    State,
)
from seo_optimus_backend.enrichment.service import get_enrichment, output
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Page, Problem
from seo_optimus_backend.jobs.schemas import JobOut
from seo_optimus_backend.jobs.service import submit
from seo_optimus_backend.storage import ObjectRef, ScopedStorage, StorageError, local_s3

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    responses={
        code: {"model": Problem} for code in (401, 403, 404, 409, 422, 429, 503)
    },
)


@router.post(
    "/enrichments",
    response_model=JobOut,
    status_code=202,
    operation_id="createEnrichment",
)
def create(
    project_id: UUID,
    data: EnrichInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)


@router.get(
    "/enrichments/{enrichment_id}",
    response_model=EnrichOut,
    operation_id="getEnrichment",
)
def read(project_id: UUID, enrichment_id: UUID, repo: Repo) -> EnrichOut:
    return output(repo, get_enrichment(repo, project_id, enrichment_id))


@router.get(
    "/enrichments/{enrichment_id}/items",
    response_model=Page[ItemOut],
    operation_id="enrichmentItems",
)
def items(
    project_id: UUID,
    enrichment_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[ItemOut]:
    run = get_enrichment(repo, project_id, enrichment_id)
    query = select(Item).where(Item.enrichment_id == run.id)
    if cursor:
        query = query.where(Item.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Item.id).limit(limit + 1)))
    return Page(
        items=[
            ItemOut(
                id=i.id,
                source_snapshot_id=i.source_snapshot_id,
                method=Method(i.method),
                state=State(i.state),
                url=i.url,
                template=i.template,
                reason=i.reason,
                error_code=i.error_code,
                observed_at=i.observed_at,
                result=i.result,
                raw_available=i.ref is not None
                and i.body is None
                and i.state in {State.SUCCEEDED, State.PARTIAL},
            )
            for i in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/enrichments/{enrichment_id}/items/{item_id}/raw-link",
    response_model=RawLink,
    operation_id="enrichmentRawLink",
)
def raw(project_id: UUID, enrichment_id: UUID, item_id: UUID, repo: Repo) -> RawLink:
    run = get_enrichment(repo, project_id, enrichment_id)
    item = repo.session.scalar(
        select(Item).where(Item.id == item_id, Item.enrichment_id == run.id)
    )
    if item is None:
        raise AccessError()
    if (
        item.ref is None
        or item.body is not None
        or item.state not in {State.SUCCEEDED, State.PARTIAL}
    ):
        raise AccessError("ENRICH_RAW_UNAVAILABLE", 503)
    try:
        return RawLink(
            url=ScopedStorage(repo, project_id, local_s3()).signed_read(
                ObjectRef.model_validate(item.ref)
            )
        )
    except StorageError:
        raise AccessError("ENRICH_RAW_UNAVAILABLE", 503) from None
