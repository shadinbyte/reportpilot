import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import cast

import structlog
from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.core.errors import SourceError
from reportpilot.core.resilience.rate_limit import TokenBucket
from reportpilot.core.resilience.retry import RetryPolicy, call_with_retry
from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import (
    Ga4PageRow,
    Ga4TotalsRow,
    GscRow,
    MetricsRepository,
)
from reportpilot.features.sync.models import RunStatus
from reportpilot.features.sync.ports import Dataset, MetricsSource, Row, SyncTarget
from reportpilot.features.sync.repository import SyncRunRepository

log = structlog.get_logger()

ALL_DATASETS = (Dataset.GSC_DAILY, Dataset.GA4_PAGE_DAILY, Dataset.GA4_PERIOD_TOTALS)


@dataclass(frozen=True, slots=True)
class DatasetResult:
    dataset: Dataset
    status: str  # success, failed, skipped
    rows: int = 0
    error: str | None = None


@dataclass(slots=True)
class SyncResult:
    results: list[DatasetResult] = field(default_factory=list)

    @property
    def failed(self) -> list[DatasetResult]:
        return [r for r in self.results if r.status == "failed"]

    @property
    def succeeded(self) -> list[DatasetResult]:
        return [r for r in self.results if r.status == "success"]


class SyncService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        sources: Sequence[MetricsSource],
        *,
        policy: RetryPolicy,
        limiters: Mapping[Dataset, TokenBucket] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sf = session_factory
        self._policy = policy
        self._limiters = limiters or {}
        self._sleep = sleep
        # Route each dataset to the source that serves it
        self._by_dataset: dict[Dataset, MetricsSource] = {
            d: src for src in sources for d in src.datasets
        }

    def sync(
        self,
        target: SyncTarget,
        window: DateRange,
        datasets: Sequence[Dataset] = ALL_DATASETS,
    ) -> SyncResult:
        # A failing dataset never stops the others
        result = SyncResult()
        for dataset in datasets:
            result.results.append(self._sync_one(target, window, dataset))
        return result

    def _applicable(self, dataset: Dataset, target: SyncTarget) -> bool:
        # Missing identifiers or sources mean "skip", which is not an error
        if dataset not in self._by_dataset:
            return False
        if dataset is Dataset.GSC_DAILY:
            return target.gsc_site_url is not None
        return target.ga4_property_id is not None

    def _sync_one(self, target: SyncTarget, window: DateRange, dataset: Dataset) -> DatasetResult:
        if not self._applicable(dataset, target):
            return DatasetResult(dataset, "skipped")

        # Run tracking has its own transaction, so it survives data write failures
        with session_scope(self._sf) as s:
            runs = SyncRunRepository(s)
            runs.abandon_stale(target.client_id, dataset)
            run_id = runs.start(target.client_id, dataset, window)

        source = self._by_dataset[dataset]
        limiter = self._limiters.get(dataset)
        total = 0
        cursor: int | None = 0
        try:
            while cursor is not None:
                if limiter:
                    limiter.acquire()
                page = call_with_retry(
                    partial(source.fetch_page, dataset, target, window, cursor),
                    self._policy,
                    sleep=self._sleep,
                )
                # One transaction per page: earlier pages survive a later failure
                with session_scope(self._sf) as s:
                    total += self._write(MetricsRepository(s), target, dataset, page.rows)
                cursor = page.next_cursor
        except SourceError as exc:
            # Only source failures are absorbed. Config and programming errors propagate,
            # and the run stays "running" until the next run marks it abandoned.
            self._finish(run_id, RunStatus.FAILED, total, str(exc))
            log.warning("sync_failed", dataset=dataset.value, rows=total, error=str(exc))
            return DatasetResult(dataset, "failed", total, str(exc))
        self._finish(run_id, RunStatus.SUCCESS, total)
        log.info("sync_done", dataset=dataset.value, rows=total)
        return DatasetResult(dataset, "success", total)

    @staticmethod
    def _write(
        repo: MetricsRepository, target: SyncTarget, dataset: Dataset, rows: Sequence[Row]
    ) -> int:
        # Each dataset has its own row type and its own upsert
        match dataset:
            case Dataset.GSC_DAILY:
                return repo.upsert_gsc(target.client_id, cast("Sequence[GscRow]", rows))
            case Dataset.GA4_PAGE_DAILY:
                return repo.upsert_ga4_pages(target.client_id, cast("Sequence[Ga4PageRow]", rows))
            case Dataset.GA4_PERIOD_TOTALS:
                return repo.upsert_ga4_totals(
                    target.client_id, cast("Sequence[Ga4TotalsRow]", rows)
                )

    def _finish(self, run_id: int, status: RunStatus, rows: int, error: str | None = None) -> None:
        with session_scope(self._sf) as s:
            SyncRunRepository(s).finish(run_id, status, rows, error)
