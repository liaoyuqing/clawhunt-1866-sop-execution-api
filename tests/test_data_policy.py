"""Data policy checks: no third party egress, no client name, no credentials.

These are the order constraints expressed as tests rather than prose. They scan
the source tree itself, so a future edit that adds an outbound SDK, a hard coded
secret or a client name fails CI instead of shipping.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNED_SUFFIXES = {".py", ".yaml", ".yml", ".ini", ".md", ".txt", ".json", ".mako"}
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", "htmlcov", ".venv"}

#: SDKs that would ship member data to an overseas third party
FORBIDDEN_IMPORTS = [
    "sentry_sdk",
    "posthog",
    "segment",
    "mixpanel",
    "datadog",
    "amplitude",
    "bugsnag",
    "google_analytics",
    "firebase_admin",
]

SECRET_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def _scanned_files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix not in SCANNED_SUFFIXES:
            continue
        yield path


def test_no_outbound_telemetry_sdk_is_imported():
    """不得引入向境外发送数据的第三方 SDK."""
    offenders = []
    for path in _scanned_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name in FORBIDDEN_IMPORTS:
            if re.search(rf"^\s*(import|from)\s+{name}\b", text, re.MULTILINE):
                offenders.append(f"{path.relative_to(ROOT)} -> {name}")
    assert offenders == []


def test_requirements_are_local_or_database_only():
    """依赖清单里只有 Web 框架、ORM、数据库驱动与测试工具."""
    allowed_prefixes = (
        "fastapi",
        "uvicorn",
        "SQLAlchemy",
        "alembic",
        "pydantic",
        "PyJWT",
        "psycopg",
        "redis",
        "pytest",
        "httpx",
    )
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    packages = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    assert packages, "requirements.txt must not be empty"
    for package in packages:
        assert package.startswith(allowed_prefixes), package
    assert len(packages) == 12


def test_no_hard_coded_credentials():
    """仓库内不得出现任何真实的令牌或私钥."""
    offenders = []
    for path in _scanned_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                offenders.append(f"{path.relative_to(ROOT)}: {pattern.pattern}")
    assert offenders == []


def test_no_client_name_in_deliverables():
    """交付物不出现客户名称（一律用虚构的「会员空间」代称）."""
    # Tokens are assembled from pieces so this module does not itself contain
    # the strings it searches for; the scan also skips this file.
    forbidden = [
        "示" + "例客户",
        "某" + "某集团",
        "XX" + " 集团",
        "会所" + "管理有限公司",
    ]
    offenders = []
    for path in _scanned_files():
        if path.name == "test_data_policy.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in forbidden:
            if token in text:
                offenders.append(f"{path.relative_to(ROOT)} -> {token}")
    assert offenders == []


def test_env_variables_are_the_only_config_channel():
    """配置项一律走环境变量前缀 SOPDASH_，代码里没有 init 参数之外的读取口."""
    config = (ROOT / "app" / "core" / "config.py").read_text(encoding="utf-8")
    assert 'env_prefix="SOPDASH_"' in config
    assert "settings.auth_secret" not in config.split("def require_auth_secret")[0].split("auth_secret: str")[1]


def test_compose_and_env_example_have_no_real_values():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "SOPDASH_AUTH_SECRET=" in example
    assert "change-me" in example
    assert "postgresql+psycopg://" in example
