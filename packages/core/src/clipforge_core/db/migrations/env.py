from alembic import context
from sqlalchemy import create_engine, pool

import clipforge_core.models  # noqa: F401  (registra as tabelas no metadata)
from clipforge_core.config import get_settings
from clipforge_core.db.base import Base

target_metadata = Base.metadata


def database_url() -> str:
    return (
        context.config.get_main_option("sqlalchemy.url")
        or get_settings().database_url.get_secret_value()
    )


def run_migrations_offline() -> None:
    context.configure(url=database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
