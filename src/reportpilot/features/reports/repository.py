from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from reportpilot.features.reports.models import Report, ReportSection
from reportpilot.features.reports.schemas import ReportDraft


class ReportRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def replace(self, draft: ReportDraft) -> Report:
        # One report per (client, month). Re-running replaces sections, never duplicates.
        report = self._s.scalar(
            select(Report).where(Report.client_id == draft.client_id, Report.month == draft.month)
        )
        if report is None:
            report = Report(client_id=draft.client_id, month=draft.month)
            self._s.add(report)
        report.status = draft.status
        report.summary = draft.summary
        # Assigning a new list makes delete-orphan remove the old sections
        report.sections = [
            ReportSection(kind=s.kind, position=i, payload=s.payload)
            for i, s in enumerate(draft.sections)
        ]
        self._s.flush()
        return report

    def get(self, report_id: int) -> Report | None:
        return self._s.scalar(
            select(Report).where(Report.id == report_id).options(selectinload(Report.sections))
        )

    def list_for_client_naive(self, client_id: int) -> list[Report]:
        # N+1 baseline: 1 query for reports, then 1 lazy load per report on .sections access.
        # Kept only for the benchmark and the query-count test. Real code must not call this.
        return list(
            self._s.scalars(
                select(Report).where(Report.client_id == client_id).order_by(Report.month)
            )
        )

    def list_for_client(self, client_id: int) -> list[Report]:
        # Fixed: 2 queries in total, however many reports there are
        return list(
            self._s.scalars(
                select(Report)
                .where(Report.client_id == client_id)
                .order_by(Report.month)
                .options(selectinload(Report.sections))
            )
        )
