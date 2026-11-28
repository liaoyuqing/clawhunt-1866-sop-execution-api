"""口径库 (metric definition registry).

The dashboard never hard codes a formula in a route: every figure the panel
shows is addressed by a stable metric code, and the code resolves through this
registry to a definition plus its computation function. Adding a figure means
registering a definition here, not editing the endpoint.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.metrics.engine import Buckets, Metrics


class MetricCode:
    """Stable codes published by this module (the panel may filter on them)."""

    INSTANCE_COUNT = "sop.instance_count"
    DUE_TODO_COUNT = "sop.due_todo_count"
    EXECUTION_RATE = "sop.execution_rate"
    TIMEOUT_RATE = "sop.timeout_rate"
    SKIP_RATE = "sop.skip_rate"
    AVG_STEP_HOURS = "sop.avg_step_hours"
    TIMEOUT_TOP_STEPS = "sop.timeout_top_steps"
    POSITION_EXECUTION_RATE = "sop.position_execution_rate"
    TREND_12W = "sop.trend_12w"


@dataclass(frozen=True)
class MetricDefinition:
    """One registered metric: what it means, how it is computed, what it returns."""

    code: str
    name: str
    formula: str
    unit: str
    description: str
    compute: Callable[[Metrics], Any]

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "name": self.name,
            "formula": self.formula,
            "unit": self.unit,
            "description": self.description,
        }


_REGISTRY: dict[str, MetricDefinition] = {}


def register(definition: MetricDefinition) -> MetricDefinition:
    """Register a metric definition; re-registering the same code is an error."""
    if definition.code in _REGISTRY:
        raise ValueError(f"metric already registered: {definition.code}")
    _REGISTRY[definition.code] = definition
    return definition


def get(code: str) -> MetricDefinition:
    try:
        return _REGISTRY[code]
    except KeyError:
        raise KeyError(f"unknown metric code: {code}") from None


def list_definitions() -> list[MetricDefinition]:
    return [_REGISTRY[code] for code in sorted(_REGISTRY)]


def compute(code: str, metrics: Metrics) -> Any:
    return get(code).compute(metrics)


def compute_all(metrics: Metrics) -> dict[str, Any]:
    """Every registered figure, keyed by metric code (audit / QA payload)."""
    return {code: definition.compute(metrics) for code, definition in sorted(_REGISTRY.items())}


def reset_registry() -> None:
    """Test helper: clear the registry (the default registrations run on import)."""
    _REGISTRY.clear()


DEFAULTS = [
    MetricDefinition(
        code=MetricCode.INSTANCE_COUNT,
        name="实例数",
        formula="count(distinct instance_id)",
        unit="个",
        description="统计窗口内去重后的 SOP 实例数量（不含软删除）。",
        compute=lambda m: m.instance_count,
    ),
    MetricDefinition(
        code=MetricCode.DUE_TODO_COUNT,
        name="到期待办数",
        formula="count(todo) where due_at <= as_of and status not in (cancelled, not_applicable)",
        unit="条",
        description="执行率/超时率/跳过率的共同分母；已取消与不适用一律排除。",
        compute=lambda m: m.due_todo_count,
    ),
    MetricDefinition(
        code=MetricCode.EXECUTION_RATE,
        name="SOP 执行率",
        formula="on_time / due_todo_count",
        unit="ratio",
        description="按时完成的待办占全部到期待办的比例；超时完成不计入分子。",
        compute=lambda m: m.execution_rate,
    ),
    MetricDefinition(
        code=MetricCode.TIMEOUT_RATE,
        name="超时率",
        formula="timeout / due_todo_count",
        unit="ratio",
        description="超时完成或到期仍未完成的待办占比。",
        compute=lambda m: m.timeout_rate,
    ),
    MetricDefinition(
        code=MetricCode.SKIP_RATE,
        name="跳过率",
        formula="skipped / due_todo_count",
        unit="ratio",
        description="被标记跳过的待办占比。",
        compute=lambda m: m.skip_rate,
    ),
    MetricDefinition(
        code=MetricCode.AVG_STEP_HOURS,
        name="平均步骤耗时",
        formula="sum(work_seconds of completed) / count(completed) / 3600",
        unit="小时",
        description="已完待办的平均工作时长，按工作小时计（非自然小时）。",
        compute=lambda m: m.avg_step_hours,
    ),
    MetricDefinition(
        code=MetricCode.TIMEOUT_TOP_STEPS,
        name="超时最多的步骤",
        formula="group by (template, step) order by count desc, template asc, step asc limit 5",
        unit="list",
        description="超时次数最多的 5 个步骤；同次数时按模板与步骤名稳定排序。",
        compute=lambda m: [item.as_dict() for item in m.timeout_top_steps],
    ),
    MetricDefinition(
        code=MetricCode.POSITION_EXECUTION_RATE,
        name="按岗位执行率",
        formula="on_time(position) / due_todo_count(position)",
        unit="list",
        description="按岗位分组的执行率，按岗位编码升序输出。",
        compute=lambda m: [item.as_dict() for item in m.by_position],
    ),
    MetricDefinition(
        code=MetricCode.TREND_12W,
        name="近 12 周趋势",
        formula="per iso week: execution_rate, timeout_rate",
        unit="list",
        description="最近 12 个 ISO 周的执行率与超时率，按周升序。",
        compute=lambda m: [item.as_dict() for item in m.trend],
    ),
]


def register_defaults() -> None:
    for definition in DEFAULTS:
        if definition.code not in _REGISTRY:
            register(definition)


register_defaults()
