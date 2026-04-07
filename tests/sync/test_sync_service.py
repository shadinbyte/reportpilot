from datetime import date

from doubles import FailingSource
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.core.errors import TransientSourceError
from reportpilot.core.resilience.retry import RetryPolicy
from reportpilot.core.timeutil import DateRange
from reportpilot.features.clients import ClientOut
from reportpilot.features.metrics.models import GscDailyMetric
from reportpilot.features.sync import Dataset, MetricsSource, Page, SyncService, SyncTarget
from reportpilot.features.sync.models import SyncRun
from reportpilot.features.sync.sources.mock import MockSource

WINDOW = DateRange(date(2026, 11, 1), date(2026, 11, 7))


class FailsAfterFirstPage:
    """Serves real GSC rows on the first page, then fails on the second."""

    datasets = frozenset({Dataset.GSC_DAILY})

    def __init__(self) -> None:
        self._mock = MockSource(page_size=10)

    def fetch_page(
        self, dataset: Dataset, target: SyncTarget, window: DateRange, cursor: int
    ) -> Page:
        if cursor > 0:
            raise TransientSourceError("GSC HTTP 503")
        return self._mock.fetch_page(dataset, target, window, cursor)


def target_for(client: ClientOut) -> SyncTarget:
    return SyncTarget(client.id, client.gsc_site_url, client.ga4_property_id)


def make_service(
    session_factory: sessionmaker[Session], sources: list[MetricsSource], sleeps: list[float]
) -> SyncService:
    return SyncService(
        session_factory, sources, policy=RetryPolicy(max_attempts=3), sleep=sleeps.append
    )


def test_exhausted_retries_fail_one_dataset_but_not_the_others(
    session_factory: sessionmaker[Session], client: ClientOut
) -> None:
    gsc = FailingSource(frozenset({Dataset.GSC_DAILY}), TransientSourceError("GSC HTTP 503"))
    sleeps: list[float] = []
    # GSC comes last, so it overrides the mock for that dataset only
    service = make_service(session_factory, [MockSource(), gsc], sleeps)

    result = service.sync(target_for(client), WINDOW)

    statuses = {r.dataset: r.status for r in result.results}
    assert statuses == {
        Dataset.GSC_DAILY: "failed",
        Dataset.GA4_PAGE_DAILY: "success",
        Dataset.GA4_PERIOD_TOTALS: "success",
    }
    # Three attempts in total, so two waits between them
    assert gsc.calls == 3
    assert len(sleeps) == 2


def test_pages_written_before_a_failure_are_kept(
    session_factory: sessionmaker[Session], client: ClientOut
) -> None:
    service = make_service(session_factory, [FailsAfterFirstPage()], [])

    result = service.sync(target_for(client), WINDOW, [Dataset.GSC_DAILY])

    assert result.results[0].status == "failed"
    assert result.results[0].rows == 10
    with session_scope(session_factory) as s:
        stored = s.scalar(select(func.count()).select_from(GscDailyMetric))
        run_status = s.scalar(select(SyncRun.status))
    assert stored == 10
    assert run_status == "failed"
