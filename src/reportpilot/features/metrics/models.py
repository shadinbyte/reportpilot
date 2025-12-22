from datetime import date

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from reportpilot.core.database import Base


class GscDailyMetric(Base):
    __tablename__ = "gsc_daily_metrics"
    # The unique index doubles as the (client_id, metric_date) range index
    __table_args__ = (
        UniqueConstraint(
            "client_id", "metric_date", "query", "page", name="uq_gsc_daily_natural_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Schema-level link to clients.id, a string, so no Python import of the clients feature
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"))
    metric_date: Mapped[date]
    query: Mapped[str] = mapped_column(String(1000))
    page: Mapped[str] = mapped_column(String(2000))
    clicks: Mapped[int]
    impressions: Mapped[int]
    ctr: Mapped[float]
    position: Mapped[float]


class Ga4DailyMetric(Base):
    __tablename__ = "ga4_daily_metrics"
    __table_args__ = (
        UniqueConstraint("client_id", "metric_date", "page_path", name="uq_ga4_daily_natural_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"))
    metric_date: Mapped[date]
    page_path: Mapped[str] = mapped_column(String(2000))
    sessions: Mapped[int]
    screen_page_views: Mapped[int]


class Ga4PeriodTotal(Base):
    # totalUsers is not additive across days or pages, so it gets its own table
    __tablename__ = "ga4_period_totals"
    __table_args__ = (
        UniqueConstraint(
            "client_id", "period_start", "period_end", name="uq_ga4_period_natural_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"))
    period_start: Mapped[date]
    period_end: Mapped[date]
    total_users: Mapped[int]
    sessions: Mapped[int]
    screen_page_views: Mapped[int]
