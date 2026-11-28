"""Pure aggregation engine for the SOP execution panel.

The engine is deliberately free of SQLAlchemy and FastAPI types: it consumes
plain row values and returns plain dataclasses. That keeps the 口径 (metric
definitions) unit testable and lets the tests re-derive every number with a
naive loop over the very same rows.

Metric semantics ("口径"), in one place:

* scope: to-dos whose ``due_at`` falls inside the reporting window and that are
  not soft-deleted (to-do, instance or template).
* denominator ("全部到期待办"): in-scope to-dos whose ``due_at <= as_of``, minus
  every status in ``cancelled`` / ``not_applicable``. An open to-do whose due
  date has not arrived yet is *in flight*: it is NOT in the denominator by
  default, and only joins it when ``include_in_flight`` is requested.
* ``on_time``: status completed and ``completed_at <= due_at``.
* ``timeout``: completed after ``due_at``, or still open while already overdue.
* ``skipped``: status skipped.
* execution rate = on_time / denominator, timeout rate = timeout / denominator,
  skip rate = skipped / denominator, each rounded to 4 decimals. A zero
  denominator yields ``None`` (rendered as "--"), never a fake 0.0.
* average step hours = mean working time of the completed to-dos, in hours.
* timeout top-N = grouped by (template, step name), ordered by count desc, then
  template code asc, then step name asc, then step code asc: ties never reshuffle
  between two calls, so a review deck can quote the list.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.models.sop import TodoStatus

RATE_DIGITS = 4
HOURS_DIGITS = 4

ON_TIME = "on_time"
TIMEOUT = "timeout"
SKIPPED = "skipped"
IN_FLIGHT = "in_flight"
NOT_DUE = "not_due"
EXCLUDED_STATUS = "excluded_status"
EXCLUDED_DELETED = "excluded_deleted"


@dataclass(frozen=True)
class TodoRow:
    """One to-do joined with its instance and template, as loaded from SQL."""

    todo_id: uuid.UUID
    instance_id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID
    template_code: str
    template_name: str
    step_code: str
    step_name: str
    position_code: str
    position_name: str
    status: str
    due_at: datetime
    completed_at: datetime | None
    work_seconds: int
    deleted_at: datetime | None = None
    instance_deleted_at: datetime | None = None
    template_deleted_at: datetime | None = None

    @property
    def is_deleted(self) -> bool:
        return any(
            ts is not None
            for ts in (self.deleted_at, self.instance_deleted_at, self.template_deleted_at)
        )


@dataclass
class Buckets:
    """Rows grouped by outcome, plus the excluded ones for auditing."""

    on_time: list[TodoRow] = field(default_factory=list)
    timeout: list[TodoRow] = field(default_factory=list)
    skipped: list[TodoRow] = field(default_factory=list)
    in_flight: list[TodoRow] = field(default_factory=list)

    @property
    def due(self) -> list[TodoRow]:
        return self.on_time + self.timeout + self.skipped


@dataclass
class ExclusionCounts:
    cancelled: int = 0
    not_applicable: int = 0
    soft_deleted: int = 0
    not_due: int = 0
    in_flight_excluded: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "cancelled": self.cancelled,
            "not_applicable": self.not_applicable,
            "soft_deleted": self.soft_deleted,
            "not_due": self.not_due,
            "in_flight_excluded": self.in_flight_excluded,
        }


@dataclass
class StepTimeout:
    template_code: str
    template_name: str
    step_code: str
    step_name: str
    timeout_count: int

    def as_dict(self) -> dict[str, object]:
        return {
            "template_code": self.template_code,
            "template_name": self.template_name,
            "step_code": self.step_code,
            "step_name": self.step_name,
            "timeout_count": self.timeout_count,
        }


@dataclass
class PositionRate:
    position_code: str
    position_name: str
    due_todo_count: int
    on_time_count: int
    execution_rate: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "position_code": self.position_code,
            "position_name": self.position_name,
            "due_todo_count": self.due_todo_count,
            "on_time_count": self.on_time_count,
            "execution_rate": self.execution_rate,
        }


@dataclass
class WeekPoint:
    week: str
    week_start: date
    due_todo_count: int
    on_time_count: int
    timeout_count: int
    execution_rate: float | None
    timeout_rate: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "week": self.week,
            "week_start": self.week_start.isoformat(),
            "due_todo_count": self.due_todo_count,
            "on_time_count": self.on_time_count,
            "timeout_count": self.timeout_count,
            "execution_rate": self.execution_rate,
            "timeout_rate": self.timeout_rate,
        }


@dataclass
class Metrics:
    as_of: datetime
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
    timeout_top_steps: list[StepTimeout]
    by_position: list[PositionRate]
    trend: list[WeekPoint]
    excluded: ExclusionCounts
    template_scope: list[dict[str, str]]


def rate(numerator: int, denominator: int) -> float | None:
    """Ratio rounded to 4 decimals, or ``None`` when the denominator is 0."""
    if denominator <= 0:
        return None
    return round(numerator / denominator, RATE_DIGITS)


def classify(row: TodoRow, as_of: datetime) -> str:
    """Bucket one to-do: on_time / timeout / skipped / in_flight / not_due / excluded."""
    if row.is_deleted:
        return EXCLUDED_DELETED
    if row.status in TodoStatus.EXCLUDED_FROM_DENOMINATOR:
        return EXCLUDED_STATUS
    if row.due_at > as_of:
        # not due yet: an open to-do is in flight, a closed one finished early
        if row.status in TodoStatus.OPEN:
            return IN_FLIGHT
        return NOT_DUE
    if row.status == TodoStatus.COMPLETED:
        if row.completed_at is not None and row.completed_at <= row.due_at:
            return ON_TIME
        return TIMEOUT
    if row.status == TodoStatus.SKIPPED:
        return SKIPPED
    # open while already overdue is a timeout, not a silent zero
    return TIMEOUT


def bucket_todos(rows: list[TodoRow], as_of: datetime) -> tuple[Buckets, ExclusionCounts]:
    buckets = Buckets()
    excluded = ExclusionCounts()
    for row in rows:
        bucket = classify(row, as_of)
        if bucket == ON_TIME:
            buckets.on_time.append(row)
        elif bucket == TIMEOUT:
            buckets.timeout.append(row)
        elif bucket == SKIPPED:
            buckets.skipped.append(row)
        elif bucket == IN_FLIGHT:
            buckets.in_flight.append(row)
        elif bucket == NOT_DUE:
            excluded.not_due += 1
        elif bucket == EXCLUDED_DELETED:
            excluded.soft_deleted += 1
        elif row.status == TodoStatus.CANCELLED:
            excluded.cancelled += 1
        else:
            excluded.not_applicable += 1
    if not 0:
        excluded.in_flight_excluded = 0
    return buckets, excluded


def denominator_rows(buckets: Buckets, include_in_flight: bool = False) -> list[TodoRow]:
    rows = list(buckets.due)
    if include_in_flight:
        rows += buckets.in_flight
    return rows


def average_step_hours(buckets: Buckets, include_in_flight: bool = False) -> float | None:
    """Mean working time of completed to-dos (on time or late), in hours."""
    completed = [
        row
        for row in denominator_rows(buckets, include_in_flight)
        if row.status == TodoStatus.COMPLETED and row.completed_at is not None
    ]
    if not completed:
        return None
    total_seconds = sum(row.work_seconds for row in completed)
    return round(total_seconds / len(completed) / 3600.0, HOURS_DIGITS)


def timeout_top_steps(
    buckets: Buckets,
    top_n: int = 5,
    include_in_flight: bool = False,
) -> list[StepTimeout]:
    """Group timeouts by (template, step) and return the top N, ties stable."""
    rows = list(buckets.timeout)
    counts: dict[tuple[str, str, str], int] = {}
    display: dict[tuple[str, str, str], tuple[str, str]] = {}
    for row in rows:
        key = (row.template_code, row.step_name, row.step_code)
        counts[key] = counts.get(key, 0) + 1
        display[key] = (row.template_name, row.step_name)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1], item[0][2]))
    top: list[StepTimeout] = []
    for (template_code, step_name, step_code), count in ordered[: max(top_n, 0)]:
        template_name, _ = display[(template_code, step_name, step_code)]
        top.append(
            StepTimeout(
                template_code=template_code,
                template_name=template_name,
                step_code=step_code,
                step_name=step_name,
                timeout_count=count,
            )
        )
    return top


def position_rates(buckets: Buckets, include_in_flight: bool = False) -> list[PositionRate]:
    """Execution rate per position, ordered by position code for stable output."""
    totals: dict[str, list[int]] = {}
    names: dict[str, str] = {}
    for row in denominator_rows(buckets, include_in_flight):
        entry = totals.setdefault(row.position_code, [0, 0])
        entry[0] += 1
        if row.status == TodoStatus.COMPLETED and row.completed_at is not None and row.completed_at <= row.due_at:
            entry[1] += 1
        names[row.position_code] = row.position_name
    out: list[PositionRate] = []
    for code in sorted(totals):
        due_count, on_time = totals[code]
        out.append(
            PositionRate(
                position_code=code,
                position_name=names[code],
                due_todo_count=due_count,
                on_time_count=on_time,
                execution_rate=rate(on_time, due_count),
            )
        )
    return out


def iso_week_start(moment: datetime) -> date:
    """Monday of the ISO week containing ``moment`` (naive UTC)."""
    day = moment.date()
    return day - timedelta(days=day.weekday())


def weekly_trend(
    buckets: Buckets,
    as_of: datetime,
    weeks: int = 12,
    include_in_flight: bool = False,
) -> list[WeekPoint]:
    """Execution and timeout rate for the last ``weeks`` ISO weeks, oldest first."""
    end_week = iso_week_start(as_of)
    starts = [end_week - timedelta(days=7 * offset) for offset in range(weeks - 1, -1, -1)]
    index = {start: i for i, start in enumerate(starts)}
    due_counts = [0] * weeks
    on_time_counts = [0] * weeks
    timeout_counts = [0] * weeks
    for row in denominator_rows(buckets, include_in_flight):
        slot = index.get(iso_week_start(row.due_at))
        if slot is None:
            continue
        due_counts[slot] += 1
        if row.status == TodoStatus.COMPLETED and row.completed_at is not None and row.completed_at <= row.due_at:
            on_time_counts[slot] += 1
        else:
            timeout_counts[slot] += 1
    points: list[WeekPoint] = []
    for i, start in enumerate(starts):
        year, week, _ = start.isocalendar()
        points.append(
            WeekPoint(
                week=f"{year}-W{week:02d}",
                week_start=start,
                due_todo_count=due_counts[i],
                on_time_count=on_time_counts[i],
                timeout_count=timeout_counts[i],
                execution_rate=rate(on_time_counts[i], due_counts[i]),
                timeout_rate=rate(timeout_counts[i], due_counts[i]),
            )
        )
    return points


def compute_metrics(
    rows: list[TodoRow],
    as_of: datetime,
    include_in_flight: bool = False,
    top_n: int = 5,
    trend_weeks: int = 12,
) -> Metrics:
    """Compute every panel figure from one pass over the rows."""
    buckets, excluded = bucket_todos(rows, as_of)
    if not include_in_flight:
        excluded.in_flight_excluded = len(buckets.in_flight)
    denominator = len(denominator_rows(buckets, include_in_flight))
    instances = {row.instance_id for row in rows if not row.is_deleted}
    scope: dict[str, str] = {}
    for row in rows:
        scope.setdefault(row.template_code, row.template_name)
    return Metrics(
        as_of=as_of,
        instance_count=len(instances),
        due_todo_count=denominator,
        on_time_count=len(buckets.on_time),
        timeout_count=len(buckets.timeout),
        skipped_count=len(buckets.skipped),
        in_flight_count=len(buckets.in_flight),
        execution_rate=rate(len(buckets.on_time), denominator),
        timeout_rate=rate(len(buckets.timeout), denominator),
        skip_rate=rate(len(buckets.skipped), denominator),
        avg_step_hours=average_step_hours(buckets, include_in_flight),
        timeout_top_steps=timeout_top_steps(buckets, top_n),
        by_position=position_rates(buckets, include_in_flight),
        trend=weekly_trend(buckets, as_of, trend_weeks, include_in_flight),
        excluded=excluded,
        template_scope=[
            {"template_code": code, "template_name": name} for code, name in sorted(scope.items())
        ],
    )
