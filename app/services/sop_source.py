"""Interface stub for the S3-SOP work order (integration point).

The dashboard must work before the SOP engine ships. ``SopSource`` is the seam:
``SqlSopSource`` reads the mirrored tables (production), while
``StubSopSource`` serves an in-memory fixture so this order is testable and
demoable alone. Swapping is a one line change in ``app.api.deps``.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Protocol

from sqlalchemy.orm import Session

from app.metrics.engine import TodoRow
from app.services.sop_execution import load_rows


class SopSource(Protocol):
    """Everything this service needs from the SOP work order."""

    name: str

    def fetch_todos(
        self,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        window_start: datetime,
        window_end: datetime,
        template: str | None = None,
    ) -> list[TodoRow]: ...


class SqlSopSource:
    """Production source: the read-only mirror of the SOP tables."""

    name = "sql-mirror"

    def __init__(self, session: Session) -> None:
        self._session = session

    def fetch_todos(
        self,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        window_start: datetime,
        window_end: datetime,
        template: str | None = None,
    ) -> list[TodoRow]:
        return load_rows(
            self._session,
            org_id=org_id,
            site_id=site_id,
            window_start=window_start,
            window_end=window_end,
            template=template,
        )


class StubSopSource:
    """Stub source: a fixed list of rows, filtered in Python.

    Used by the fixtures / demo mode so the panel can be exercised while the SOP
    engine is still being built. The filtering mirrors the SQL source exactly:
    same scope, same window, same optional template code.
    """

    name = "stub-fixture"

    def __init__(self, rows: list[TodoRow]) -> None:
        self._rows = list(rows)

    def fetch_todos(
        self,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        window_start: datetime,
        window_end: datetime,
        template: str | None = None,
    ) -> list[TodoRow]:
        return [
            row
            for row in self._rows
            if row.org_id == org_id
            and row.site_id == site_id
            and window_start <= row.due_at < window_end
            and (template is None or row.template_code == template)
        ]
