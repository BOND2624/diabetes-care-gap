"""Migrations read the same DATABASE_URL and table definitions as the app."""

from sqlalchemy import create_engine

import app.access.models  # noqa: F401  (registers the tables)
import app.outreach.models  # noqa: F401  (registers the tables)
from alembic import context
from app.core.config import get_settings
from app.core.database import Base

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
