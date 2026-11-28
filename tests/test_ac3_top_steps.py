"""AC3: 超时最多的 5 个步骤排序正确。

The fixture holds seven steps whose timeout counts are 9, 9, 7, 7, 7, 3, 1. The
expected list is written out literally below, including the tie order, so a
change to the sort key (for example dropping the template code) turns the test
red instead of silently reshuffling the panel.
"""
from __future__ import annotations

import pytest

from app.metrics.engine import compute_metrics, timeout_top_steps
from app.services.fixture_loader import load_fixture

AS_OF = __import__("datetime").datetime(2026, 11, 1, 0, 0, 0)

EXPECTED_TOP5 = [
    ("TPL-ONBOARD", "资质核验", 9),
    ("TPL-RENEW", "续约回访", 9),
    ("TPL-ONBOARD", "合同签署", 7),
    ("TPL-RENEW", "费用结算", 7),
    ("TPL-VISIT", "到访接待", 7),
]


@pytest.fixture(scope="module")
def rows():
    return load_fixture("ac3-top-steps.json")


def test_fixture_timeout_counts(rows):
    """固定集确实是 9/9/7/7/7/3/1 共 43 条超时."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    assert metrics.timeout_count == 43
    counts = {}
    for row in rows:
        if row.due_at <= AS_OF and not (
            row.status == "completed" and row.completed_at is not None and row.completed_at <= row.due_at
        ):
            key = (row.template_code, row.step_name)
            counts[key] = counts.get(key, 0) + 1
    assert sorted(counts.values(), reverse=True) == [9, 9, 7, 7, 7, 3, 1]


def test_top5_order_is_exact(rows):
    """top5 逐项相等：次数降序，同次数按模板编码、再按步骤名升序."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    actual = [
        (item.template_code, item.step_name, item.timeout_count)
        for item in metrics.timeout_top_steps
    ]
    assert actual == EXPECTED_TOP5


def test_top5_returns_exactly_five_items(rows):
    """固定集有 7 个步骤，只返回 5 条."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    assert len(metrics.timeout_top_steps) == 5


def test_payload_keys(rows):
    """返回字段含模板、步骤名、超时次数（面板与导出都按这三个键取）."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    payload = metrics.timeout_top_steps[0].as_dict()
    assert {"template_code", "template_name", "step_name", "timeout_count"} <= set(payload)
    assert payload["timeout_count"] == 9
    assert payload["template_name"] == "会员入驻 SOP"


def test_ties_are_stable_across_repeated_calls(rows):
    """同次数顺序稳定：连续算 3 次结果完全一致（复盘会才能引用）."""
    runs = [
        [item.as_dict() for item in compute_metrics(rows, as_of=AS_OF).timeout_top_steps]
        for _ in range(3)
    ]
    assert runs[0] == runs[1] == runs[2]
    assert [item["step_name"] for item in runs[0]] == [row[1] for row in EXPECTED_TOP5]


def test_counter_example_single_key_sort_is_unstable(rows):
    """反例：只按次数排序时，并列项保持插入顺序，与正确结果第 4、5 位不同."""
    metrics = compute_metrics(rows, as_of=AS_OF)
    counts = {}
    for row in rows:
        if row.due_at <= AS_OF and not (
            row.status == "completed" and row.completed_at is not None and row.completed_at <= row.due_at
        ):
            key = (row.template_code, row.step_name)
            counts[key] = counts.get(key, 0) + 1
    insertion_order = sorted(counts.items(), key=lambda item: -item[1])[:5]
    naive = [(code, name) for (code, name), _count in insertion_order]
    correct = [(item.template_code, item.step_name) for item in metrics.timeout_top_steps]
    assert naive != correct
    assert naive[3] != correct[3]


def test_fewer_than_five_steps_returns_actual_count(rows):
    """不足 5 个步骤时返回实际条数（这里只剩 2 个模板的 3 个步骤）."""
    subset = [row for row in rows if row.template_code in ("TPL-VISIT", "TPL-EVENT")]
    metrics = compute_metrics(subset, as_of=AS_OF)
    assert len(metrics.timeout_top_steps) == 3
    assert [item.timeout_count for item in metrics.timeout_top_steps] == [7, 3, 1]


def test_top_n_parameter_is_respected(rows):
    """top_n 可配（默认 5），传 3 时返回 3 条."""
    metrics = compute_metrics(rows, as_of=AS_OF, top_n=3)
    assert len(metrics.timeout_top_steps) == 3
    assert [item.timeout_count for item in metrics.timeout_top_steps] == [9, 9, 7]
