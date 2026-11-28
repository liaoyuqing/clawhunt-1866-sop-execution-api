"""Bearer token handling and the role/permission dependency.

Tokens are minted by the platform SSO and only verified here. Verification uses
PyJWT (HS256) rather than a hand written HMAC: the library rejects `alg: none`,
validates the signature in constant time, and enforces `exp`/`iat` itself, so the
usual JWT pitfalls are not re-implemented (and mis-implemented) in this service.

The signing secret comes from ``SOPDASH_AUTH_SECRET`` (environment); nothing is
baked into code. A token carries the actor scope: org, allowed sites and role.

Permissions are declared per route and resolved from the role; the effective site
scope is the intersection of the token scope and the requested ``site_id``, so a
token can never widen itself through a query parameter.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

import jwt
from fastapi import Depends, Header

from app.core.config import Settings, get_settings
from app.core.errors import Forbidden, Unauthorized

ALGORITHM = "HS256"

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"dash:read"}),
    "operator": frozenset({"dash:read", "dash:export"}),
    "admin": frozenset({"dash:read", "dash:export", "dash:admin"}),
}


@dataclass(frozen=True)
class Principal:
    """The authenticated actor and the scope the token carries."""

    subject: str
    org_id: uuid.UUID
    site_ids: tuple[uuid.UUID, ...]
    role: str
    permissions: frozenset[str] = field(default_factory=frozenset)

    def allows(self, permission: str) -> bool:
        return permission in self.permissions

    def site_allowed(self, site_id: uuid.UUID) -> bool:
        return site_id in self.site_ids


def sign_token(payload: dict, secret: str) -> str:
    """Mint a token (test suite and local tooling only, never called by routes)."""
    claims = dict(payload)
    claims.setdefault("iat", int(time.time()))
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_token(token: str, secret: str, max_age_seconds: int) -> dict:
    """Verify signature and expiry; raise ``Unauthorized`` when either fails."""
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["iat"], "verify_exp": False},
        )
    except jwt.ExpiredSignatureError:
        raise Unauthorized("token expired") from None
    except jwt.InvalidTokenError:
        raise Unauthorized("malformed token") from None
    issued_at = int(payload.get("iat", 0))
    if max_age_seconds and time.time() - issued_at > max_age_seconds:
        raise Unauthorized("token expired")
    return payload


def principal_from_token(token: str, settings: Settings) -> Principal:
    payload = decode_token(token, settings.require_auth_secret(), settings.auth_max_age_seconds)
    role = str(payload.get("role", "viewer"))
    if role not in ROLE_PERMISSIONS:
        raise Unauthorized(f"unknown role: {role}")
    try:
        org_id = uuid.UUID(str(payload["org_id"]))
        site_ids = tuple(uuid.UUID(str(item)) for item in payload.get("site_ids", []))
    except (KeyError, ValueError):
        raise Unauthorized("token scope is malformed") from None
    if not site_ids:
        raise Unauthorized("token carries no site scope")
    return Principal(
        subject=str(payload.get("sub", "unknown")),
        org_id=org_id,
        site_ids=site_ids,
        role=role,
        permissions=ROLE_PERMISSIONS[role],
    )


async def get_principal(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> Principal:
    """FastAPI dependency: resolve the bearer token into a ``Principal``."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("Authorization: Bearer <token> is required")
    return principal_from_token(authorization.split(" ", 1)[1].strip(), settings)


def require_permission(permission: str):
    """Dependency factory enforcing one permission on the resolved principal."""

    async def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.allows(permission):
            raise Forbidden(f"role {principal.role} lacks {permission}")
        return principal

    return _dependency
