"""Response models for the SOP execution panel (also the OpenAPI shape)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class EnvelopeMeta(BaseModel):
    model_config = ConfigDict(extra="allow")

    request_id: str = Field(description="Echo of X-Request-Id, minted when absent.")


class Envelope(BaseModel, Generic[T]):
    """Unified response envelope: success / code / message / data / meta."""

    success: bool
    code: str
    message: str = ""
    data: T | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class PeriodInfo(BaseModel):
    label: str
    start: datetime
    end: datetime


class StepTimeoutOut(BaseModel):
    template_code: str
    template_name: str
    step_code: str
    step_name: str
    timeout_count: int


class PositionRateOut(BaseModel):
    position_code: str
    position_name: str
    due_todo_count: int
    on_time_count: int
    execution_rate: float | None


class WeekPointOut(BaseModel):
    week: str
    week_start: date
    due_todo_count: int
    on_time_count: int
    timeout_count: int
    execution_rate: float | None
    timeout_rate: float | None


class ExclusionOut(BaseModel):
    cancelled: int
    not_applicable: int
    soft_deleted: int
    not_due: int
    in_flight_excluded: int


class SopExecutionOut(BaseModel):
    """Everything the panel renders, in one read."""

    org_id: str
    site_id: str
    period: PeriodInfo
    as_of: datetime
    template: str | None = None
    include_in_flight: bool = False
    instance_count: int
    due_todo_count: int
    on_time_count: int
    timeout_count: int
    skipped_count: int
    in_flight_count: int
    execution_rate: float | None
    timeout_rate: float | None
    skip_rate: float | None
    avg_step_hours: float | None
    timeout_top_steps: list[StepTimeoutOut]
    by_position: list[PositionRateOut]
    trend: list[WeekPointOut]
    excluded: ExclusionOut
    template_scope: list[dict[str, str]]
    metric_codes: dict[str, Any] = Field(
        default_factory=dict,
        description="Every registered 口径 code mapped to its computed value.",
    )


class MetricDefinitionOut(BaseModel):
    code: str
    name: str
    formula: str
    unit: str
    description: str
