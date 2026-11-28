"""Runtime settings. Every secret is read from the environment only."""
from __future__ import annotations

import hashlib
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

#: Algorithms accepted when an SSO public key is configured.
ASYMMETRIC_ALGORITHMS: tuple[str, ...] = ("RS256", "ES256")
#: Symmetric algorithm, local demo and test suite only.
SYMMETRIC_ALGORITHMS: tuple[str, ...] = ("HS256",)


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
    auth_public_key: str = ""
    auth_public_key_previous: str = ""
    auth_secret: str = ""
    auth_max_age_seconds: int = 3600
    cache_key_salt: str = ""
    report_timezone: str = "Asia/Shanghai"
    trend_weeks: int = 12
    timeout_top_n: int = 5
    allow_as_of_override: bool = True

    def verification_material(self) -> list[tuple[tuple[str, ...], str]]:
        """``(allowed_algorithms, key)`` pairs used to verify bearer tokens.

        Production configures ``SOPDASH_AUTH_PUBLIC_KEY``: the SSO signs with a
        private key that never reaches this service, so a copy of this process'
        environment cannot mint a token. ``SOPDASH_AUTH_PUBLIC_KEY_PREVIOUS`` is
        the rotation overlap -- a token signed by the outgoing key keeps verifying
        until that key is retired, and only the public half is ever deployed.

        The symmetric ``SOPDASH_AUTH_SECRET`` stays for the local demo and the test
        suite. Once a public key is configured the symmetric path is dropped
        entirely instead of being tried as a fallback: accepting HS256 while an
        RSA public key is deployed is the algorithm-confusion bug, where a token
        forged with the (public) key material would verify.
        """
        material: list[tuple[tuple[str, ...], str]] = []
        for pem in (self.auth_public_key, self.auth_public_key_previous):
            if pem:
                material.append((ASYMMETRIC_ALGORITHMS, pem))
        if material:
            return material
        return [(SYMMETRIC_ALGORITHMS, self.require_auth_secret())]

    def require_cache_key_salt(self) -> str:
        """Salt that keys the cache digest; never a literal in code.

        When ``SOPDASH_CACHE_KEY_SALT`` is unset the salt is *derived* from the auth
        secret with a domain separator (SHA-256 over a fixed label plus the secret),
        not used verbatim: reusing one key for two purposes (token signing and cache
        keying) is exactly the kind of reuse a cache-key leak would turn into a
        token-forgery problem. A dedicated value is still preferred so rotating the
        token secret does not invalidate every cache entry.
        """
        if self.cache_key_salt:
            return self.cache_key_salt
        if not self.auth_secret:
            raise RuntimeError(
                "neither SOPDASH_CACHE_KEY_SALT nor SOPDASH_AUTH_SECRET is set;"
                " the cache key salt must come from the environment"
            )
        return hashlib.sha256(b"sopdash:cache-key-v1:" + self.auth_secret.encode("utf-8")).hexdigest()

    def require_auth_secret(self) -> str:
        """Return the symmetric signing secret or fail loudly when absent."""
        if not self.auth_secret:
            raise RuntimeError(
                "SOPDASH_AUTH_SECRET is not set; it must come from the environment"
            )
        return self.auth_secret


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
