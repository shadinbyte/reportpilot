from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from reportpilot.core.database import Base
from reportpilot.core.timeutil import utcnow


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    # Slug is the safe [a-z0-9-] form of the name, it ends up in file paths
    slug: Mapped[str] = mapped_column(String(200), unique=True)
    gsc_site_url: Mapped[str | None] = mapped_column(String(500))
    ga4_property_id: Mapped[str | None] = mapped_column(String(32))
    report_email: Mapped[str | None] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
