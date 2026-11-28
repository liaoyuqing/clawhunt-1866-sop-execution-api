"""Read the mirrored S3-SOP rows for one scope and aggregate them.

This is the only place that touches SQL for the panel. It never writes: the
S3-SOP tables are owned by another work order and reached read-only (when that
order is not deployed yet, ``app.services.sop_source.StubSopSource`` supplies the
same rows from a fixture instead, see the README integration section).
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.metrics.engine import Metrics, TodoRow, compute_metrics
from app.models.sop import SopInstance, SopTemplate, SopTodo


def load_rows(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    window_start: datetime,
    window_end: datetime,
    template: str | None = None,
) -> list[TodoRow]:
    """Load the to-dos whose due date falls in [window_start, window_end).

    Soft-deleted rows are returned too (with their ``deleted_at``) so the engine
    can report them in the exclusion audit; the filter here is only on scope.
    """
    stmt = (
        select(
            SopTodo.id,
            SopTodo.instance_id,
            SopTodo.org_id,
            SopTodo.site_id,
            SopTodo.step_code,
            SopTodo.step_name,
            SopTodo.status,
            SopTodo.due_at,
            SopTodo.completed_at,
            SopTodo.work_seconds,
            SopTodo.deleted_at,
            SopInstance.position_code,
            SopInstance.position_name,
            SopInstance.deleted_at.label("instance_deleted_at"),
            SopTemplate.code.label("template_code"),
            SopTemplate.name.label("template_name"),
            SopTemplate.deleted_at.label("template_deleted_at"),
        )
        .join(SopInstance, SopInstance.id == SopTodo.instance_id)
        .join(SopTemplate, SopTemplate.id == SopInstance.template_id)
        .where(
            and_(
                SopTodo.org_id == org_id,
                SopTodo.site_id == site_id,
                SopTodo.due_at >= window_start,
                SopTodo.due_at < window_end,
            )
        )
    )
    if template:
        stmt = stmt.where(SopTemplate.code == template)
    rows: list[TodoRow] = []
    for record in session.execute(stmt).all():
        rows.append(
            TodoRow(
                todo_id=record.id,
                instance_id=record.instance_id,
                org_id=record.org_id,
                site_id=record.site_id,
                template_code=record.template_code,
                template_name=record.template_name,
                step_code=record.step_code,
                step_name=record.step_name,
                position_code=record.position_code,
                position_name=record.position_name,
                status=record.status,
                due_at=record.due_at,
                completed_at=record.completed_at,
                work_seconds=record.work_seconds or 0,
                deleted_at=record.deleted_at,
                instance_deleted_at=record.instance_deleted_at,
                template_deleted_at=record.template_deleted_at,
            )
        )
    return rows


def aggregate(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    window_start: datetime,
    window_end: datetime,
    as_of: datetime,
    template: str | None = None,
    include_in_flight: bool = False,
    top_n: int = 5,
    trend_weeks: int = 12,
) -> Metrics:
    """Load the scope and compute every registered figure."""
    rows = load_rows(
        session,
        org_id=org_id,
        site_id=site_id,
        window_start=window_start,
        window_end=window_end,
        template=template,
    )
    return compute_metrics(
        rows,
        as_of=as_of,
        include_in_flight=include_in_flight,
        top_n=top_n,
        trend_weeks=trend_weeks,
    )
