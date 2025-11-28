from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from reportpilot.core.errors import InvalidInputError


@dataclass(frozen=True, slots=True)
class DateRange:
    """Inclusive date range."""

    start: date
    end: date

    def __post_init__(self) -> None:
        # Reject reversed ranges at construction time
        if self.start > self.end:
            raise InvalidInputError(f"start {self.start} is after end {self.end}")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def utcnow() -> datetime:
    # Timestamps are stored as naive UTC
    return datetime.now(UTC).replace(tzinfo=None)


def parse_month(value: str) -> DateRange:
    # Turn "2026-11" into the first and last day of that month
    try:
        first = datetime.strptime(value, "%Y-%m").date()
    except ValueError as exc:
        raise InvalidInputError(f"month must look like YYYY-MM, got {value!r}") from exc
    # Day 28 plus 4 days always lands in the next month, whatever the month length
    next_first = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return DateRange(first, next_first - timedelta(days=1))


def previous_month(period: DateRange) -> DateRange:
    # Step back one day from the start to land in the prior month
    last_of_prev = period.start - timedelta(days=1)
    return DateRange(last_of_prev.replace(day=1), last_of_prev)


def month_label(period: DateRange) -> str:
    return period.start.strftime("%Y-%m")
