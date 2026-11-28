"""Load a fixture JSON file into engine rows (demo mode and tests).

Keeping this next to the stub source means the fixture format is validated once:
the same loader feeds the running demo and the test suite, so a broken fixture
fails both.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from app.metrics.engine import TodoRow

FIXTURE_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "fixtures"


def _parse_ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def row_from_dict(raw: dict) -> TodoRow:
    """Convert one fixture record into a ``TodoRow`` (all fields required)."""
    return TodoRow(
        todo_id=uuid.UUID(raw["todo_id"]),
        instance_id=uuid.UUID(raw["instance_id"]),
        org_id=uuid.UUID(raw["org_id"]),
        site_id=uuid.UUID(raw["site_id"]),
        template_code=raw["template_code"],
        template_name=raw["template_name"],
        step_code=raw["step_code"],
        step_name=raw["step_name"],
        position_code=raw["position_code"],
        position_name=raw["position_name"],
        status=raw["status"],
        due_at=datetime.fromisoformat(raw["due_at"]),
        completed_at=_parse_ts(raw.get("completed_at")),
        work_seconds=int(raw.get("work_seconds", 0)),
        deleted_at=_parse_ts(raw.get("deleted_at")),
    )


def load_fixture(name: str) -> list[TodoRow]:
    """Read ``data/fixtures/<name>`` and return its rows."""
    path = FIXTURE_ROOT / name
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [row_from_dict(item) for item in payload]
