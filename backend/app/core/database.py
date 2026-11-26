"""Database engine, session and the columns every table shares."""

from collections.abc import Iterator
from datetime import UTC, datetime
from enum import StrEnum
from functools import lru_cache
from uuid import uuid4

from fastapi import Depends
from sqlalchemy import DateTime, Enum, ForeignKey, String, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    declared_attr,
    mapped_column,
    sessionmaker,
)

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    return datetime.now(UTC)


def as_utc(moment: datetime) -> datetime:
    """SQLite drops the timezone when it stores a time; PostgreSQL keeps it. Both hold UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def new_id() -> str:
    return str(uuid4())


def enum_column(enum_class: type[StrEnum]) -> Enum:
    """Store the enum value as text with a CHECK, so new values need only a migration."""
    return Enum(
        enum_class,
        native_enum=False,
        create_constraint=True,
        length=40,
        name=f"ck_{enum_class.__name__.lower()}",
        values_callable=lambda members: [member.value for member in members],
    )


class AuditColumns:
    """`updated_by` and `updated_at`, present on every table."""

    @declared_attr
    def updated_by(cls) -> Mapped[str | None]:
        return mapped_column(String(36), ForeignKey("app_users.user_id"), nullable=True)

    @declared_attr
    def updated_at(cls) -> Mapped[datetime]:
        return mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


def stamp(row: AuditColumns, actor_id: str | None) -> None:
    """The one place `updated_by` and `updated_at` are set, from the signed-in user."""
    row.updated_by = actor_id
    row.updated_at = utc_now()


@lru_cache
def get_engine() -> Engine:
    # pre_ping replaces connections the database closed (restart, failover, idle timeout)
    # instead of failing the request that happens to draw one from the pool.
    url = get_settings().database_url
    # SQLite: a live conversation's agent may use the request's connection from the live-call
    # thread while that request waits for it (never both at once; see conversation/live).
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


def get_db() -> Iterator[Session]:
    """One session per request: commit on success, roll everything back on any error.

    Always use it through DbDependency. Its function scope commits before the response is
    sent, so a client's next request sees its own write and a failed commit is reported.
    """
    session = sessionmaker(bind=get_engine(), expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DbDependency = Depends(get_db, scope="function")
