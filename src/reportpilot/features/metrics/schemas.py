from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class GscRow:
    metric_date: date
    query: str
    page: str
    clicks: int
    impressions: int
    ctr: float
    position: float


@dataclass(frozen=True, slots=True)
class Ga4PageRow:
    metric_date: date
    page_path: str
    sessions: int
    screen_page_views: int


@dataclass(frozen=True, slots=True)
class Ga4TotalsRow:
    period_start: date
    period_end: date
    total_users: int
    sessions: int
    screen_page_views: int


@dataclass(frozen=True, slots=True)
class SearchTotals:
    clicks: int
    impressions: int
    ctr: float
    position: float | None


@dataclass(frozen=True, slots=True)
class SiteTotals:
    users: int
    sessions: int
    pageviews: int


@dataclass(frozen=True, slots=True)
class SearchItem:
    key: str
    clicks: int
    impressions: int
    ctr: float
    position: float


@dataclass(frozen=True, slots=True)
class TrafficItem:
    page_path: str
    sessions: int
    pageviews: int
