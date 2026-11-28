"""``GET /api/dash/sop-execution`` — the SOP execution panel aggregate."""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import get_cache, get_sop_source
from app.cache.backend import CacheBackend, cache_key
from app.core.config import Settings, get_settings
from app.core.envelope import envelope_ok
from app.core.errors import Forbidden, ValidationFailed
from app.core.period import parse_period, resolve_as_of
from app.core.security import Principal, require_permission
from app.metrics import registry
from app.metrics.engine import Metrics, compute_metrics
from app.schemas.dashboard import Envelope, MetricDefinitionOut, SopExecutionOut
from app.services.sop_source import SopSource

router = APIRouter(tags=["dashboard"])

PERMISSION = "dash:read"


def _parse_uuid(value: str | None, field: str) -> uuid.UUID:
    if not value:
        raise ValidationFailed(f"{field} is required")
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ValidationFailed(f"{field} is not a valid UUID") from None


def _serialize(
    metrics: Metrics,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    period_label: str,
    period_start: datetime,
    period_end: datetime,
    template: str | None,
    include_in_flight: bool,
) -> dict:
    return {
        "org_id": str(org_id),
        "site_id": str(site_id),
        "period": {
            "label": period_label,
            "start": period_start.isoformat(),
            "end": period_end.isoformat(),
        },
        "as_of": metrics.as_of.isoformat(),
        "template": template,
        "include_in_flight": include_in_flight,
        "instance_count": metrics.instance_count,
        "due_todo_count": metrics.due_todo_count,
        "on_time_count": metrics.on_time_count,
        "timeout_count": metrics.timeout_count,
        "skipped_count": metrics.skipped_count,
        "in_flight_count": metrics.in_flight_count,
        "execution_rate": metrics.execution_rate,
        "timeout_rate": metrics.timeout_rate,
        "skip_rate": metrics.skip_rate,
        "avg_step_hours": metrics.avg_step_hours,
        "timeout_top_steps": [item.as_dict() for item in metrics.timeout_top_steps],
        "by_position": [item.as_dict() for item in metrics.by_position],
        "trend": [point.as_dict() for point in metrics.trend],
        "excluded": metrics.excluded.as_dict(),
        "template_scope": metrics.template_scope,
        "metric_codes": registry.compute_all(metrics),
    }


@router.get(
    "/dash/sop-execution",
    response_model=Envelope[SopExecutionOut],
    summary="SOP 执行面板聚合数据",
    responses={
        401: {"description": "missing or invalid bearer token"},
        403: {"description": "the token cannot read the requested site"},
        422: {"description": "bad site_id / period / template"},
    },
)
async def get_sop_execution(
    request: Request,
    site_id: str | None = Query(default=None, description="站点 UUID"),
    period: str | None = Query(
        default=None,
        description="YYYY-MM | YYYY-Www | YYYY-Qn | YYYY-MM-DD..YYYY-MM-DD",
    ),
    template: str | None = Query(default=None, description="模板编码，留空表示全部模板"),
    include_in_flight: bool = Query(
        default=False, description="是否把未到期且未完成（进行中）的待办计入分母"
    ),
    as_of: str | None = Query(
        default=None, description="回放评估时刻（ISO 8601），仅对具备 dash:admin 的角色生效"
    ),
    principal: Principal = Depends(require_permission(PERMISSION)),
    source: SopSource = Depends(get_sop_source),
    cache: CacheBackend = Depends(get_cache),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Aggregate the SOP execution figures for one site and one period.

    口径 (semantics) live in ``app.metrics.engine`` and are registered in
    ``app.metrics.registry``; this handler only resolves scope, enforces the
    permission, and caches the serialized payload.
    """
    site = _parse_uuid(site_id, "site_id")
    if not principal.site_allowed(site):
        raise Forbidden("token scope does not include this site")

    now = datetime.utcnow()
    resolved = parse_period(period, now)
    evaluation_instant = resolve_as_of(resolved, now)
    if as_of:
        if not principal.allows("dash:admin") or not settings.allow_as_of_override:
            raise Forbidden("as_of replay requires the dash:admin permission")
        try:
            evaluation_instant = datetime.fromisoformat(as_of)
        except ValueError:
            raise ValidationFailed("as_of must be ISO 8601") from None
        if evaluation_instant.tzinfo is not None:
            evaluation_instant = evaluation_instant.astimezone(tz=None).replace(tzinfo=None)

    if template is not None and not template.strip():
        template = None

    key = cache_key(
        {
            "org": principal.org_id,
            "site": site,
            "period": resolved.label,
            "template": template or "",
            "as_of": evaluation_instant.isoformat(),
            "in_flight": include_in_flight,
            "source": source.name,
            "version": settings.app_version,
        },
        salt=settings.require_cache_key_salt(),
    )
    cached = cache.get(key)
    if cached is not None:
        meta = {"cached": True, "cache_key": key, "source": source.name}
        return envelope_ok(cached, meta=meta, request_id=request.state.request_id)

    rows = source.fetch_todos(
        org_id=principal.org_id,
        site_id=site,
        window_start=resolved.start,
        window_end=resolved.end,
        template=template,
    )
    metrics = compute_metrics(
        rows,
        as_of=evaluation_instant,
        include_in_flight=include_in_flight,
        top_n=settings.timeout_top_n,
        trend_weeks=settings.trend_weeks,
    )
    payload = _serialize(
        metrics,
        org_id=principal.org_id,
        site_id=site,
        period_label=resolved.label,
        period_start=resolved.start,
        period_end=resolved.end,
        template=template,
        include_in_flight=include_in_flight,
    )
    if settings.cache_ttl_seconds > 0:
        cache.set(key, payload, settings.cache_ttl_seconds)
    meta = {
        "cached": False,
        "cache_key": key,
        "ttl_seconds": settings.cache_ttl_seconds,
        "source": source.name,
        "metric_codes": [definition.code for definition in registry.list_definitions()],
    }
    return envelope_ok(payload, meta=meta, request_id=request.state.request_id)


@router.get(
    "/dash/metrics",
    response_model=Envelope[list[MetricDefinitionOut]],
    summary="口径库已注册指标清单",
)
async def list_metrics(
    request: Request,
    principal: Principal = Depends(require_permission(PERMISSION)),
) -> dict:
    """Publish the registered 口径 codes so the panel and the QA sheet agree."""
    definitions = [definition.as_dict() for definition in registry.list_definitions()]
    return envelope_ok(
        definitions,
        meta={"count": len(definitions)},
        request_id=request.state.request_id,
    )
