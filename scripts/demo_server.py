"""Run the panel locally against the fictional demo fixture.

Starts the FastAPI app with the stub SOP source (no PostgreSQL, no Redis, no SOP
engine needed) so the endpoint can be exercised end to end on a laptop:

    python scripts/demo_server.py
    then open <host>:8000/docs in a browser

The demo mints a token with the local secret so the request has the same shape as
production. It is a demo helper, not a route: no secret is baked in, and the
token is printed to the console only.
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import Settings  # noqa: E402
from app.core.security import sign_token  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.fixture_loader import load_fixture  # noqa: E402
from app.services.sop_source import StubSopSource  # noqa: E402

FIXTURE = "demo-two-sites.json"


def build() -> tuple[object, dict[str, str]]:
    port = os.environ.get("PORT", "8000")
    settings = Settings(
        env="demo",
        database_url=os.environ.get("SOPDASH_DATABASE_URL", "sqlite+pysqlite:///./sopdash-demo.db"),
        redis_url=os.environ.get("SOPDASH_REDIS_URL", ""),
        cache_ttl_seconds=30,
        auth_secret=os.environ.get("SOPDASH_AUTH_SECRET", "demo-only-secret"),
    )
    app = create_app(settings)
    rows = load_fixture(FIXTURE)
    app.state.stub_source = StubSopSource(rows)
    org_id = rows[0].org_id
    sites = sorted({row.site_id for row in rows})
    token = sign_token(
        {
            "sub": "demo-operator",
            "org_id": str(org_id),
            "site_ids": [str(site) for site in sites],
            "role": "admin",
            "iat": int(time.time()),
        },
        settings.require_auth_secret(),
    )
    info = {
        "org_id": str(org_id),
        "site_ids": [str(site) for site in sites],
        "token": token,
        "example_url": (
            f"<host>:{port}/api/dash/sop-execution?site_id={sites[0]}&period=2026-10"
            "&as_of=2026-10-31T00:00:00"
        ),
    }
    return app, info


def main() -> None:
    port = os.environ.get("PORT", "8000")
    app, info = build()
    print("demo fixture:", FIXTURE)
    print(json.dumps({k: v for k, v in info.items() if k != "token"}, ensure_ascii=False, indent=2))
    print("bearer token (demo only):", info["token"])
    print("try:", info["example_url"])
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(port), log_level="info")


if __name__ == "__main__":
    main()
