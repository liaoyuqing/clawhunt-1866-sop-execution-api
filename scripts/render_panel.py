"""Render the panel payload into a static HTML artifact (screenshot evidence).

The workbench front end is out of scope for this order, but the acceptance
review needs to see what the figures look like together. This script calls a
running instance and renders the real response into ``docs/evidence/panel.html``
with the numbers the API returned (no numbers are typed by hand).

Usage: ``python scripts/render_panel.py <host>:<port>`` (default localhost:8000)
"""
from __future__ import annotations

import html
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.security import sign_token  # noqa: E402

OUT = ROOT / "docs" / "evidence"
SECRET = "demo-only-secret"


def fetch(base: str, path: str, token: str) -> dict:
    request = urllib.request.Request(base + path)
    request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def pct(value) -> str:
    return "--" if value is None else f"{value * 100:.2f}%"


def rows_html(pairs: list[tuple[str, str]]) -> str:
    return "".join(
        f"<tr><th>{html.escape(label)}</th><td>{html.escape(value)}</td></tr>" for label, value in pairs
    )


def main() -> None:
    base = (sys.argv[1] if len(sys.argv) > 1 else "localhost:8000").rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    demo = json.loads((ROOT / "data" / "fixtures" / "demo-two-sites.json").read_text(encoding="utf-8"))
    org_id = demo[0]["org_id"]
    sites = sorted({row["site_id"] for row in demo})
    token = sign_token(
        {
            "sub": "render-panel",
            "org_id": org_id,
            "site_ids": sites,
            "role": "admin",
            "iat": int(time.time()),
        },
        SECRET,
    )
    body = fetch(
        base,
        f"/api/dash/sop-execution?site_id={sites[0]}&period=2026-10&as_of=2026-10-31T00:00:00",
        token,
    )
    data = body["data"]
    kpi = rows_html(
        [
            ("实例数", str(data["instance_count"])),
            ("到期待办数（分母）", str(data["due_todo_count"])),
            ("SOP 执行率", pct(data["execution_rate"])),
            ("超时率", pct(data["timeout_rate"])),
            ("跳过率", pct(data["skip_rate"])),
            ("平均步骤耗时", f"{data['avg_step_hours']} h"),
            ("按时 / 超时 / 跳过", f"{data['on_time_count']} / {data['timeout_count']} / {data['skipped_count']}"),
            ("被排除", json.dumps(data["excluded"], ensure_ascii=False)),
        ]
    )
    top = "".join(
        "<tr>"
        f"<td>{index}</td><td>{html.escape(item['template_code'])}</td>"
        f"<td>{html.escape(item['step_name'])}</td><td>{item['timeout_count']}</td></tr>"
        for index, item in enumerate(data["timeout_top_steps"], start=1)
    )
    pos = "".join(
        "<tr>"
        f"<td>{html.escape(item['position_name'])}</td>"
        f"<td>{item['due_todo_count']}</td><td>{item['on_time_count']}</td>"
        f"<td>{pct(item['execution_rate'])}</td></tr>"
        for item in data["by_position"]
    )
    trend = "".join(
        "<tr>"
        f"<td>{point['week']}</td><td>{point['due_todo_count']}</td>"
        f"<td>{pct(point['execution_rate'])}</td><td>{pct(point['timeout_rate'])}</td></tr>"
        for point in data["trend"]
    )
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>SOP 执行面板 · 聚合接口实测输出</title>
<style>
body{{font-family:system-ui,"Segoe UI",sans-serif;margin:32px;color:#1f2329;background:#f5f6f7}}
h1{{font-size:20px;margin:0 0 4px}}
p.meta{{color:#646a73;font-size:13px;margin:0 0 20px}}
section{{background:#fff;border-radius:8px;padding:16px 20px;margin-bottom:16px;box-shadow:0 1px 2px rgba(0,0,0,.06)}}
h2{{font-size:15px;margin:0 0 12px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border-bottom:1px solid #e7e9eb;padding:6px 8px;text-align:left;white-space:nowrap}}
th{{width:34%;color:#646a73;font-weight:500}}
td.num{{text-align:right}}
</style></head><body>
<h1>SOP 执行面板 · 聚合接口实测输出</h1>
<p class="meta">GET /api/dash/sop-execution&nbsp;·&nbsp;site={html.escape(data["site_id"])}&nbsp;·&nbsp;period={html.escape(data["period"]["label"])}&nbsp;·&nbsp;as_of={html.escape(data["as_of"])}&nbsp;·&nbsp;source={html.escape(body["meta"].get("source", ""))}&nbsp;·&nbsp;request_id={html.escape(body["meta"]["request_id"])}</p>
<section><h2>核心指标</h2><table>{kpi}</table></section>
<section><h2>超时最多的 5 个步骤</h2><table><tr><th>#</th><th>模板</th><th>步骤</th><th>超时次数</th></tr>{top}</table></section>
<section><h2>按岗位执行率</h2><table><tr><th>岗位</th><th>到期待办</th><th>按时完成</th><th>执行率</th></tr>{pos}</table></section>
<section><h2>近 12 周趋势</h2><table><tr><th>ISO 周</th><th>到期待办</th><th>执行率</th><th>超时率</th></tr>{trend}</table></section>
</body></html>
"""
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "panel.html"
    target.write_text(page, encoding="utf-8")
    print(f"written {target.relative_to(ROOT)} ({len(page)} bytes)")


if __name__ == "__main__":
    main()
