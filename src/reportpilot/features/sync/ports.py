from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import Ga4PageRow, Ga4TotalsRow, GscRow

Row = GscRow | Ga4PageRow | Ga4TotalsRow


class Dataset(StrEnum):
    GSC_DAILY = "gsc_daily"
    GA4_PAGE_DAILY = "ga4_page_daily"
    GA4_PERIOD_TOTALS = "ga4_period_totals"


@dataclass(frozen=True, slots=True)
class SyncTarget:
    client_id: int
    gsc_site_url: str | None
    ga4_property_id: str | None


@dataclass(frozen=True, slots=True)
class Page:
    rows: Sequence[Row]
    # Cursor for the next call (GSC startRow, GA4 offset). None means no more pages.
    next_cursor: int | None


class MetricsSource(Protocol):
    datasets: frozenset[Dataset]

    def fetch_page(
        self, dataset: Dataset, target: SyncTarget, window: DateRange, cursor: int
    ) -> Page: ...


__all__ = ["Dataset", "MetricsSource", "Page", "Row", "SyncTarget"]
