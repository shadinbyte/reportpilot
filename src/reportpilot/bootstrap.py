from dataclasses import dataclass

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from reportpilot import registry  # noqa: F401  (registers all tables)
from reportpilot.core.config import Settings
from reportpilot.core.database import Base, make_engine, make_session_factory
from reportpilot.core.resilience.rate_limit import TokenBucket
from reportpilot.core.resilience.retry import RetryPolicy
from reportpilot.features.clients import ClientService
from reportpilot.features.delivery import DeliveryChannel, DeliveryService
from reportpilot.features.delivery.channels.email import EmailChannel
from reportpilot.features.delivery.channels.file import FileChannel
from reportpilot.features.pipeline import PipelineService
from reportpilot.features.reports import ReportService
from reportpilot.features.sync import Dataset, MetricsSource, SyncService


@dataclass(slots=True)
class Container:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    clients: ClientService
    sync: SyncService
    reports: ReportService
    delivery: DeliveryService
    pipeline: PipelineService


def _build_sources(settings: Settings) -> list[MetricsSource]:
    if settings.source == "mock":
        from reportpilot.features.sync.sources.mock import MockSource

        return [MockSource()]
    # Google imports stay lazy so mock mode works without credentials, network or the libraries
    import google_auth_httplib2
    import httplib2
    from google.analytics.data_v1beta import BetaAnalyticsDataClient
    from googleapiclient.discovery import build

    from reportpilot.features.sync.sources.auth import (
        GA4_SCOPE,
        GSC_SCOPE,
        load_credentials,
    )
    from reportpilot.features.sync.sources.ga4 import Ga4Source
    from reportpilot.features.sync.sources.gsc import GscSource

    path = settings.google_credentials_path
    # The timeout lives on the HTTP object, otherwise a stuck call could hang forever
    gsc_http = google_auth_httplib2.AuthorizedHttp(
        load_credentials(path, [GSC_SCOPE]),
        http=httplib2.Http(timeout=settings.request_timeout_s),
    )
    gsc_service = build("searchconsole", "v1", http=gsc_http, cache_discovery=False)
    ga4_client = BetaAnalyticsDataClient(credentials=load_credentials(path, [GA4_SCOPE]))
    return [
        GscSource(gsc_service),
        Ga4Source(ga4_client, timeout_s=settings.request_timeout_s),
    ]


def _build_channels(settings: Settings) -> list[DeliveryChannel]:
    # File delivery is always on, email only when SMTP is fully configured
    channels: list[DeliveryChannel] = [FileChannel(settings.output_dir)]
    if settings.smtp_host and settings.smtp_from:
        password = settings.smtp_password.get_secret_value() if settings.smtp_password else None
        channels.append(
            EmailChannel(
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_from,
                settings.smtp_username,
                password,
                timeout_s=settings.request_timeout_s,
            )
        )
    return channels


def build_gsc_limiter(queries_per_minute: int) -> TokenBucket:
    # Search Console is limited per minute, so the bucket refills at that rate per second.
    # Capacity is at least one token, otherwise a low limit would block acquire() forever.
    per_second = queries_per_minute / 60
    return TokenBucket(per_second, capacity=max(1.0, per_second))


def build_container(
    settings: Settings,
    *,
    sources: list[MetricsSource] | None = None,
    channels: list[DeliveryChannel] | None = None,
    create_tables: bool = False,
) -> Container:
    engine = make_engine(settings.database_url)
    if create_tables:
        # Tests and quick demos only. Real databases use Alembic migrations.
        Base.metadata.create_all(engine)
    factory = make_session_factory(engine)

    policy = RetryPolicy(
        settings.retry_max_attempts, settings.retry_base_delay_s, settings.retry_max_delay_s
    )
    limiters = {Dataset.GSC_DAILY: build_gsc_limiter(settings.gsc_queries_per_minute)}

    clients = ClientService(factory)
    sync = SyncService(
        factory,
        sources if sources is not None else _build_sources(settings),
        policy=policy,
        limiters=limiters,
    )
    reports = ReportService(factory)
    delivery = DeliveryService(
        factory, channels if channels is not None else _build_channels(settings)
    )
    return Container(
        settings,
        engine,
        factory,
        clients,
        sync,
        reports,
        delivery,
        PipelineService(clients, sync, reports, delivery),
    )
