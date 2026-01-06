from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from reportpilot.features.metrics.models import (
    Ga4DailyMetric,
    Ga4PeriodTotal,
    GscDailyMetric,
)
from reportpilot.features.metrics.schemas import (
    Ga4PageRow,
    Ga4TotalsRow,
    GscRow,
    SearchItem,
    SearchTotals,
    SiteTotals,
    TrafficItem,
)

_G = GscDailyMetric


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


class MetricsRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    # Writes (idempotent upserts)

    def upsert_gsc(self, client_id: int, rows: Sequence[GscRow]) -> int:
        if not rows:
            return 0
        stmt = sqlite_insert(_G)
        stmt = stmt.on_conflict_do_update(
            index_elements=["client_id", "metric_date", "query", "page"],
            set_={
                "clicks": stmt.excluded.clicks,
                "impressions": stmt.excluded.impressions,
                "ctr": stmt.excluded.ctr,
                "position": stmt.excluded.position,
            },
        )
        # Passing a list makes SQLAlchemy use executemany, so no manual chunking is needed
        self._s.execute(stmt, [{"client_id": client_id, **asdict(r)} for r in rows])
        return len(rows)

    def upsert_ga4_pages(self, client_id: int, rows: Sequence[Ga4PageRow]) -> int:
        if not rows:
            return 0
        stmt = sqlite_insert(Ga4DailyMetric)
        stmt = stmt.on_conflict_do_update(
            index_elements=["client_id", "metric_date", "page_path"],
            set_={
                "sessions": stmt.excluded.sessions,
                "screen_page_views": stmt.excluded.screen_page_views,
            },
        )
        self._s.execute(stmt, [{"client_id": client_id, **asdict(r)} for r in rows])
        return len(rows)

    def upsert_ga4_totals(self, client_id: int, rows: Sequence[Ga4TotalsRow]) -> int:
        if not rows:
            return 0
        stmt = sqlite_insert(Ga4PeriodTotal)
        stmt = stmt.on_conflict_do_update(
            index_elements=["client_id", "period_start", "period_end"],
            set_={
                "total_users": stmt.excluded.total_users,
                "sessions": stmt.excluded.sessions,
                "screen_page_views": stmt.excluded.screen_page_views,
            },
        )
        self._s.execute(stmt, [{"client_id": client_id, **asdict(r)} for r in rows])
        return len(rows)

    # Reads (aggregates computed in SQL)

    def _gsc_in_range[*Ts](
        self, stmt: Select[*Ts], client_id: int, start: date, end: date
    ) -> Select[*Ts]:
        return stmt.where(_G.client_id == client_id, _G.metric_date.between(start, end))

    def search_totals(self, client_id: int, start: date, end: date) -> SearchTotals | None:
        stmt = self._gsc_in_range(
            select(
                func.sum(_G.clicks),
                func.sum(_G.impressions),
                func.sum(_G.position * _G.impressions),
            ),
            client_id,
            start,
            end,
        )
        clicks, impressions, weighted = self._s.execute(stmt).one()
        # SUM over zero rows is NULL, which means "no data in this range"
        if impressions is None:
            return None
        # Position is impression-weighted, never an average of averages
        return SearchTotals(
            clicks=clicks,
            impressions=impressions,
            ctr=_ratio(clicks, impressions),
            position=weighted / impressions if impressions else None,
        )

    def _top_search(
        self, column: Any, client_id: int, start: date, end: date, limit: int
    ) -> list[SearchItem]:
        clicks = func.sum(_G.clicks)
        impressions = func.sum(_G.impressions)
        stmt = self._gsc_in_range(
            select(
                column,
                clicks,
                impressions,
                func.sum(_G.position * _G.impressions) / func.nullif(impressions, 0),
            ),
            client_id,
            start,
            end,
        )
        # Ties on clicks break on the key, so the ordering is deterministic
        stmt = stmt.group_by(column).order_by(clicks.desc(), column).limit(limit)
        return [
            SearchItem(key=k, clicks=c, impressions=i, ctr=_ratio(c, i), position=p or 0.0)
            for k, c, i, p in self._s.execute(stmt)
        ]

    def top_queries(
        self, client_id: int, start: date, end: date, limit: int = 10
    ) -> list[SearchItem]:
        return self._top_search(_G.query, client_id, start, end, limit)

    def top_search_pages(
        self, client_id: int, start: date, end: date, limit: int = 10
    ) -> list[SearchItem]:
        return self._top_search(_G.page, client_id, start, end, limit)

    def top_traffic_pages(
        self, client_id: int, start: date, end: date, limit: int = 10
    ) -> list[TrafficItem]:
        m = Ga4DailyMetric
        views = func.sum(m.screen_page_views)
        stmt = (
            select(m.page_path, func.sum(m.sessions), views)
            .where(m.client_id == client_id, m.metric_date.between(start, end))
            .group_by(m.page_path)
            .order_by(views.desc(), m.page_path)
            .limit(limit)
        )
        return [TrafficItem(p, s, v) for p, s, v in self._s.execute(stmt)]

    def site_totals(self, client_id: int, start: date, end: date) -> SiteTotals | None:
        # Exact (start, end) match: users cannot be summed across smaller ranges
        t = Ga4PeriodTotal
        row = self._s.execute(
            select(t.total_users, t.sessions, t.screen_page_views).where(
                t.client_id == client_id,
                t.period_start == start,
                t.period_end == end,
            )
        ).first()
        return SiteTotals(*row) if row else None
