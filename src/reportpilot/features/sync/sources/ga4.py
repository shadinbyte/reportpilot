from collections.abc import Sequence
from datetime import date, datetime

from google.analytics.data_v1beta import (
    BetaAnalyticsDataClient,
    Dimension,
    Metric,
    RunReportRequest,
)
from google.analytics.data_v1beta import (
    DateRange as Ga4DateRange,
)
from google.api_core.exceptions import GoogleAPICallError

from reportpilot.core.errors import PermanentSourceError, TransientSourceError
from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import Ga4PageRow, Ga4TotalsRow
from reportpilot.features.sync.ports import Dataset, Page, Row, SyncTarget

MAX_LIMIT = 250_000
_TRANSIENT_CODES = {429, 500, 502, 503, 504}


def _to_date(value: str) -> date:
    # GA4 returns the date dimension as YYYYMMDD
    return datetime.strptime(value, "%Y%m%d").date()


class Ga4Source:
    datasets = frozenset({Dataset.GA4_PAGE_DAILY, Dataset.GA4_PERIOD_TOTALS})

    def __init__(
        self, client: BetaAnalyticsDataClient, *, page_size: int = 100_000, timeout_s: float = 30.0
    ) -> None:
        if not 1 <= page_size <= MAX_LIMIT:
            raise ValueError(f"page_size must be 1..{MAX_LIMIT}")
        self._client = client
        self._page_size = page_size
        self._timeout_s = timeout_s

    def fetch_page(
        self, dataset: Dataset, target: SyncTarget, window: DateRange, cursor: int
    ) -> Page:
        # Totals use no dimension on purpose: totalUsers is only correct at the whole-period level
        if dataset is Dataset.GA4_PAGE_DAILY:
            dimensions, metrics = ["date", "pagePath"], ["sessions", "screenPageViews"]
        else:
            dimensions, metrics = [], ["totalUsers", "sessions", "screenPageViews"]
        request = RunReportRequest(
            property=f"properties/{target.ga4_property_id}",
            date_ranges=[
                Ga4DateRange(start_date=window.start.isoformat(), end_date=window.end.isoformat())
            ],
            dimensions=[Dimension(name=n) for n in dimensions],
            metrics=[Metric(name=n) for n in metrics],
            limit=self._page_size,
            offset=cursor,
            return_property_quota=True,
        )
        try:
            response = self._client.run_report(request, timeout=self._timeout_s)
        except GoogleAPICallError as exc:
            code = getattr(exc, "code", None)
            if code in _TRANSIENT_CODES:
                raise TransientSourceError(f"GA4 HTTP {code}") from exc
            raise PermanentSourceError(f"GA4 error {code}: {exc.message}") from exc
        except (TimeoutError, ConnectionError) as exc:
            raise TransientSourceError(f"GA4 network error: {exc}") from exc

        rows: Sequence[Row]
        if dataset is Dataset.GA4_PAGE_DAILY:
            rows = [
                Ga4PageRow(
                    metric_date=_to_date(r.dimension_values[0].value),
                    page_path=r.dimension_values[1].value,
                    sessions=int(r.metric_values[0].value),
                    screen_page_views=int(r.metric_values[1].value),
                )
                for r in response.rows
            ]
        else:
            rows = [
                Ga4TotalsRow(
                    period_start=window.start,
                    period_end=window.end,
                    total_users=int(r.metric_values[0].value),
                    sessions=int(r.metric_values[1].value),
                    screen_page_views=int(r.metric_values[2].value),
                )
                for r in response.rows
            ]
        # Empty-page guard: zero rows ends the loop even if row_count claims more
        consumed = cursor + len(rows)
        more = bool(rows) and consumed < response.row_count
        return Page(rows=rows, next_cursor=consumed if more else None)
