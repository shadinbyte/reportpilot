from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.features.clients import ClientOut
from reportpilot.features.metrics import (
    Ga4TotalsRow,
    GscRow,
    MetricsRepository,
)
from reportpilot.features.metrics.models import GscDailyMetric

D1 = date(2026, 11, 1)
D2 = date(2026, 11, 2)
START, END = date(2026, 11, 1), date(2026, 11, 30)


def gsc(day: date, query: str, clicks: int, impressions: int, position: float) -> GscRow:
    ctr = clicks / impressions if impressions else 0.0
    return GscRow(day, query, "/page", clicks, impressions, ctr, position)


def count_gsc(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(GscDailyMetric)) or 0


def test_same_data_twice_creates_no_duplicates(
    session_factory: sessionmaker[Session], client: ClientOut
) -> None:
    rows = [gsc(D1, "seo", 5, 100, 3.0), gsc(D1, "audit", 2, 50, 8.0)]
    with session_scope(session_factory) as s:
        repo = MetricsRepository(s)
        repo.upsert_gsc(client.id, rows)
        repo.upsert_gsc(client.id, rows)
    with session_scope(session_factory) as s:
        assert count_gsc(s) == 2


def test_position_is_impression_weighted(
    session_factory: sessionmaker[Session], client: ClientOut
) -> None:
    rows = [gsc(D1, "seo", 10, 900, 2.0), gsc(D2, "seo", 1, 100, 12.0)]
    with session_scope(session_factory) as s:
        repo = MetricsRepository(s)
        repo.upsert_gsc(client.id, rows)
        totals = repo.search_totals(client.id, START, END)
    assert totals is not None
    # Weighted: (2 * 900 + 12 * 100) / 1000 = 3.0, a plain average would give 7.0
    assert totals.position == pytest.approx(3.0)
    assert totals.ctr == pytest.approx(11 / 1000)


def test_site_totals_need_an_exact_period_match(
    session_factory: sessionmaker[Session], client: ClientOut
) -> None:
    with session_scope(session_factory) as s:
        repo = MetricsRepository(s)
        repo.upsert_ga4_totals(client.id, [Ga4TotalsRow(START, END, 700, 900, 2000)])
        found = repo.site_totals(client.id, START, END)
        # Users are not additive, so a sub-range must not be answered from this row
        missing = repo.site_totals(client.id, START, date(2026, 11, 15))
    assert found is not None
    assert (found.users, found.sessions, found.pageviews) == (700, 900, 2000)
    assert missing is None
