from sqlalchemy import update
from sqlalchemy.orm import Session

from reportpilot.core.timeutil import DateRange, utcnow
from reportpilot.features.sync.models import RunStatus, SyncRun
from reportpilot.features.sync.ports import Dataset

_MAX_ERROR_LENGTH = 2000


class SyncRunRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def abandon_stale(self, client_id: int, dataset: Dataset) -> int:
        # A run still marked running when a new one starts means the old process died
        result = self._s.execute(
            update(SyncRun)
            .where(
                SyncRun.client_id == client_id,
                SyncRun.dataset == dataset.value,
                SyncRun.status == RunStatus.RUNNING.value,
            )
            .values(status=RunStatus.ABANDONED.value, finished_at=utcnow())
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    def start(self, client_id: int, dataset: Dataset, window: DateRange) -> int:
        run = SyncRun(
            client_id=client_id,
            dataset=dataset.value,
            range_start=window.start,
            range_end=window.end,
            status=RunStatus.RUNNING.value,
        )
        self._s.add(run)
        # Flush so the generated id is available before the transaction commits
        self._s.flush()
        return run.id

    def finish(self, run_id: int, status: RunStatus, rows: int, error: str | None = None) -> None:
        self._s.execute(
            update(SyncRun)
            .where(SyncRun.id == run_id)
            .values(
                status=status.value,
                rows_fetched=rows,
                error=error[:_MAX_ERROR_LENGTH] if error else None,
                finished_at=utcnow(),
            )
        )
