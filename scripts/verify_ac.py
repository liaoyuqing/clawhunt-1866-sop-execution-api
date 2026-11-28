"""Re-derive the three acceptance numbers and write the evidence logs.

The point of this script is independence: it does not import the metric engine.
It reads the fixture JSON and recomputes every figure with plain loops, then
prints a line per check. The pytest suite asserts the same values against the
implementation, so if the two ever disagree one of them fails.

Run: ``python scripts/verify_ac.py``  (writes docs/checks/*.txt)
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "data" / "fixtures"
OUT = ROOT / "docs" / "checks"

EXCLUDED = {"cancelled", "not_applicable"}


def load(name: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def bucket(row: dict, as_of: datetime) -> str:
    if row.get("deleted_at"):
        return "soft_deleted"
    if row["status"] in EXCLUDED:
        return row["status"]
    if parse(row["due_at"]) > as_of:
        return "not_due"
    if row["status"] == "completed":
        done = parse(row["completed_at"])
        return "on_time" if done is not None and done <= parse(row["due_at"]) else "timeout"
    if row["status"] == "skipped":
        return "skipped"
    return "timeout"


def tally(rows: list[dict], as_of: datetime) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        key = bucket(row, as_of)
        counts[key] = counts.get(key, 0) + 1
    return counts


def ratio(part: int, whole: int) -> str:
    return "null" if whole == 0 else f"{part / whole:.4f}"


def check_ac1(lines: list[str]) -> None:
    rows = load("ac1-rates.json")
    as_of = datetime(2026, 10, 15)
    counts = tally(rows, as_of)
    on_time = counts.get("on_time", 0)
    timeout = counts.get("timeout", 0)
    skipped = counts.get("skipped", 0)
    denominator = on_time + timeout + skipped
    lines.append("AC1 执行率/超时率/跳过率 vs 手工计算  (fixture: ac1-rates.json, as_of=2026-10-15)")
    lines.append(f"  rows={len(rows)} on_time={on_time} timeout={timeout} skipped={skipped} in_flight={counts.get('not_due', 0)}")
    lines.append(f"  denominator(default)      = {on_time}+{timeout}+{skipped} = {denominator}")
    lines.append(f"  execution_rate            = {on_time}/{denominator} = {ratio(on_time, denominator)}")
    lines.append(f"  timeout_rate              = {timeout}/{denominator} = {ratio(timeout, denominator)}")
    lines.append(f"  skip_rate                 = {skipped}/{denominator} = {ratio(skipped, denominator)}")
    with_flight = denominator + counts.get("not_due", 0)
    lines.append(f"  denominator(in_flight)    = {with_flight}")
    lines.append(f"  execution_rate(in_flight) = {on_time}/{with_flight} = {ratio(on_time, with_flight)}")
    lines.append(f"  timeout_rate(in_flight)   = {timeout}/{with_flight} = {ratio(timeout, with_flight)}")
    lines.append(f"  skip_rate(in_flight)      = {skipped}/{with_flight} = {ratio(skipped, with_flight)}")
    # avg_step_hours uses a *different* denominator on purpose and it is derived
    # by hand here, not asserted: only rows that actually finished (status
    # "completed") carry worked seconds. Skipped and in-flight rows are excluded
    # because they have no elapsed work to average (their work_seconds is 0 and
    # averaging them in would silently deflate the figure).
    completed = [row for row in rows if row["status"] == "completed"]
    per_size: dict[int, int] = {}
    for row in completed:
        per_size[row["work_seconds"]] = per_size.get(row["work_seconds"], 0) + 1
    terms = " + ".join(f"{count}x{size}s" for size, count in sorted(per_size.items()))
    seconds = sum(row["work_seconds"] for row in completed)
    lines.append(f"  avg_step_hours denominator = rows with status 'completed' = {len(completed)}")
    lines.append(f"    (excluded: skipped={counts.get('skipped', 0)} not_due/in_flight={counts.get('not_due', 0)} soft_deleted={counts.get('soft_deleted', 0)})")
    lines.append(f"  avg_step_hours numerator   = {terms} = {seconds}s")
    lines.append(
        f"  avg_step_hours             = {seconds}s / {len(completed)} = {seconds / len(completed):.2f}s"
        f" = {seconds / len(completed) / 3600:.4f}h"
    )
    by_rate = denominator
    naive_avg = seconds / by_rate / 3600
    lines.append(f"  counter-example (same hours over the {by_rate}-row rate denominator) = {naive_avg:.4f}h")
    naive = len([row for row in rows if row["status"] == "completed"])
    lines.append(f"  counter-example (late counted as done) = {naive}/{denominator} = {ratio(naive, denominator)}")


def check_ac2(lines: list[str]) -> None:
    rows = load("ac2-cancelled.json")
    as_of = datetime(2026, 11, 1)
    counts = tally(rows, as_of)
    cancelled = counts.get("cancelled", 0)
    on_time = counts.get("on_time", 0)
    timeout = counts.get("timeout", 0)
    skipped = counts.get("skipped", 0)
    denominator = on_time + timeout + skipped
    lines.append("")
    lines.append("AC2 已取消的待办不计入分母  (fixture: ac2-cancelled.json, as_of=2026-11-01)")
    lines.append(f"  rows={len(rows)} cancelled={cancelled} not_applicable={counts.get('not_applicable', 0)}")
    lines.append(f"  denominator = {len(rows)} - {cancelled} = {denominator}")
    lines.append(f"  execution_rate = {on_time}/{denominator} = {ratio(on_time, denominator)}")
    lines.append(f"  timeout_rate   = {timeout}/{denominator} = {ratio(timeout, denominator)}")
    lines.append(f"  skip_rate      = {skipped}/{denominator} = {ratio(skipped, denominator)}")
    lines.append(f"  counter-example (cancelled kept) = {on_time}/{len(rows)} = {ratio(on_time, len(rows))}")


def check_ac3(lines: list[str]) -> None:
    rows = load("ac3-top-steps.json")
    as_of = datetime(2026, 11, 1)
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        if bucket(row, as_of) != "timeout":
            continue
        key = (row["template_code"], row["step_name"])
        counts[key] = counts.get(key, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    lines.append("")
    lines.append("AC3 超时最多的 5 个步骤  (fixture: ac3-top-steps.json, as_of=2026-11-01)")
    lines.append(f"  steps={len(counts)} total_timeouts={sum(counts.values())}")
    lines.append("  all counts: " + ", ".join(f"{code}/{name}={count}" for (code, name), count in ordered))
    lines.append("  top5:")
    for index, ((code, name), count) in enumerate(ordered[:5], start=1):
        lines.append(f"    {index}. {code} / {name} : {count}")
    naive = sorted(counts.items(), key=lambda item: -item[1])[:5]
    lines.append("  counter-example (count-only sort, tie order = insertion order): "
                 + ", ".join(f"{code}/{name}" for (code, name), _ in naive))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sections = {"ac1-rates.txt": [], "ac2-cancelled.txt": [], "ac3-top5.txt": []}
    check_ac1(sections["ac1-rates.txt"])
    check_ac2(sections["ac2-cancelled.txt"])
    check_ac3(sections["ac3-top5.txt"])
    for name, lines in sections.items():
        text = "\n".join(lines) + "\n"
        (OUT / name).write_text(text, encoding="utf-8")
        print(text, end="")
        print(f"--- written: docs/checks/{name}")
    print("all three acceptance checks re-derived independently of app/ code")


if __name__ == "__main__":
    main()
