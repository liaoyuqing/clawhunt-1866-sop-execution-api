"""Typed application errors carried through the unified response envelope."""
from __future__ import annotations


class ApiError(Exception):
    """An error that is safe to render to the caller."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ValidationFailed(ApiError):
    def __init__(self, message: str) -> None:
        super().__init__("VALIDATION_FAILED", message, 422)


class Unauthorized(ApiError):
    def __init__(self, message: str = "missing or invalid credentials") -> None:
        super().__init__("UNAUTHORIZED", message, 401)


class Forbidden(ApiError):
    def __init__(self, message: str = "actor is not allowed to read this scope") -> None:
        super().__init__("FORBIDDEN", message, 403)


class NotFound(ApiError):
    def __init__(self, message: str = "resource not found") -> None:
        super().__init__("NOT_FOUND", message, 404)
