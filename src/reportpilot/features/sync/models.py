from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from reportpilot.core.database import Base
from reportpilot.core.timeutil import utcnow


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    ABANDONED = "abandoned"


class SyncRun(Base):
    # Audit log: client_id has no foreign key on purpose, history outlives a deleted client
    __tablename__ = "sync_runs"
    __table_args__ = (Index("ix_sync_runs_client_dataset", "client_id", "dataset"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int]
    dataset: Mapped[str] = mapped_column(String(50))
    range_start: Mapped[date]
    range_end: Mapped[date]
    status: Mapped[str] = mapped_column(String(20))
    rows_fetched: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(String(2000))
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]
