from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.core.errors import NotFoundError
from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import MetricsRepository
from reportpilot.features.reports.builder import build_report
from reportpilot.features.reports.rendering.renderer import render_report
from reportpilot.features.reports.repository import ReportRepository
from reportpilot.features.reports.schemas import (
    PeriodStats,
    RenderedReport,
    ReportOut,
    ReportRequest,
)

TOP_N = 10


def _collect(repo: MetricsRepository, client_id: int, period: DateRange) -> PeriodStats:
    # All aggregates are computed by the database, this only gathers them
    a, b = period.start, period.end
    return PeriodStats(
        search=repo.search_totals(client_id, a, b),
        site=repo.site_totals(client_id, a, b),
        top_queries=repo.top_queries(client_id, a, b, TOP_N),
        top_search_pages=repo.top_search_pages(client_id, a, b, TOP_N),
        top_traffic_pages=repo.top_traffic_pages(client_id, a, b, TOP_N),
    )


class ReportService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def generate(self, req: ReportRequest) -> ReportOut:
        # One transaction: collect both periods, build the draft, persist it
        with session_scope(self._sf) as s:
            metrics = MetricsRepository(s)
            current = _collect(metrics, req.client_id, req.period)
            previous = _collect(metrics, req.client_id, req.previous_period)
            draft = build_report(req, current, previous)
            report = ReportRepository(s).replace(draft)
            return ReportOut.model_validate(report)

    def get(self, report_id: int) -> ReportOut:
        with session_scope(self._sf) as s:
            report = ReportRepository(s).get(report_id)
            if report is None:
                raise NotFoundError(f"report {report_id} not found")
            return ReportOut.model_validate(report)

    def list_for_client(self, client_id: int) -> list[ReportOut]:
        with session_scope(self._sf) as s:
            return [
                ReportOut.model_validate(r) for r in ReportRepository(s).list_for_client(client_id)
            ]

    def render(self, report_id: int) -> RenderedReport:
        return render_report(self.get(report_id))
