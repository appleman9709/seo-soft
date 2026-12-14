"""Local health and T01 tenant endpoints. External providers remain disabled."""

from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.responses import Response as StarletteResponse

from seo_optimus_api.audit import router as audit_router
from seo_optimus_api.audit_flow import router as audit_flow_router
from seo_optimus_api.crawl import router as crawl_router
from seo_optimus_api.enrichment import router as enrichment_router
from seo_optimus_api.identity import router
from seo_optimus_api.jobs import router as jobs_router
from seo_optimus_api.limits import BodyLimit
from seo_optimus_api.tasks import router as tasks_router
from seo_optimus_api.usage import router as usage_router
from seo_optimus_backend import APPLICATION_NAME
from seo_optimus_backend.config import load_settings
from seo_optimus_backend.health import (
    Liveness,
    Readiness,
    ReadinessMonitor,
    local_monitor,
)
from seo_optimus_backend.identity.auth import TokenVerifier
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Problem
from seo_optimus_backend.telemetry import Operation, correlation, telemetry
from seo_optimus_backend.usage.gateway import Registry, local_registry


def create_app(
    monitor: ReadinessMonitor | None = None,
    *,
    identity_engine: Engine | None = None,
    token_verifier: TokenVerifier | None = None,
    dev_auth_enabled: bool | None = None,
    provider_registry: Registry | None = None,
) -> FastAPI:
    monitor = monitor or local_monitor()
    application = FastAPI(
        title=APPLICATION_NAME,
        version="0.0.0",
        responses={code: {"model": Problem} for code in (400, 403, 408, 413, 414, 500)},
    )
    application.add_middleware(BodyLimit)
    application.state.identity_engine = identity_engine
    application.state.token_verifier = token_verifier
    application.state.provider_registry = provider_registry or local_registry()
    application.state.dev_auth_enabled = (
        load_settings().dev_auth_enabled
        if dev_auth_enabled is None
        else dev_auth_enabled
    )
    application.include_router(router)
    application.include_router(jobs_router)
    application.include_router(tasks_router)
    application.include_router(crawl_router)
    application.include_router(enrichment_router)
    application.include_router(audit_router)
    application.include_router(audit_flow_router)
    application.include_router(usage_router)

    def problem(request: Request, status: int, code: str) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
        if status == 429:
            headers["Retry-After"] = "60"
        return JSONResponse(
            {
                "type": "about:blank",
                "title": code,
                "status": status,
                "code": code,
                "detail": code,
                "request_id": str(request.state.request_id),
                "retryable": status == 503,
            },
            status_code=status,
            media_type="application/problem+json",
            headers=headers,
        )

    @application.exception_handler(AccessError)
    async def access_error(request: Request, error: AccessError) -> JSONResponse:
        return problem(request, error.status, error.code)

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        codes = {
            400: "INVALID_REQUEST",
            404: "RESOURCE_NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
            408: "REQUEST_TIMEOUT",
            413: "REQUEST_TOO_LARGE",
        }
        return problem(
            request, error.status_code, codes.get(error.status_code, "REQUEST_REJECTED")
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return problem(request, 422, "VALIDATION_ERROR")

    @application.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
        return problem(
            request,
            409 if isinstance(error, IntegrityError) else 503,
            "CONSTRAINT_CONFLICT"
            if isinstance(error, IntegrityError)
            else "DATABASE_UNAVAILABLE",
        )

    @application.middleware("http")
    async def operational_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[StarletteResponse]],
    ) -> StarletteResponse:
        request.state.request_id = uuid4()
        response: StarletteResponse
        with (
            correlation(request_id=request.state.request_id),
            telemetry().observe(Operation.HTTP) as observation,
        ):
            if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get(
                "origin"
            ) not in {None, f"http://127.0.0.1:{load_settings().web_port}"}:
                response = problem(request, 403, "ORIGIN_INVALID")
            elif len(request.scope.get("query_string", b"")) > 8192:
                response = problem(request, 414, "REQUEST_TOO_LARGE")
            else:
                try:
                    response = await call_next(request)
                except Exception:
                    response = problem(request, 500, "INTERNAL_ERROR")
            telemetry().http_result(response.status_code)
            observation.failed = response.status_code >= 500
        response.headers["X-Request-ID"] = str(request.state.request_id)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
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
