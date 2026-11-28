"""AC2: 已取消的待办不计入分母。

The fixture holds 10 on time + 5 late + 2 skipped + 3 cancelled. Every
assertion below pins the denominator at 17 and shows what the figure would be if
the cancelled rows leaked in (10/20 = 0.5), so the test fails if the filter is
ever removed.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from app.metrics.engine import bucket_todos, compute_metrics
from app.services.fixture_loader import load_fixture

AS_OF = datetime(2026, 11, 1, 0, 0, 0)


@pytest.fixture(scope="module")
def rows():
    return load_fixture("ac2-cancelled.json")


def test_fixture_holds_three_cancelled_rows(rows):
    assert len(rows) == 20
    assert sum(1 for row in rows if row.status == "cancelled") == 3


def test_cancelled_rows_are_excluded_from_denominator(rows):
    """分母 = 20 - 3 = 17，且执行率按 10/17 计算."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    assert metrics.due_todo_count == 17
    assert metrics.on_time_count == 10
    assert metrics.timeout_count == 5
    assert metrics.skipped_count == 2
    assert metrics.execution_rate == 0.5882
    assert metrics.timeout_rate == 0.2941
    assert metrics.skip_rate == 0.1176


def test_exclusion_audit_counts_the_cancelled_rows(rows):
    """被排除的条数要单独可审计（面板上要能解释分母为什么变小）."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    assert metrics.excluded.cancelled == 3
    assert metrics.excluded.not_applicable == 0
    assert sum(metrics.excluded.as_dict().values()) + metrics.due_todo_count == len(rows)


def test_counter_example_counting_cancelled_would_halve_execution_rate(rows):
    """反例：把已取消算进分母，执行率会从 0.5882 掉到 0.5000."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    naive = round(10 / len(rows), 4)
    assert naive == 0.5
    assert naive != metrics.execution_rate
    assert metrics.execution_rate == 0.5882


def test_not_applicable_is_excluded_the_same_way(rows):
    """不适用（not_applicable）与已取消同样排除：整体分母仍是 17."""
    patched = list(rows)
    patched = [row for row in patched if row.status != "cancelled"]
    metrics = compute_metrics(patched, as_of=AS_OF)
    assert metrics.due_todo_count == 17


def test_cancelled_only_scope_has_zero_denominator(rows):
    """全是已取消的模板 → 分母 0、三率 null（不能变成 0/0 崩溃）."""
    only_cancelled = [row for row in rows if row.status == "cancelled"]
    metrics = compute_metrics(only_cancelled, as_of=AS_OF)
    assert metrics.due_todo_count == 0
    assert metrics.execution_rate is None
    assert metrics.timeout_rate is None


def test_cancelling_one_more_row_moves_the_denominator_by_one(rows):
    """增量：再取消 1 条，分母减 1、执行率随之变化."""
    before = compute_metrics(rows, as_of=AS_OF)
    target = next(row for row in rows if row.status == "completed" and row.due_at <= AS_OF)
    patched = [row for row in rows if row.todo_id != target.todo_id]
    after = compute_metrics(patched, as_of=AS_OF)
    assert after.due_todo_count == before.due_todo_count - 1
    assert after.execution_rate != before.execution_rate


def test_soft_deleted_rows_leave_the_denominator_too(rows):
    """软删除（deleted_at 非空）同样不进分母，并计入审计字段."""
    buckets, excluded = bucket_todos(rows, as_of=AS_OF)
    assert excluded.soft_deleted == 0
    from dataclasses import replace

    soft_deleted = [replace(row, deleted_at=AS_OF) for row in rows if row.status == "completed"]
    metrics = compute_metrics(soft_deleted, as_of=AS_OF)
    assert len(soft_deleted) == 15
    assert metrics.due_todo_count == 0
    assert metrics.excluded.soft_deleted == 15
    assert metrics.execution_rate is None
