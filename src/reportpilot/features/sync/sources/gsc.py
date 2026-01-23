import json
from datetime import date
from typing import Any

from googleapiclient.errors import HttpError

from reportpilot.core.errors import (
    PermanentSourceError,
    SourceError,
    TransientSourceError,
)
from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import GscRow
from reportpilot.features.sync.ports import Dataset, Page, SyncTarget

MAX_ROW_LIMIT = 25_000
_TRANSIENT_STATUS = {429, 500, 502, 503, 504}
_TRANSIENT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}


def _reason(exc: HttpError) -> str | None:
    # Google puts a machine readable reason in the JSON body of the error
    try:
        reason = json.loads(exc.content)["error"]["errors"][0]["reason"]
        return reason if isinstance(reason, str) else None
    except ValueError, KeyError, IndexError, TypeError:
        return None


def translate_http_error(exc: HttpError) -> SourceError:
    status = int(exc.resp.status)
    retry_after = exc.resp.get("retry-after")
    hint = float(retry_after) if retry_after and retry_after.isdigit() else None
    # Google sometimes sends 403 for quota problems, so the reason matters as much as the status
    if status in _TRANSIENT_STATUS or _reason(exc) in _TRANSIENT_REASONS:
        return TransientSourceError(f"GSC HTTP {status}", retry_after=hint)
    return PermanentSourceError(f"GSC HTTP {status}: {exc.reason}")


class GscSource:
    datasets = frozenset({Dataset.GSC_DAILY})

    def __init__(
        self, service: Any, *, page_size: int = MAX_ROW_LIMIT, data_state: str = "final"
    ) -> None:
        if not 1 <= page_size <= MAX_ROW_LIMIT:
            raise ValueError(f"page_size must be 1..{MAX_ROW_LIMIT}")
        self._service = service
        self._page_size = page_size
        self._data_state = data_state

    def fetch_page(
        self, dataset: Dataset, target: SyncTarget, window: DateRange, cursor: int
    ) -> Page:
        body = {
            "startDate": window.start.isoformat(),
            "endDate": window.end.isoformat(),
            "dimensions": ["date", "query", "page"],
            "rowLimit": self._page_size,
            "startRow": cursor,
            "dataState": self._data_state,
        }
        try:
            response = (
                self._service.searchanalytics()
                .query(siteUrl=target.gsc_site_url, body=body)
                .execute()
            )
        except HttpError as exc:
            raise translate_http_error(exc) from exc
        except (TimeoutError, ConnectionError) as exc:
            raise TransientSourceError(f"GSC network error: {exc}") from exc

        # keys follow the dimensions order: [date, query, page]
        rows = [
            GscRow(
                metric_date=date.fromisoformat(r["keys"][0]),
                query=r["keys"][1],
                page=r["keys"][2],
                clicks=int(r["clicks"]),
                impressions=int(r["impressions"]),
                ctr=float(r["ctr"]),
                position=float(r["position"]),
            )
            for r in response.get("rows", [])
        ]
        # A full page means there may be more. A short or empty page ends the loop.
        more = len(rows) == self._page_size
        return Page(rows=rows, next_cursor=cursor + len(rows) if more else None)
