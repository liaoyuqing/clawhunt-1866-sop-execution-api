"""Unified response envelope shared by every endpoint of this service."""
from __future__ import annotations

import uuid
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

REQUEST_ID_HEADER = "X-Request-Id"


def new_request_id() -> str:
    return uuid.uuid4().hex


def envelope_ok(data: Any, meta: dict[str, Any] | None = None, request_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "success": True,
        "code": "OK",
        "message": "",
        "data": data,
        "meta": dict(meta or {}),
    }
    body["meta"].setdefault("request_id", request_id or new_request_id())
    return body


def envelope_error(
    code: str,
    message: str,
    meta: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "success": False,
        "code": code,
        "message": message,
        "data": None,
        "meta": dict(meta or {}),
    }
    body["meta"].setdefault("request_id", request_id or new_request_id())
    return body


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Echo or mint a request id so every envelope carries one."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get(REQUEST_ID_HEADER) or new_request_id()
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
