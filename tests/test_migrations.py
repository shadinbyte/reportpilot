from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from reportpilot.core.config import get_settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def alembic_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Config, Path]]:
    db = tmp_path / "migrate.db"
    monkeypatch.setenv("REPORTPILOT_DATABASE_URL", f"sqlite:///{db}")
    # Settings are cached per process, so drop the cache before and after
    get_settings.cache_clear()
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    yield config, db
    get_settings.cache_clear()


def test_migrations_are_in_sync_with_the_models(alembic_config: tuple[Config, Path]) -> None:
    config, _ = alembic_config
    command.upgrade(config, "head")
    # Raises CommandError if a model changed without a matching migration
    command.check(config)
