from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Numeric GA4 property id, for example "123456789"
Ga4PropertyId = Annotated[str, Field(pattern=r"^\d+$", max_length=32)]


class ClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    gsc_site_url: str | None = Field(default=None, max_length=500)
    ga4_property_id: Ga4PropertyId | None = None
    report_email: str | None = Field(
        default=None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )

    @field_validator("gsc_site_url", "ga4_property_id", "report_email", mode="before")
    @classmethod
    def blank_to_none(cls, value: object) -> object:
        # A blank form field means "not set", not an empty identifier
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    gsc_site_url: str | None
    ga4_property_id: str | None
    report_email: str | None
    created_at: datetime
