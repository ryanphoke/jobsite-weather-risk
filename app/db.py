"""Database engine and session setup (SQLite for local use, PostgreSQL/PostGIS in Docker)."""

from __future__ import annotations

import logging
import warnings
from datetime import datetime, timezone

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Naive UTC timestamp: stored the same way in SQLite and PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def make_engine(url: str) -> tuple[Engine, sessionmaker]:
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"}:
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    from app import models  # noqa: F401  (registers tables)

    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    if engine.dialect.name == "postgresql":
        _setup_postgis(engine)


def _add_missing_columns(engine: Engine) -> None:
    """Tiny forward-only migration: add nullable columns that newer versions introduced.

    Enough for this project's additive changes without pulling in Alembic.
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            with warnings.catch_warnings():  # PostGIS "geometry" columns are unknown to SQLAlchemy
                warnings.simplefilter("ignore")
                existing = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                col_type = column.type.compile(dialect=engine.dialect)
                log.info("Adding column %s.%s", table.name, column.name)
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {col_type}'))


def _setup_postgis(engine: Engine) -> None:
    """Enable PostGIS if the server has it, and add an indexed geometry column for alerts."""
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    except Exception as exc:  # plain PostgreSQL without PostGIS installed
        log.warning("PostGIS not available (%s); spatial joins will run in Python", exc.__class__.__name__)
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE nws_alerts ADD COLUMN IF NOT EXISTS geom geometry(Geometry, 4326)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS nws_alerts_geom_idx ON nws_alerts USING GIST (geom)"))


def has_postgis(session: Session) -> bool:
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    cached = getattr(bind, "_has_postgis", None)
    if cached is None:
        cached = session.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'postgis'")).first() is not None
        bind._has_postgis = cached  # type: ignore[attr-defined]
    return cached
