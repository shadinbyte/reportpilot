from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import SearchItem, SearchTotals, SiteTotals, TrafficItem


@dataclass(frozen=True, slots=True)
class ReportRequest:
    client_id: int
    client_name: str
    period: DateRange
    previous_period: DateRange
    month: str
    # Datasets that failed to sync, so the report can say "data unavailable"
    unavailable: frozenset[str] = frozenset()
    in_progress: bool = False


@dataclass(frozen=True, slots=True)
class PeriodStats:
    search: SearchTotals | None
    site: SiteTotals | None
    top_queries: list[SearchItem] = field(default_factory=list)
    top_search_pages: list[SearchItem] = field(default_factory=list)
    top_traffic_pages: list[TrafficItem] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SectionDraft:
    kind: str
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ReportDraft:
    client_id: int
    month: str
    status: str  # complete or partial
    summary: dict[str, Any]
    sections: list[SectionDraft]


class SectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    position: int
    payload: dict[str, Any]


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    month: str
    status: str
    summary: dict[str, Any]
    generated_at: datetime
    sections: list[SectionOut]


class RenderedReport(BaseModel):
    markdown: str
    html: str
