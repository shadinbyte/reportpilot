from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Every value comes from REPORTPILOT_* env vars, or from a local .env file
    model_config = SettingsConfigDict(
        env_prefix="REPORTPILOT_",
        env_file=".env",
        extra="ignore",
        # Without this, passing google_credentials_path=... would be silently ignored,
        # because that field is only reachable through its Google alias
        populate_by_name=True,
    )

    # Storage
    database_url: str = "sqlite:///./reportpilot.db"

    # Data source
    source: Literal["google", "mock"] = "mock"
    # Google's standard variable name, so it has no REPORTPILOT_ prefix
    google_credentials_path: Path | None = Field(
        default=None, validation_alias="GOOGLE_APPLICATION_CREDENTIALS"
    )
    sync_window_days: int = Field(default=7, ge=1, le=90)

    # Resilience
    request_timeout_s: float = Field(default=30.0, gt=0)
    retry_max_attempts: int = Field(default=5, ge=1)
    retry_base_delay_s: float = Field(default=1.0, gt=0)
    retry_max_delay_s: float = Field(default=60.0, gt=0)
    gsc_queries_per_minute: int = Field(default=600, ge=1)

    # Delivery
    output_dir: Path = Path("./out")
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    # SecretStr keeps the password out of repr() and logs
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None

    # Logging
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    # Cached so the environment is read once per process
    return Settings()
