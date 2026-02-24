from datetime import datetime

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from reportpilot.core.database import Base
from reportpilot.core.timeutil import utcnow


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (Index("ix_deliveries_client_month", "client_id", "month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Logical key (client_id, month) instead of a report foreign key, so delivery stays
    # independent from the reports feature
    client_id: Mapped[int]
    month: Mapped[str] = mapped_column(String(7))
    channel: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    target: Mapped[str | None] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(String(2000))
    delivered_at: Mapped[datetime] = mapped_column(default=utcnow)
