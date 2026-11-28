"""Shared test helpers.

Lives outside ``conftest.py`` so test modules can import it directly: pytest
puts this directory on ``sys.path`` (rootdir prepend mode), and importing
``tests.conftest`` would collide with unrelated packages named ``tests``.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import sign_token
from app.main import create_app
from app.services.fixture_loader import load_fixture
from app.services.sop_source import StubSopSource

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "data" / "fixtures"
SECRET = "test-secret-not-a-real-credential"


def _scope_from_fixture() -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    """Read the tenant / site ids straight out of the fixtures.

    Deriving them from the data (instead of repeating the literals) means the
    helpers can never drift from the fixtures the assertions are computed on.
    ``SITE_A`` is the site every acceptance fixture is written for; ``SITE_B`` is
    the second site of the demo set and exists so scope isolation can be tested.
    """
    ac1 = json.loads((FIXTURE_DIR / "ac1-rates.json").read_text(encoding="utf-8"))
    demo = json.loads((FIXTURE_DIR / "demo-two-sites.json").read_text(encoding="utf-8"))
    org = uuid.UUID(ac1[0]["org_id"])
    site_a = uuid.UUID(ac1[0]["site_id"])
    assert all(uuid.UUID(row["org_id"]) == org for row in ac1)
    assert all(uuid.UUID(row["site_id"]) == site_a for row in ac1)
    others = {uuid.UUID(row["site_id"]) for row in demo} - {site_a}
    assert len(others) == 1
    site_b = others.pop()
    return org, {"a": site_a, "b": site_b}


ORG_ID, _SITES = _scope_from_fixture()
SITE_A = _SITES["a"]
SITE_B = _SITES["b"]


def make_token(
    *,
    role: str = "operator",
    org_id: uuid.UUID = ORG_ID,
    sites: tuple[uuid.UUID, ...] = (SITE_A, SITE_B),
    issued_at: int | None = None,
    subject: str = "test-actor",
) -> str:
    """Mint a signed token with the given scope."""
    payload = {
        "sub": subject,
        "org_id": str(org_id),
        "site_ids": [str(site) for site in sites],
        "role": role,
        "iat": issued_at if issued_at is not None else int(time.time()),
    }
    return sign_token(payload, SECRET)


def build_client(settings: Settings, fixture: str = "demo-two-sites.json") -> TestClient:
    """App with the stub SOP source bound to one fixture file."""
    app = create_app(settings)
    app.state.stub_source = StubSopSource(load_fixture(fixture))
    return TestClient(app)

