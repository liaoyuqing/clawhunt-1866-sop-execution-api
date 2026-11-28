"""Generate the fictional SOP datasets shipped in ``data/fixtures/``.

Every identifier, template, step and role label below is invented for this
order; no real member company, person or site appears anywhere. The generator is
deterministic (UUIDv5 from a fixed namespace), so regenerating the files yields
byte identical JSON and the hand calculations in the tests stay valid.

Run: ``python scripts/make_fixtures.py``
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path

NAMESPACE = uuid.UUID("6f1c9d2e-0b7a-4c55-9d31-2a8f4e5b7c10")
FIXTURE_DIR = Path(__file__).resolve().parent.parent / "data" / "fixtures"

ORG_ID = uuid.uuid5(NAMESPACE, "org/member-space")
SITE_A = uuid.uuid5(NAMESPACE, "site/north-hall")
SITE_B = uuid.uuid5(NAMESPACE, "site/riverside")

TPL_ONBOARD = ("TPL-ONBOARD", "会员入驻 SOP")
TPL_VISIT = ("TPL-VISIT", "会员走访 SOP")
TPL_EVENT = ("TPL-EVENT", "活动执行 SOP")
TPL_RENEW = ("TPL-RENEW", "会员续约 SOP")

POSITIONS = {
    "POS-SALES": "招商顾问",
    "POS-MEMBER": "会员运营",
    "POS-VENUE": "场地运营",
}

OCT_ANCHOR = datetime(2026, 10, 1, 9, 0, 0)


def _uuid(kind: str, key: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"{kind}/{key}"))


def _row(
    *,
    key: str,
    instance_key: str,
    template: tuple[str, str],
    step: tuple[str, str],
    position: str,
    status: str,
    due_at: datetime,
    completed_at: datetime | None = None,
    work_seconds: int = 0,
    site_id: uuid.UUID = SITE_A,
    deleted_at: datetime | None = None,
) -> dict:
    """One to-do row, already joined with its instance and template labels."""
    return {
        "todo_id": _uuid("todo", key),
        "instance_id": _uuid("instance", instance_key),
        "org_id": str(ORG_ID),
        "site_id": str(site_id),
        "template_code": template[0],
        "template_name": template[1],
        "step_code": step[0],
        "step_name": step[1],
        "position_code": position,
        "position_name": POSITIONS[position],
        "status": status,
        "due_at": due_at.isoformat(),
        "completed_at": completed_at.isoformat() if completed_at else None,
        "work_seconds": work_seconds,
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }


def ac1_dataset() -> list[dict]:
    """12 on time + 5 late + 2 skipped + 1 in flight = 20 to-dos.

    Hand calculation at as_of = 2026-11-01T00:00, period = 2026-10:

    * denominator, default          = 12 + 5 + 2      = 19
    * denominator, include_in_flight = 19 + 1          = 20
    * execution rate default 12/19 = 0.6316 ; in flight 12/20 = 0.6000
    * timeout rate   default  5/19 = 0.2632 ; in flight  5/20 = 0.2500
    * skip rate      default  2/19 = 0.1053 ; in flight  2/20 = 0.1000
    * avg step hours = (12*1800 + 5*3600) / 17 / 3600 = 0.6471
    """
    rows: list[dict] = []
    steps = [
        ("ST-01", "资料受理"),
        ("ST-02", "资质核验"),
        ("ST-03", "合同签署"),
        ("ST-04", "系统开通"),
    ]
    for i in range(12):
        due = OCT_ANCHOR + timedelta(days=i)
        rows.append(
            _row(
                key=f"ac1/on-time/{i}",
                instance_key=f"ac1/on-time-inst/{i % 6}",
                template=TPL_ONBOARD,
                step=steps[i % len(steps)],
                position="POS-MEMBER",
                status="completed",
                due_at=due,
                completed_at=due - timedelta(hours=2),
                work_seconds=1800,
            )
        )
    for i in range(5):
        due = OCT_ANCHOR + timedelta(days=2 + i)
        rows.append(
            _row(
                key=f"ac1/late/{i}",
                instance_key=f"ac1/late-inst/{i}",
                template=TPL_VISIT,
                step=steps[i % len(steps)],
                position="POS-SALES",
                status="completed",
                due_at=due,
                completed_at=due + timedelta(hours=6),
                work_seconds=3600,
            )
        )
    for i in range(2):
        due = OCT_ANCHOR + timedelta(days=5 + i)
        rows.append(
            _row(
                key=f"ac1/skip/{i}",
                instance_key=f"ac1/skip-inst/{i}",
                template=TPL_EVENT,
                step=steps[i],
                position="POS-VENUE",
                status="skipped",
                due_at=due,
            )
        )
    rows.append(
        _row(
            key="ac1/in-flight/0",
            instance_key="ac1/on-time-inst/0",
            template=TPL_ONBOARD,
            step=steps[0],
            position="POS-MEMBER",
            status="in_progress",
            due_at=datetime(2026, 10, 28, 9, 0, 0),
        )
    )
    return rows


def ac2_dataset() -> list[dict]:
    """10 on time + 5 late + 2 skipped + 3 cancelled = 20 to-dos, denominator 17.

    Hand calculation at as_of = 2026-11-01T00:00: 17/17 in denominator gives
    execution 10/17 = 0.5882, timeout 5/17 = 0.2941, skip 2/17 = 0.1176. If the
    cancelled rows leaked into the denominator the execution rate would read
    10/20 = 0.5000, which is the difference the test asserts on.
    """
    rows: list[dict] = []
    step = ("ST-01", "资料受理")
    for i in range(10):
        due = OCT_ANCHOR + timedelta(days=i)
        rows.append(
            _row(
                key=f"ac2/on-time/{i}",
                instance_key=f"ac2/on-time-inst/{i % 5}",
                template=TPL_ONBOARD,
                step=step,
                position="POS-MEMBER",
                status="completed",
                due_at=due,
                completed_at=due - timedelta(hours=1),
                work_seconds=3600,
            )
        )
    for i in range(5):
        due = OCT_ANCHOR + timedelta(days=3 + i)
        rows.append(
            _row(
                key=f"ac2/late/{i}",
                instance_key=f"ac2/late-inst/{i}",
                template=TPL_VISIT,
                step=step,
                position="POS-SALES",
                status="completed",
                due_at=due,
                completed_at=due + timedelta(days=1),
                work_seconds=5400,
            )
        )
    for i in range(2):
        due = OCT_ANCHOR + timedelta(days=7 + i)
        rows.append(
            _row(
                key=f"ac2/skip/{i}",
                instance_key=f"ac2/skip-inst/{i}",
                template=TPL_EVENT,
                step=step,
                position="POS-VENUE",
                status="skipped",
                due_at=due,
            )
        )
    for i in range(3):
        due = OCT_ANCHOR + timedelta(days=9 + i)
        rows.append(
            _row(
                key=f"ac2/cancelled/{i}",
                instance_key=f"ac2/cancel-inst/{i}",
                template=TPL_RENEW,
                step=step,
                position="POS-SALES",
                status="cancelled",
                due_at=due,
            )
        )
    return rows


def ac3_dataset() -> list[dict]:
    """Seven steps whose timeout counts are 9, 9, 7, 7, 7, 3, 1.

    Expected top 5: the two nines first (TPL-ONBOARD before TPL-RENEW by template
    code), then the three sevens (TPL-ONBOARD, TPL-RENEW, TPL-VISIT ordered by
    template code then step name). Ties must therefore break by template code and
    then step name, so two calls return an identical list.
    """
    specs = [
        (TPL_ONBOARD, ("ST-02", "资质核验"), 9),
        (TPL_RENEW, ("ST-09", "续约回访"), 9),
        (TPL_ONBOARD, ("ST-03", "合同签署"), 7),
        (TPL_VISIT, ("ST-05", "到访接待"), 7),
        (TPL_RENEW, ("ST-12", "费用结算"), 7),
        (TPL_VISIT, ("ST-06", "需求记录"), 3),
        (TPL_EVENT, ("ST-07", "现场签到"), 1),
    ]
    rows: list[dict] = []
    for spec_index, (template, step, count) in enumerate(specs):
        for i in range(count):
            due = OCT_ANCHOR + timedelta(days=i % 28)
            rows.append(
                _row(
                    key=f"ac3/{template[0]}/{step[0]}/{i}",
                    instance_key=f"ac3/inst/{spec_index}/{i % 4}",
                    template=template,
                    step=step,
                    position="POS-VENUE",
                    status="completed",
                    due_at=due,
                    completed_at=due + timedelta(hours=12),
                    work_seconds=3600,
                )
            )
    for i in range(10):
        due = OCT_ANCHOR + timedelta(days=i)
        rows.append(
            _row(
                key=f"ac3/on-time/{i}",
                instance_key=f"ac3/inst/on-time/{i}",
                template=TPL_ONBOARD,
                step=("ST-01", "资料受理"),
                position="POS-MEMBER",
                status="completed",
                due_at=due,
                completed_at=due - timedelta(hours=1),
                work_seconds=1800,
            )
        )
    return rows


def demo_dataset() -> list[dict]:
    """A two-site September/October set covering all 12 ISO weeks of the trend.

    Pattern generated rather than hand written: the per-figure hand checks live in
    the AC datasets, this one exercises the panel and the 12 week trend end to
    end. The rule per row is a function of (week, template, step, site) so the set
    is reproducible and mixes every status the panel must tolerate.
    """
    rows: list[dict] = []
    templates = [TPL_ONBOARD, TPL_VISIT, TPL_EVENT, TPL_RENEW]
    steps = {
        TPL_ONBOARD[0]: [("ST-01", "资料受理"), ("ST-02", "资质核验"), ("ST-03", "合同签署")],
        TPL_VISIT[0]: [("ST-04", "预约确认"), ("ST-05", "到访接待"), ("ST-06", "需求记录")],
        TPL_EVENT[0]: [("ST-07", "现场签到"), ("ST-08", "物料清点")],
        TPL_RENEW[0]: [("ST-09", "续约回访"), ("ST-12", "费用结算")],
    }
    # the role owning a step follows the template, so the "by position" panel has
    # three groups rather than one
    template_position = {
        TPL_ONBOARD[0]: "POS-MEMBER",
        TPL_VISIT[0]: "POS-SALES",
        TPL_EVENT[0]: "POS-VENUE",
        TPL_RENEW[0]: "POS-SALES",
    }
    sites = [SITE_A, SITE_B]
    anchor = datetime(2026, 8, 10, 9, 0, 0)
    for week in range(12):
        for t_index, template in enumerate(templates):
            for s_index, step in enumerate(steps[template[0]]):
                due = anchor + timedelta(weeks=week, days=t_index + s_index)
                if due > datetime(2026, 10, 31, 23, 59, 59):
                    continue
                for site_index, site in enumerate(sites):
                    code = (week * 7 + t_index * 3 + s_index * 2 + site_index) % 10
                    key = f"demo/{week}/{template[0]}/{step[0]}/{site_index}"
                    instance_key = f"demo/inst/{week}/{template[0]}/{site_index}"
                    common = {
                        "key": key,
                        "instance_key": instance_key,
                        "template": template,
                        "step": step,
                        "position": template_position[template[0]],
                        "due_at": due,
                        "site_id": site,
                    }
                    if code == 0:
                        rows.append(_row(**common, status="cancelled"))
                    elif code == 1:
                        rows.append(_row(**common, status="not_applicable"))
                    elif code == 2:
                        rows.append(_row(**common, status="skipped"))
                    elif code in (3, 4):
                        rows.append(
                            _row(
                                **common,
                                status="completed",
                                completed_at=due + timedelta(hours=8),
                                work_seconds=5400,
                            )
                        )
                    elif code == 5:
                        rows.append(
                            _row(
                                **common,
                                status="completed",
                                completed_at=due - timedelta(hours=3),
                                work_seconds=2700,
                            )
                        )
                    else:
                        rows.append(
                            _row(
                                **common,
                                status="completed",
                                completed_at=due - timedelta(minutes=45),
                                work_seconds=1800,
                            )
                        )
    return rows


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    datasets = {
        "ac1-rates.json": ac1_dataset(),
        "ac2-cancelled.json": ac2_dataset(),
        "ac3-top-steps.json": ac3_dataset(),
        "demo-two-sites.json": demo_dataset(),
    }
    for name, rows in datasets.items():
        target = FIXTURE_DIR / name
        target.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"{name}: {len(rows)} rows -> {target}")
    print(f"org_id={ORG_ID} site_a={SITE_A} site_b={SITE_B}")


if __name__ == "__main__":
    main()
