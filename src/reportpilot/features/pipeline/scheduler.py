from collections.abc import Callable
from datetime import date

import structlog
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from reportpilot.core.timeutil import month_label, parse_month, previous_month
from reportpilot.features.clients import ClientService
from reportpilot.features.pipeline.service import PipelineService

log = structlog.get_logger()


def previous_month_label(today: date | None = None) -> str:
    # "2026-04-28" gives "2026-03"
    current = today or date.today()
    return month_label(previous_month(parse_month(f"{current:%Y-%m}")))


def run_all_for_previous_month(
    clients: ClientService, pipeline: PipelineService, *, today: date | None = None
) -> list[int]:
    # Runs every client for last month and returns one exit code per client
    month = previous_month_label(today)
    codes: list[int] = []
    for client in clients.list_all():
        summary = pipeline.run_isolated(client.slug, month)
        log.info("scheduled_run", client=client.slug, month=month, exit_code=int(summary.exit_code))
        codes.append(int(summary.exit_code))
    return codes


def start_blocking_scheduler(job: Callable[[], object]) -> None:
    # 06:00 UTC on the 2nd of every month, so the previous month's data has settled
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(job, CronTrigger(day=2, hour=6, minute=0, timezone="UTC"))
    log.info("scheduler_started", schedule="monthly on day 2 at 06:00 UTC")
    scheduler.start()
