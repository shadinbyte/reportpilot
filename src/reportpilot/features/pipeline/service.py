from dataclasses import dataclass, field
from datetime import date
from enum import IntEnum

import structlog

from reportpilot.core.errors import InvalidInputError, ReportPilotError
from reportpilot.core.timeutil import DateRange, month_label, parse_month, previous_month
from reportpilot.features.clients import ClientService
from reportpilot.features.delivery import DeliveryPayload, DeliveryResult, DeliveryService
from reportpilot.features.reports import ReportRequest, ReportService
from reportpilot.features.sync import SyncResult, SyncService, SyncTarget

log = structlog.get_logger()


class ExitCode(IntEnum):
    OK = 0
    PARTIAL = 10
    FAILED = 20


@dataclass(slots=True)
class RunSummary:
    client: str
    month: str
    sync: SyncResult | None = None
    report_id: int | None = None
    deliveries: list[DeliveryResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def exit_code(self) -> ExitCode:
        # No report means nothing useful was produced
        if self.report_id is None:
            return ExitCode.FAILED
        degraded = bool(self.sync and self.sync.failed) or any(
            d.status == "failed" for d in self.deliveries
        )
        return ExitCode.PARTIAL if degraded else ExitCode.OK


class PipelineService:
    def __init__(
        self,
        clients: ClientService,
        sync: SyncService,
        reports: ReportService,
        delivery: DeliveryService,
        *,
        today: date | None = None,
    ) -> None:
        self._clients, self._sync = clients, sync
        self._reports, self._delivery = reports, delivery
        # Injectable so tests control what "today" means
        self._today = today

    def run(self, client_ref: str, month: str) -> RunSummary:
        summary = RunSummary(client=client_ref, month=month)
        try:
            client = self._clients.resolve(client_ref)
            full = parse_month(month)
            today = self._today or date.today()
            if full.start > today:
                raise InvalidInputError(f"month {month} is in the future")
            # Never ask the APIs for days that have not happened yet
            period = DateRange(full.start, min(full.end, today))
            in_progress = full.end > today
            if in_progress:
                summary.warnings.append("month is still in progress")

            target = SyncTarget(client.id, client.gsc_site_url, client.ga4_property_id)
            summary.sync = self._sync.sync(target, period)
            applicable = [r for r in summary.sync.results if r.status != "skipped"]
            # Everything that could run failed: a report from nothing would mislead
            if applicable and not summary.sync.succeeded:
                summary.error = "every dataset failed to sync"
                return summary

            request = ReportRequest(
                client_id=client.id,
                client_name=client.name,
                period=period,
                previous_period=previous_month(full),
                month=month_label(full),
                unavailable=frozenset(r.dataset.value for r in summary.sync.failed),
                in_progress=in_progress,
            )
            report = self._reports.generate(request)
            summary.report_id = report.id

            rendered = self._reports.render(report.id)
            payload = DeliveryPayload(
                client_id=client.id,
                client_slug=client.slug,
                month=report.month,
                subject=f"SEO report for {client.name}, {report.month}",
                markdown=rendered.markdown,
                html=rendered.html,
                recipient=client.report_email,
            )
            summary.deliveries = self._delivery.deliver(payload)
        except ReportPilotError as exc:
            summary.error = str(exc)
            log.error("pipeline_failed", client=client_ref, month=month, error=str(exc))
        return summary

    def run_isolated(self, client_ref: str, month: str) -> RunSummary:
        # Batch runs must survive one client's bug, the others still get their reports
        try:
            return self.run(client_ref, month)
        except Exception as exc:
            log.error(
                "pipeline_crashed",
                client=client_ref,
                month=month,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            return RunSummary(
                client=client_ref, month=month, error=f"unexpected error: {type(exc).__name__}"
            )
