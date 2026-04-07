from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest
from doubles import FailingSource, QueryCounter
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from reportpilot import registry  # noqa: F401  (registers every table on Base.metadata)
from reportpilot.bootstrap import Container, build_container
from reportpilot.core.config import Settings
from reportpilot.core.database import Base, make_engine, make_session_factory
from reportpilot.core.errors import PermanentSourceError
from reportpilot.features.clients import ClientCreate, ClientOut, ClientService
from reportpilot.features.pipeline import PipelineService
from reportpilot.features.sync import Dataset, MetricsSource
from reportpilot.features.sync.sources.mock import MockSource


@pytest.fixture
def engine() -> Iterator[Engine]:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return make_session_factory(engine)


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> ClientOut:
    return ClientService(session_factory).create(
        ClientCreate(name="Acme", gsc_site_url="sc-domain:acme.com", ga4_property_id="1")
    )


@pytest.fixture
def query_counter(engine: Engine) -> QueryCounter:
    return QueryCounter(engine)


@pytest.fixture
def demo_client_data() -> ClientCreate:
    return ClientCreate(
        name="Demo Client", gsc_site_url="sc-domain:example.com", ga4_property_id="123456789"
    )


@pytest.fixture
def failing_gsc() -> MetricsSource:
    # Permanent, so the retry policy gives up at once and tests never sleep
    return FailingSource(frozenset({Dataset.GSC_DAILY}), PermanentSourceError("GSC HTTP 403"))


@pytest.fixture
def make_container(tmp_path: Path) -> Iterator[Callable[..., Container]]:
    built: list[Container] = []

    def make(*, sources: list[MetricsSource] | None = None) -> Container:
        # _env_file=None keeps a developer's .env out of the tests
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            database_url="sqlite://",
            output_dir=tmp_path / "out",
        )
        container = build_container(
            settings,
            sources=sources if sources is not None else [MockSource()],
            create_tables=True,
        )
        built.append(container)
        return container

    yield make
    for container in built:
        container.engine.dispose()


@pytest.fixture
def pipeline_for() -> Callable[[Container, date], PipelineService]:
    def make(container: Container, today: date) -> PipelineService:
        return PipelineService(
            container.clients, container.sync, container.reports, container.delivery, today=today
        )

    return make
