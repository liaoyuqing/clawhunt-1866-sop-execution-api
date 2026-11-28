"""Bearer token handling and the role/permission dependency.

Tokens are minted by the platform SSO and only verified here. The signing secret
comes from ``SOPDASH_AUTH_SECRET`` (environment); nothing is baked into code.
A token is ``base64url(json payload) . base64url(HMAC-SHA256)`` over the payload
with an expiry and the actor scope (org, allowed sites, role).

Permissions are declared per route and resolved from the role; the effective
site scope is the intersection of the token scope and the requested ``site_id``,
so a token can never widen itself through a query parameter.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass, field

from fastapi import Depends, Header

from app.core.config import Settings, get_settings
from app.core.errors import Forbidden, Unauthorized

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


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def sign_token(payload: dict, secret: str) -> str:
    """Mint a token (used by the test suite and local tooling, never by routes)."""
    body = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def decode_token(token: str, secret: str, max_age_seconds: int) -> dict:
    """Verify signature and expiry; raise ``Unauthorized`` when either fails."""
    try:
        body, signature = token.split(".", 1)
    except ValueError:
        raise Unauthorized("malformed token") from None
    expected = _b64encode(
        hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(expected, signature):
        raise Unauthorized("bad signature")
    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        raise Unauthorized("malformed payload") from None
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
