from alembic import context

from reportpilot import registry  # noqa: F401  (registers every table on Base.metadata)
from reportpilot.core.config import get_settings
from reportpilot.core.database import Base, make_engine

# Autogenerate compares the live database with this metadata
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    # Offline mode emits SQL without a connection
    context.configure(
        url=get_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(get_settings().database_url)
    with engine.connect() as connection:
        # Batch mode is required for ALTER on SQLite, compare_type catches column type changes
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
