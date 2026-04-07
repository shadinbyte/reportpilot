from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine

from reportpilot.core.timeutil import DateRange
from reportpilot.features.sync import Dataset, Page, SyncTarget


class FailingSource:
    """Serves the given datasets and fails every call with the given error."""

    def __init__(self, datasets: frozenset[Dataset], error: Exception) -> None:
        self.datasets = datasets
        self.error = error
        self.calls = 0

    def fetch_page(
        self, dataset: Dataset, target: SyncTarget, window: DateRange, cursor: int
    ) -> Page:
        self.calls += 1
        raise self.error


class QueryCounter:
    """Counts SQL statements sent through an engine while active."""

    def __init__(self, engine: Engine) -> None:
        self.count = 0
        self._engine = engine

    def _on_execute(self, *_args: Any) -> None:
        self.count += 1

    def __enter__(self) -> QueryCounter:
        self.count = 0
        event.listen(self._engine, "before_cursor_execute", self._on_execute)
        return self

    def __exit__(self, *_exc: object) -> None:
        event.remove(self._engine, "before_cursor_execute", self._on_execute)
