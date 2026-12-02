"""Local operational endpoints. Tenant/business routes follow in T01+."""

from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from starlette.responses import Response as StarletteResponse

from seo_optimus_backend import APPLICATION_NAME
from seo_optimus_backend.health import (
    Liveness,
    Readiness,
    ReadinessMonitor,
    local_monitor,
)


def create_app(monitor: ReadinessMonitor | None = None) -> FastAPI:
    monitor = monitor or local_monitor()
    application = FastAPI(title=APPLICATION_NAME, version="0.0.0")

    @application.middleware("http")
    async def operational_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[StarletteResponse]],
    ) -> StarletteResponse:
        response = await call_next(request)
        response.headers["X-Request-ID"] = str(uuid4())
        response.headers["Cache-Control"] = "no-store"
        return response

    @application.get("/health/live", response_model=Liveness, operation_id="healthLive")
    async def live() -> Liveness:
        return Liveness()

    @application.get(
        "/health/ready",
        operation_id="healthReady",
        response_model=Readiness,
        responses={503: {"model": Readiness}},
    )
    async def ready(response: Response) -> Readiness:
        report = await monitor.check()
        response.status_code = 200 if report.status == "ready" else 503
        return report

    return application


app = create_app()
