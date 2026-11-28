"""Endpoint behaviour: envelope, permission, scope, cache, and the AC numbers.

The API tests replay the same fixture with the same ``as_of`` instant the metric
tests use, so the payload and the hand calculation are compared end to end over
HTTP. ``as_of`` needs the admin role, which is itself asserted below.
"""
from __future__ import annotations

import pytest

from app.core.config import Settings
from helpers import SITE_A, SITE_B, build_client, make_token

AS_OF = "2026-10-15T00:00:00"


@pytest.fixture
def ac1_client(settings: Settings):
    return build_client(settings, "ac1-rates.json")


@pytest.fixture
def ac2_client(settings: Settings):
    return build_client(settings, "ac2-cancelled.json")


@pytest.fixture
def ac3_client(settings: Settings):
    return build_client(settings, "ac3-top-steps.json")


def _get(client, headers, **params):
    query = {"site_id": str(SITE_A), "period": "2026-10", "as_of": AS_OF, **params}
    return client.get("/api/dash/sop-execution", params=query, headers=headers)


def test_ok_envelope_shape(ac1_client, admin_headers):
    response = _get(ac1_client, admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"success", "code", "message", "data", "meta"}
    assert body["success"] is True
    assert body["code"] == "OK"
    assert body["meta"]["request_id"]
    assert response.headers["X-Request-Id"] == body["meta"]["request_id"]


def test_rates_over_http_match_hand_calculation(ac1_client, admin_headers):
    """AC1 通过 HTTP 复算：20 条里 19 条到期 → 0.6316 / 0.2632 / 0.1053."""
    body = _get(ac1_client, admin_headers).json()["data"]
    assert body["due_todo_count"] == 19
    assert body["execution_rate"] == 0.6316
    assert body["timeout_rate"] == 0.2632
    assert body["skip_rate"] == 0.1053
    assert body["avg_step_hours"] == 0.6471


def test_in_flight_switch_changes_denominator(ac1_client, admin_headers):
    default = _get(ac1_client, admin_headers).json()["data"]
    with_flight = _get(ac1_client, admin_headers, include_in_flight="true").json()["data"]
    assert default["due_todo_count"] == 19
    assert default["in_flight_count"] == 1
    assert with_flight["due_todo_count"] == 20
    assert with_flight["execution_rate"] == 0.6


def test_cancelled_excluded_over_http(ac2_client, admin_headers):
    """AC2 通过 HTTP：分母 17，执行率 0.5882，排除审计里 cancelled == 3."""
    body = _get(ac2_client, admin_headers).json()["data"]
    assert body["due_todo_count"] == 17
    assert body["execution_rate"] == 0.5882
    assert body["excluded"]["cancelled"] == 3


def test_top5_over_http(ac3_client, admin_headers):
    """AC3 通过 HTTP：top5 逐项顺序与次数."""
    body = _get(ac3_client, admin_headers).json()["data"]
    steps = [
        (item["template_code"], item["step_name"], item["timeout_count"])
        for item in body["timeout_top_steps"]
    ]
    assert steps == [
        ("TPL-ONBOARD", "资质核验", 9),
        ("TPL-RENEW", "续约回访", 9),
        ("TPL-ONBOARD", "合同签署", 7),
        ("TPL-RENEW", "费用结算", 7),
        ("TPL-VISIT", "到访接待", 7),
    ]


def test_trend_has_twelve_weeks(ac1_client, admin_headers):
    body = _get(ac1_client, admin_headers).json()["data"]
    assert len(body["trend"]) == 12
    assert body["trend"][-1]["week"] == "2026-W42"
    assert all({"execution_rate", "timeout_rate"} <= set(point) for point in body["trend"])


def test_by_position_is_present_and_sorted(ac1_client, admin_headers):
    body = _get(ac1_client, admin_headers).json()["data"]
    codes = [item["position_code"] for item in body["by_position"]]
    assert codes == sorted(codes)
    assert {"POS-MEMBER", "POS-SALES", "POS-VENUE"} <= set(codes)
    member = next(item for item in body["by_position"] if item["position_code"] == "POS-MEMBER")
    assert member["due_todo_count"] == 12
    assert member["execution_rate"] == 1.0


def test_template_filter_narrows_the_scope(ac1_client, admin_headers):
    body = _get(ac1_client, admin_headers, template="TPL-VISIT").json()["data"]
    assert body["template"] == "TPL-VISIT"
    assert body["due_todo_count"] == 5
    assert body["timeout_rate"] == 1.0


def test_metric_codes_payload_is_complete(ac1_client, admin_headers):
    body = _get(ac1_client, admin_headers).json()["data"]
    codes = body["metric_codes"]
    assert codes["sop.execution_rate"] == 0.6316
    assert codes["sop.due_todo_count"] == 19
    # AC1 固定集里 5 条超时落在 4 个（模板, 步骤）组合上，所以这里返回 4 条；
    # “不足 5 条时返回实际条数” 的边界在 test_ac3_top_steps.py 里单独断言。
    assert len(codes["sop.timeout_top_steps"]) == 4
    assert codes["sop.avg_step_hours"] == 0.6471


def test_missing_token_is_401_envelope(ac1_client):
    response = _get(ac1_client, {})
    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "UNAUTHORIZED"
    assert body["data"] is None


def test_bad_signature_is_401(ac1_client):
    token = make_token()
    tampered = token[:-4] + ("aaaa" if not token.endswith("aaaa") else "bbbb")
    response = _get(ac1_client, {"Authorization": f"Bearer {tampered}"})
    assert response.status_code == 401


def test_expired_token_is_401(ac1_client):
    stale = make_token(issued_at=1_600_000_000)
    response = _get(ac1_client, {"Authorization": f"Bearer {stale}"})
    assert response.status_code == 401
    assert response.json()["message"] == "token expired"


def test_site_outside_scope_is_403(ac1_client):
    """越权：token 只带 SITE_A，请求 SITE_B 必须 403（URL 不能提权）."""
    headers = {"Authorization": f"Bearer {make_token(role='admin', sites=(SITE_A,))}"}
    response = ac1_client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_B), "period": "2026-10", "as_of": AS_OF},
        headers=headers,
    )
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_default_role_can_read(settings: Settings):
    """operator 可以读面板，只是不能用 as_of 回放."""
    client = build_client(settings, "ac1-rates.json")
    token = make_token(role="operator")
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A), "period": "2026-10"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    # 窗口已结束时评估时刻取窗口末日，进行中的待办到期后会转为超时
    assert response.json()["data"]["due_todo_count"] == 20


def test_viewer_cannot_use_as_of(ac1_client, auth_headers):
    """回放只能降级不能提权：非 admin 传 as_of 直接 403."""
    response = _get(ac1_client, auth_headers)
    assert response.status_code == 403
    assert response.json()["message"].startswith("as_of replay requires")


def test_missing_site_id_is_422(ac1_client, admin_headers):
    response = ac1_client.get("/api/dash/sop-execution", headers=admin_headers)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert "site_id" in body["message"]


def test_bad_period_is_422(ac1_client, admin_headers):
    response = _get(ac1_client, admin_headers, period="2026-13")
    assert response.status_code == 422


def test_second_call_is_served_from_cache(ac1_client, admin_headers):
    first = _get(ac1_client, admin_headers).json()["meta"]
    second = _get(ac1_client, admin_headers).json()["meta"]
    assert first["cached"] is False
    assert second["cached"] is True
    assert first["cache_key"] == second["cache_key"]


def test_cache_key_isolated_per_site_and_period(ac1_client, admin_headers):
    a = _get(ac1_client, admin_headers).json()["meta"]["cache_key"]
    b = _get(ac1_client, admin_headers, period="2026-11").json()["meta"]["cache_key"]
    c = ac1_client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_B), "period": "2026-10", "as_of": AS_OF},
        headers=admin_headers,
    ).json()["meta"]["cache_key"]
    d = _get(ac1_client, admin_headers, include_in_flight="true").json()["meta"]["cache_key"]
    assert len({a, b, c, d}) == 4


def test_metrics_catalogue_endpoint(ac1_client, auth_headers):
    response = ac1_client.get("/api/dash/metrics", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["meta"]["count"] >= 9
    codes = [item["code"] for item in body["data"]]
    assert "sop.execution_rate" in codes
    assert body["data"][0]["formula"]


def test_health_and_ready(ac1_client):
    assert ac1_client.get("/healthz").json()["data"]["status"] == "ok"
    ready = ac1_client.get("/readyz").json()["data"]
    assert ready["cache_backend"] == "memory"


def test_openapi_document_lists_the_endpoint(ac1_client):
    spec = ac1_client.get("/openapi.json").json()
    assert "/api/dash/sop-execution" in spec["paths"]
    params = [item["name"] for item in spec["paths"]["/api/dash/sop-execution"]["get"]["parameters"]]
    assert {"site_id", "period", "template"} <= set(params)
