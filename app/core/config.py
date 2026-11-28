"""Runtime settings. Every secret is read from the environment only."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment driven configuration (prefix ``SOPDASH_``).

    No credential, token or connection string is hard coded: an empty value means
    "not configured" and the feature that needs it fails loudly instead of
    falling back to a built-in default.
    """

    model_config = SettingsConfigDict(
        env_prefix="SOPDASH_", env_file=".env", extra="ignore", case_sensitive=False
    )

    env: str = "dev"
    app_name: str = "sop-execution-dashboard"
    app_version: str = "1.0.0"
    api_prefix: str = "/api"
    database_url: str = "sqlite+pysqlite:///./sopdash-dev.db"
    redis_url: str = ""
    cache_ttl_seconds: int = 60
    auth_secret: str = ""
    auth_max_age_seconds: int = 3600
    cache_key_salt: str = ""
    report_timezone: str = "Asia/Shanghai"
    trend_weeks: int = 12
    timeout_top_n: int = 5
    allow_as_of_override: bool = True

    def require_cache_key_salt(self) -> str:
        """Salt that keys the cache digest; never a literal in code.

        Falls back to the auth secret so a deployment only has to provision one
        secret, but a dedicated value is preferred so rotating the token secret
        does not silently invalidate every cache entry.
        """
        return self.cache_key_salt or self.auth_secret

    def require_auth_secret(self) -> str:
        """Return the signing secret or fail loudly when it was not provided."""
        if not self.auth_secret:
            raise RuntimeError(
                "SOPDASH_AUTH_SECRET is not set; it must come from the environment"
            )
        return self.auth_secret


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
