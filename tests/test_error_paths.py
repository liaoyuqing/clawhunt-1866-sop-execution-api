"""Error envelopes, DEBUG regexes, and a few robustness cases.

Every failure the panel can hit has a documented code and a stable HTTP status;
this module pins them so a refactor cannot silently change the contract the
workbench front end codes against.
"""
from __future__ import annotations

import uuid

import pytest

from app.core.config import Settings
from app.core.errors import ApiError, Forbidden, NotFound, Unauthorized, ValidationFailed
from helpers import SITE_A, build_client, make_token


def test_api_error_carries_code_and_status():
    error = ApiError("SOME_CODE", "boom", 418)
    assert error.code == "SOME_CODE"
    assert error.status_code == 418
    assert isinstance(error, Exception)


@pytest.mark.parametrize(
    "factory,status,code",
    [
        (ValidationFailed, 422, "VALIDATION_FAILED"),
        (Unauthorized, 401, "UNAUTHORIZED"),
        (Forbidden, 403, "FORBIDDEN"),
        (NotFound, 404, "NOT_FOUND"),
    ],
)
def test_error_subclasses_keep_status(factory, status, code):
    error = factory("detail")
    assert error.status_code == status
    assert error.code == code
    assert error.message == "detail"


def test_bad_site_uuid_is_422(settings: Settings, admin_headers):
    client = build_client(settings)
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": "not-a-uuid"},
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert response.json()["message"] == "site_id is not a valid UUID"


def test_blank_template_is_ignored(settings: Settings, admin_headers):
    from datetime import datetime

    client = build_client(settings, "ac1-rates.json")
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A), "period": "2026-10", "template": "   "},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["template"] is None


def test_bad_as_of_is_422(settings: Settings, admin_headers):
    client = build_client(settings, "ac1-rates.json")
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A), "period": "2026-10", "as_of": "yesterday"},
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert response.json()["message"] == "as_of must be ISO 8601"


def test_unknown_route_is_a_404_envelope(settings: Settings):
    client = build_client(settings)
    response = client.get("/api/dash/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "NOT_FOUND"


def test_request_id_header_is_echoed(settings: Settings):
    client = build_client(settings)
    response = client.get("/healthz", headers={"X-Request-Id": "abc123"})
    assert response.headers["X-Request-Id"] == "abc123"
    assert response.json()["meta"]["request_id"] == "abc123"


def test_token_without_site_scope_is_rejected(settings: Settings):
    client = build_client(settings)
    token = make_token(sites=())
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json()["message"] == "token carries no site scope"


def test_malformed_authorization_header_is_401(settings: Settings):
    client = build_client(settings)
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A)},
        headers={"Authorization": "Token abc"},
    )
    assert response.status_code == 401


def test_token_with_unknown_role_is_401(settings: Settings):
    client = build_client(settings)
    token = make_token(role="superuser")
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert "unknown role" in response.json()["message"]


def test_token_with_broken_org_is_401(settings: Settings):
    client = build_client(settings)
    from app.core.security import sign_token

    token = sign_token(
        {"sub": "x", "org_id": "not-a-uuid", "site_ids": [str(SITE_A)], "role": "operator", "iat": 0},
        "test-secret-not-a-real-credential",
    )
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


def test_missing_auth_secret_fails_loudly(tmp_path):
    """未配置签名密钥时不得回退到内置默认值，必须直接报错."""
    from app.core.config import Settings as SettingsClass

    settings = SettingsClass(env="test", database_url="sqlite+pysqlite:///:memory:", auth_secret="")
    with pytest.raises(RuntimeError) as excinfo:
        settings.require_auth_secret()
    assert "SOPDASH_AUTH_SECRET" in str(excinfo.value)


def test_settings_prefix_and_defaults():
    from app.core.config import Settings as SettingsClass

    settings = SettingsClass()
    assert settings.trend_weeks == 12
    assert settings.timeout_top_n == 5
    assert settings.api_prefix == "/api"
    assert settings.redis_url == ""


def test_unsigned_token_with_alg_none_is_rejected(settings: Settings):
    """alg=none 的伪造 token 必须被拒（PyJWT 保证，这里钉住行为）."""
    import base64
    import json
    import time

    from helpers import ORG_ID

    client = build_client(settings)
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=")
    claims = base64.urlsafe_b64encode(
        json.dumps(
            {
                "sub": "attacker",
                "org_id": str(ORG_ID),
                "site_ids": [str(SITE_A)],
                "role": "admin",
                "iat": int(time.time()),
            }
        ).encode()
    ).rstrip(b"=")
    forged = (header + b"." + claims + b".").decode()
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A)},
        headers={"Authorization": f"Bearer {forged}"},
    )
    assert response.status_code == 401


def test_token_signed_with_another_secret_is_rejected(settings: Settings):
    """同一份 claims 换密钥签名必须被拒，签名不是装饰."""
    import time

    from app.core.security import sign_token
    from helpers import ORG_ID

    client = build_client(settings)
    token = sign_token(
        {
            "sub": "x",
            "org_id": str(ORG_ID),
            "site_ids": [str(SITE_A)],
            "role": "admin",
            "iat": int(time.time()),
        },
        "some-other-secret",
    )
    response = client.get(
        "/api/dash/sop-execution",
        params={"site_id": str(SITE_A)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json()["message"] == "malformed token"
