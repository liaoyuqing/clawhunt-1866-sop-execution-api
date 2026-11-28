"""AC1: 虚构待办数据上执行率、超时率、跳过率与手工计算一致。

The expected numbers are not read from the implementation: every one of them is
re-derived here by a naive loop over the same fixture rows (``hand_*`` helpers),
and the two results are compared. The fixture is 12 on time + 5 late + 2 skipped
+ 1 in flight, evaluated at 2026-10-15T00:00 with the October window, so the
default denominator is 19 and the in-flight denominator is 20.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from app.metrics.engine import compute_metrics
from app.services.fixture_loader import load_fixture

AS_OF = datetime(2026, 10, 15, 0, 0, 0)
ON_TIME = "completed"


def _is_on_time(row) -> bool:
    return (
        row.status == "completed"
        and row.completed_at is not None
        and row.completed_at <= row.due_at
    )


def hand_counts(rows, as_of, include_in_flight: bool) -> dict[str, int]:
    """Independent re-derivation of the three buckets, written as a plain loop."""
    on_time = timeout = skipped = in_flight = 0
    for row in rows:
        if row.deleted_at is not None:
            continue
        if row.status in ("cancelled", "not_applicable"):
            continue
        due = row.due_at <= as_of
        if not due:
            if row.status in ("pending", "in_progress"):
                in_flight += 1
            continue
        if _is_on_time(row):
            on_time += 1
        elif row.status == "skipped":
            skipped += 1
        else:
            timeout += 1
    denominator = on_time + timeout + skipped + (in_flight if include_in_flight else 0)
    return {
        "denominator": denominator,
        "on_time": on_time,
        "timeout": timeout,
        "skipped": skipped,
        "in_flight": in_flight,
    }


def hand_rate(value: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(value / denominator, 4)


@pytest.fixture(scope="module")
def rows():
    return load_fixture("ac1-rates.json")


def test_fixture_shape(rows):
    """The fixture really is the 12 / 5 / 2 / 1 set the hand calculation assumes."""
    assert len(rows) == 20
    statuses = [row.status for row in rows]
    assert statuses.count(ON_TIME) == 17
    assert statuses.count("skipped") == 2
    assert statuses.count("in_progress") == 1


def test_rates_match_hand_calculation_default_denominator(rows):
    """19 到期待办：12 按时 / 5 超时 / 2 跳过 → 0.6316 / 0.2632 / 0.1053."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    expected = hand_counts(rows, AS_OF, include_in_flight=False)
    assert metrics.due_todo_count == expected["denominator"] == 19
    assert metrics.on_time_count == expected["on_time"] == 12
    assert metrics.timeout_count == expected["timeout"] == 5
    assert metrics.skipped_count == expected["skipped"] == 2
    assert metrics.execution_rate == hand_rate(12, 19) == 0.6316
    assert metrics.timeout_rate == hand_rate(5, 19) == 0.2632
    assert metrics.skip_rate == hand_rate(2, 19) == 0.1053


def test_rates_match_hand_calculation_with_in_flight(rows):
    """20 到期待办（含 1 条进行中）：12/20、5/20、2/20 → 0.6 / 0.25 / 0.1."""
    metrics = compute_metrics(rows, as_of=AS_OF, include_in_flight=True)
    expected = hand_counts(rows, AS_OF, include_in_flight=True)
    assert metrics.due_todo_count == expected["denominator"] == 20
    assert metrics.in_flight_count == expected["in_flight"] == 1
    assert metrics.execution_rate == hand_rate(12, 20) == 0.6
    assert metrics.timeout_rate == hand_rate(5, 20) == 0.25
    assert metrics.skip_rate == hand_rate(2, 20) == 0.1


def test_rates_sum_to_one_when_no_in_flight(rows):
    """执行率 + 超时率 + 跳过率 ≈ 1：三率必须落在同一个分母上。

    三个比率各自四舍五入到 4 位，求和会有 ±0.0002 的舍入残差（0.6316 +
    0.2632 + 0.1053 = 1.0001），所以这里断言的是未舍入的计数之比恰好为 1，
    再单独确认舍入后的和落在容差内。
    """
    metrics = compute_metrics(rows, as_of=AS_OF)
    counted = metrics.on_time_count + metrics.timeout_count + metrics.skipped_count
    assert counted == metrics.due_todo_count
    total = metrics.execution_rate + metrics.timeout_rate + metrics.skip_rate
    assert abs(total - 1.0) <= 0.0002


def test_average_step_hours_matches_hand_calculation(rows):
    """手工：只有「已完成」的行有工时，12×1800s + 5×3600s = 39600s，/17 = 2329.41s = 0.6471h.

    分母与比率分母（19 条到期待办）不同是刻意的：跳过与进行中的待办没有已发生工时，
    把它们算进平均会把每个步骤的耗时摊薄。这里两侧都写死，任何一侧改动都会失败。
    """
    metrics = compute_metrics(rows, as_of=AS_OF)

    # hand side: filter the fixture ourselves, do not reuse the engine's helpers
    finished = [row for row in rows if row.status == "completed" and row.completed_at is not None]
    assert len(finished) == 17
    short = [row for row in finished if row.work_seconds == 1800]
    long = [row for row in finished if row.work_seconds == 3600]
    assert (len(short), len(long)) == (12, 5)
    hand_seconds = 12 * 1800 + 5 * 3600
    assert hand_seconds == 39600
    assert sum(row.work_seconds for row in finished) == hand_seconds

    hand_hours = hand_seconds / 17 / 3600.0
    assert round(hand_seconds / 17, 2) == 2329.41
    assert metrics.avg_step_hours == round(hand_hours, 4) == 0.6471

    # the two denominators really are different objects, and the rate one is bigger
    assert metrics.due_todo_count == 19
    assert metrics.avg_step_hours != round(hand_seconds / metrics.due_todo_count / 3600.0, 4)
    assert round(hand_seconds / metrics.due_todo_count / 3600.0, 4) == 0.5789


def test_average_step_hours_excludes_skipped_and_in_flight_rows(rows):
    """把跳过/进行中的 0 工时行混进分母会把均值拉低，实现必须排除它们。"""
    metrics = compute_metrics(rows, as_of=AS_OF)
    every_row = sum(row.work_seconds for row in rows) / len(rows) / 3600.0
    assert round(every_row, 4) == 0.5500
    assert metrics.avg_step_hours == 0.6471
    assert metrics.avg_step_hours > round(every_row, 4)


def test_counter_example_counting_late_as_done_inflates_execution_rate(rows):
    """反例：把超时完成也算作按时，执行率会从 0.6316 虚高到 0.8947。"""
    metrics = compute_metrics(rows, as_of=AS_OF)
    all_completed = sum(1 for row in rows if row.status == ON_TIME and row.due_at <= AS_OF)
    naive_rate = round(all_completed / metrics.due_todo_count, 4)
    assert naive_rate == 0.8947
    assert naive_rate > metrics.execution_rate
    assert metrics.execution_rate == 0.6316


def test_all_on_time_is_one(rows):
    """边界：全部按时完成 → 执行率 1.0、超时率 0.0."""
    only_on_time = [row for row in rows if _is_on_time(row)]
    metrics = compute_metrics(only_on_time, as_of=AS_OF)
    assert metrics.due_todo_count == 12
    assert metrics.execution_rate == 1.0
    assert metrics.timeout_rate == 0.0
    assert metrics.skip_rate == 0.0


def test_all_late_is_zero_execution_and_one_timeout(rows):
    """边界：全部超时 → 执行率 0.0 且超时率 1.0."""
    only_late = [row for row in rows if row.status == ON_TIME and not _is_on_time(row)]
    metrics = compute_metrics(only_late, as_of=AS_OF)
    assert metrics.due_todo_count == 5
    assert metrics.execution_rate == 0.0
    assert metrics.timeout_rate == 1.0


def test_zero_denominator_yields_null_not_zero():
    """边界：分母为 0 → 三率与均值均为 None（面板显示 "--"），不是 0.0."""
    metrics = compute_metrics([], as_of=AS_OF)
    assert metrics.due_todo_count == 0
    assert metrics.execution_rate is None
    assert metrics.timeout_rate is None
    assert metrics.skip_rate is None
    assert metrics.avg_step_hours is None
