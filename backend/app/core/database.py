"""Async SQLAlchemy 2.0 database engine, session management, and RLS tenant context."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session

from app.config.settings import Settings, get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class TenantSession(Session):
    """A session retains its verified identity across transaction boundaries."""


@event.listens_for(TenantSession, "after_begin")
def _apply_tenant(session, transaction, connection):  # type: ignore[no-untyped-def]
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": session.info.get("tenant_id", "")},
        )


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def init_engine(settings: Settings | None = None) -> AsyncEngine:
    global _engine, _session_factory
    cfg = settings or get_settings()
    cfg.ensure_local_dirs()

    is_sqlite = cfg.database_url.startswith("sqlite")
    kwargs: dict = {"echo": cfg.db_echo, "future": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_size"] = cfg.db_pool_size
        kwargs["max_overflow"] = cfg.db_max_overflow
        kwargs["pool_pre_ping"] = True

    _engine = create_async_engine(cfg.database_url, **kwargs)

    if is_sqlite:
        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _conn_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.close()

    _session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        sync_session_class=TenantSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return _engine


def get_engine() -> AsyncEngine:
    if _engine is None:
        return init_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """Apply transaction-local PostgreSQL RLS tenant setting (`SET LOCAL` equivalent).

    Safe across connection pool reuse because `is_local=true` scopes the setting
    strictly to the active transaction. Must be reapplied after commit/rollback.
    """
    previous = session.info.get("tenant_id")
    if previous and previous != tenant_id:
        raise ValueError("A session cannot switch tenant identity.")
    session.info["tenant_id"] = tenant_id
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": tenant_id},
        )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async DB session."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def create_all_tables() -> None:
    """Create schema tables for local development/tests (use Alembic migrations in staging/prod)."""
    from app import models  # noqa: F401

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "sqlite":
            await conn.run_sync(_add_sqlite_compatibility_columns)


def _add_sqlite_compatibility_columns(sync_conn) -> None:
    """Add columns introduced after older local databases were created."""
    from sqlalchemy import inspect, text

    inspector = inspect(sync_conn)
    table_columns = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in ("embeddings", "document_versions", "ingestion_jobs", "outbox_events")
        if table in inspector.get_table_names()
    }
    additions = {
        "embeddings": [
            ("provider", "VARCHAR(64) NOT NULL DEFAULT 'unknown'"),
            ("index_generation", "VARCHAR(64) NOT NULL DEFAULT 'v1'"),
        ],
        "document_versions": [
            ("index_generation", "VARCHAR(64) NOT NULL DEFAULT 'v1'"),
        ],
        "ingestion_jobs": [
            ("ownership_token", "VARCHAR(36)"),
        ],
        "outbox_events": [
            ("ownership_token", "VARCHAR(36)"),
            ("lease_expires_at", "DATETIME"),
        ],
    }
    for table, columns in additions.items():
        for name, ddl in columns:
            if name not in table_columns.get(table, set()):
                sync_conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


async def check_db_health() -> tuple[bool, str]:
    try:
        factory = get_session_factory()
        async with factory() as session:
            await session.execute(text("SELECT 1"))
        return True, "ok"
    except Exception:
        return False, "unavailable"


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
