"""Fixtures shared by the test suite: settings, app client, signed tokens."""
from __future__ import annotations

import pytest

from app.core.config import Settings
from helpers import build_client, make_token


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Per-test settings: temp SQLite file, in-memory cache, known secret."""
    return Settings(
        env="test",
        database_url=f"sqlite+pysqlite:///{tmp_path / 'test.db'}",
        redis_url="",
        cache_ttl_seconds=60,
        auth_secret="test-secret-not-a-real-credential",
        report_timezone="Asia/Shanghai",
    )


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token()}"}


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(role='admin')}"}


@pytest.fixture
def client(settings: Settings):
    return build_client(settings)
