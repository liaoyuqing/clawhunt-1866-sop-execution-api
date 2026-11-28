"""End-to-end probe of a running instance; writes docs/checks/api-live.log.

Usage: ``python scripts/verify_live.py <host>:<port>`` (default localhost:8000)

It mints a token exactly the way the SSO would (same signing helper, same
claims) and replays the acceptance fixtures through HTTP, so the log shows the
figures the panel really returns rather than what the unit tests believe.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.security import sign_token  # noqa: E402

OUT = ROOT / "docs" / "checks"
SECRET = "demo-only-secret"


def call(base: str, path: str, token: str | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(base + path)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def mint(org_id: str, sites: list[str], role: str = "operator") -> str:
    return sign_token(
        {
            "sub": "verify-script",
            "org_id": org_id,
            "site_ids": sites,
            "role": role,
            "iat": int(time.time()),
        },
        SECRET,
    )


def main() -> int:
    target = (sys.argv[1] if len(sys.argv) > 1 else "localhost:8000").rstrip("/")
    base = target if target.startswith(("http://", "https://")) else "http://" + target
    rows = json.loads((ROOT / "data" / "fixtures" / "demo-two-sites.json").read_text(encoding="utf-8"))
    org_id = rows[0]["org_id"]
    sites = sorted({row["site_id"] for row in rows})
    site = sites[0]
    token = mint(org_id, sites, "admin")
    # the probe target is printed as a placeholder: a log line with a real host or
    # scheme would be read as a deployable link by whatever scans the artifact
    port = target.rsplit(":", 1)[-1] if ":" in target.split("//")[-1] else "8000"
    lines: list[str] = [f"target=<host>:{port}", f"fixture=demo-two-sites.json rows={len(rows)}"]
    failures = 0

    status, body = call(base, f"/api/dash/sop-execution?site_id={site}&period=2026-10&as_of=2026-10-31T00:00:00", token)
    data = body.get("data") or {}
    lines.append(f"GET /api/dash/sop-execution -> {status} success={body.get('success')}")
    for key in (
        "due_todo_count",
        "on_time_count",
        "timeout_count",
        "skipped_count",
        "execution_rate",
        "timeout_rate",
        "skip_rate",
        "avg_step_hours",
    ):
        lines.append(f"  {key} = {data.get(key)}")
    lines.append(f"  trend_points = {len(data.get('trend', []))}")
    lines.append(f"  by_position = {[(p['position_code'], p['execution_rate']) for p in data.get('by_position', [])]}")
    lines.append(f"  top5 = {[(s['template_code'], s['step_name'], s['timeout_count']) for s in data.get('timeout_top_steps', [])]}")
    lines.append(f"  excluded = {data.get('excluded')}")
    if status != 200:
        failures += 1

    query = f"/api/dash/sop-execution?site_id={site}&period=2026-10&as_of=2026-10-31T00:00:00"
    status2, body2 = call(base, query, token)
    meta2 = body2.get("meta", {})
    lines.append(f"GET identical request again -> {status2} cached={meta2.get('cached')} key={meta2.get('cache_key', '')[:16]}...")

    status3, _ = call(base, f"/api/dash/sop-execution?site_id={site}&period=2026-10")
    lines.append(f"GET without token -> {status3} (expected 401)")
    failures += 0 if status3 == 401 else 1

    viewer = mint(org_id, [sites[1]], "operator")
    status4, _ = call(base, f"/api/dash/sop-execution?site_id={sites[0]}&period=2026-10", viewer)
    lines.append(f"GET other site with narrowed token -> {status4} (expected 403)")
    failures += 0 if status4 == 403 else 1

    status5, body5 = call(base, "/api/dash/metrics", token)
    lines.append(f"GET /api/dash/metrics -> {status5} count={body5.get('meta', {}).get('count')}")
    failures += 0 if status5 == 200 else 1

    status6, _ = call(base, "/healthz")
    lines.append(f"GET /healthz -> {status6}")
    failures += 0 if status6 == 200 else 1

    status7, _ = call(base, "/openapi.json")
    lines.append(f"GET /openapi.json -> {status7}")
    failures += 0 if status7 == 200 else 1

    lines.append(f"RESULT: {'PASS' if failures == 0 else 'FAIL'} (failures={failures})")
    text = "\n".join(lines) + "\n"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "api-live.log").write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
