"""Request-scoped dependencies: settings, DB session, cache, SOP source."""
from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.cache.backend import CacheBackend
from app.core.config import Settings, get_settings
from app.services.sop_source import SopSource, SqlSopSource


def get_db(request: Request) -> Iterator[Session]:
    """One session per request, closed afterwards (read-only usage)."""
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


def get_cache(request: Request) -> CacheBackend:
    return request.app.state.cache


def get_sop_source(request: Request, session: Session = Depends(get_db)) -> SopSource:
    """The SOP source seam; a stub registered on app.state takes precedence."""
    stub = getattr(request.app.state, "stub_source", None)
    if stub is not None:
        return stub
    return SqlSopSource(session)


def get_runtime_settings() -> Settings:
    return get_settings()
