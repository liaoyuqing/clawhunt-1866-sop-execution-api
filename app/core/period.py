"""Period parsing for ``GET /api/dash/sop-execution?period=``.

Accepted forms (all resolved to a half open [start, end) UTC window):

* ``YYYY-MM``            month, e.g. ``2026-10``
* ``YYYY-Www``           ISO week, e.g. ``2026-W44``
* ``YYYY-Qn``            quarter, e.g. ``2026-Q4``
* ``YYYY-MM-DD..YYYY-MM-DD``  explicit inclusive date range
* empty / omitted        the current month

The evaluation instant (``as_of``) defaults to the end of the window, or to
"now" when the window still contains now: a closed month must not keep growing
because the clock moved on, while the running month must reflect today.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.core.errors import ValidationFailed

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_WEEK = re.compile(r"^(\d{4})-W(\d{1,2})$", re.IGNORECASE)
_QUARTER = re.compile(r"^(\d{4})-Q([1-4])$", re.IGNORECASE)
_RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})$")


@dataclass(frozen=True)
class Period:
    """A resolved reporting window."""

    label: str
    start: datetime
    end: datetime

    def as_dict(self) -> dict[str, str]:
        return {
            "label": self.label,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
        }


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    if not 1 <= month <= 12:
        raise ValidationFailed(f"month out of range: {month}")
    start = datetime(year, month, 1)
    end = datetime(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
    return start, end


def parse_period(raw: str | None, now: datetime) -> Period:
    """Resolve ``raw`` into a window; raise ``ValidationFailed`` on bad input."""
    text = (raw or "").strip()
    if not text:
        start, end = _month_bounds(now.year, now.month)
        return Period(label=f"{now.year:04d}-{now.month:02d}", start=start, end=end)

    match = _MONTH.match(text)
    if match:
        start, end = _month_bounds(int(match.group(1)), int(match.group(2)))
        return Period(label=text, start=start, end=end)

    match = _WEEK.match(text)
    if match:
        year, week = int(match.group(1)), int(match.group(2))
        if not 1 <= week <= 53:
            raise ValidationFailed(f"ISO week out of range: {week}")
        try:
            start_date = date.fromisocalendar(year, week, 1)
        except ValueError as exc:
            raise ValidationFailed(f"invalid ISO week: {text}") from exc
        return Period(
            label=f"{year:04d}-W{week:02d}",
            start=datetime.combine(start_date, time.min),
            end=datetime.combine(start_date + timedelta(days=7), time.min),
        )

    match = _QUARTER.match(text)
    if match:
        year, quarter = int(match.group(1)), int(match.group(2))
        start, end = _month_bounds(year, (quarter - 1) * 3 + 1)
        _, quarter_end = _month_bounds(year, quarter * 3)
        return Period(label=f"{year:04d}-Q{quarter}", start=start, end=quarter_end)

    match = _RANGE.match(text)
    if match:
        try:
            start_date = date.fromisoformat(match.group(1))
            end_date = date.fromisoformat(match.group(2))
        except ValueError as exc:
            raise ValidationFailed(f"invalid date range: {text}") from exc
        if end_date < start_date:
            raise ValidationFailed("range end is before range start")
        return Period(
            label=text,
            start=datetime.combine(start_date, time.min),
            end=datetime.combine(end_date + timedelta(days=1), time.min),
        )

    raise ValidationFailed(
        "period must be YYYY-MM, YYYY-Www, YYYY-Qn or YYYY-MM-DD..YYYY-MM-DD"
    )


def resolve_as_of(period: Period, now: datetime) -> datetime:
    """Evaluation instant: window end for closed windows, "now" inside it."""
    if now >= period.end:
        return period.end
    if now < period.start:
        return period.start
    return now
