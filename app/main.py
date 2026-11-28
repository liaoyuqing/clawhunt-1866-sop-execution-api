"""FastAPI application factory for the SOP execution dashboard aggregate."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import dashboard
from app.cache.backend import build_cache
from app.core.config import Settings, get_settings
from app.core.envelope import RequestIdMiddleware, envelope_error, envelope_ok, new_request_id
from app.core.errors import ApiError

logger = logging.getLogger(__name__)

OPENAPI_TAGS = [
    {"name": "dashboard", "description": "管理驾驶舱 · SOP 执行面板聚合接口"},
]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app; tests pass their own ``Settings`` (temp DB, stub source)."""
    settings = settings or get_settings()
    app = FastAPI(
        title="SOP Execution Dashboard API",
        version=settings.app_version,
        description="SOP 执行面板聚合接口（管理驾驶舱）。只读 S3-SOP 的实例与待办表；口径按口径库编码取数；统一响应信封 + 权限依赖 + 缓存。",
        openapi_tags=OPENAPI_TAGS,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.state.settings = settings
    app.state.stub_source = None
    # Routes ask for ``get_settings``; bind it to this instance's settings so a
    # test app (temp DB, known secret) never falls back to the process-wide env.
    app.dependency_overrides[get_settings] = lambda: settings
    app.add_middleware(RequestIdMiddleware)

    from app.db.session import build_engine, build_session_factory

    engine = build_engine(settings.database_url)
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)
    app.state.cache = build_cache(settings.redis_url, settings.cache_ttl_seconds)

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None) or new_request_id()
        return JSONResponse(
            status_code=exc.status_code,
            content=envelope_error(exc.code, exc.message, request_id=request_id),
            headers={"X-Request-Id": request_id},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None) or new_request_id()
        return JSONResponse(
            status_code=422,
            content=envelope_error(
                "VALIDATION_FAILED",
                "request parameters did not validate",
                meta={"errors": exc.errors()},
                request_id=request_id,
            ),
            headers={"X-Request-Id": request_id},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None) or new_request_id()
        code = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND"}.get(
            exc.status_code, "HTTP_ERROR"
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=envelope_error(code, str(exc.detail), request_id=request_id),
            headers={"X-Request-Id": request_id},
        )

    app.include_router(dashboard.router, prefix=settings.api_prefix)

    @app.get("/healthz", tags=["ops"], summary="存活探针")
    async def healthz(request: Request) -> dict:
        return envelope_ok(
            {"status": "ok", "version": settings.app_version},
            request_id=request.state.request_id,
        )

    @app.get("/readyz", tags=["ops"], summary="就绪探针（含缓存后端）")
    async def readyz(request: Request) -> dict:
        return envelope_ok(
            {
                "status": "ok",
                "cache_backend": getattr(app.state.cache, "name", "unknown"),
                "database": settings.database_url.split(":", 1)[0],
            },
            request_id=request.state.request_id,
        )

    return app


app = create_app()
