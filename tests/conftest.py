"""Shared pytest fixtures for Phase 1 and Phase 2 tests.

Uses TEST_DATABASE_URL (PostgreSQL 16) when TWIGGY_USE_POSTGRES=1 is set and reachable.
Otherwise falls back to an isolated in-memory SQLite engine (StaticPool + FK enforcement)
so schema constraints, auth flows, token validation, and isolation tests run locally
without PostgreSQL booted. Never claim PostgreSQL integration verified unless run with
TWIGGY_USE_POSTGRES=1 against a real PostgreSQL 16 database.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("APP_ENV", "test")

from app.config import Settings
from app.db import models  # noqa: F401 - register models on Base.metadata
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"


def _enable_sqlite_fks(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture()
def test_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        jwt_secret=secrets.token_urlsafe(48),
        jwt_algorithm="HS256",
        jwt_expire_minutes=60,
        enable_eval_token=True,
        tax_rate_bps=0,
        delivery_fee_paise=0,
    )


@pytest.fixture()
def db_engine() -> Generator[Engine, None, None]:
    use_postgres = os.getenv("TWIGGY_USE_POSTGRES", "0") == "1"
    if use_postgres:
        db_url = os.getenv(
            "TEST_DATABASE_URL",
            "postgresql+psycopg://twiggy:twiggy_local_dev@localhost:5432/twiggy_test",
        )
        engine = create_engine(db_url, pool_pre_ping=True, future=True)
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        try:
            yield engine
        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()
    else:
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        event.listen(engine, "connect", _enable_sqlite_fks)
        Base.metadata.create_all(engine)
        try:
            yield engine
        finally:
            engine.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    factory = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def api_client(db_engine: Engine, test_settings: Settings) -> Generator[TestClient, None, None]:
    factory = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    app = create_app(test_settings)

    def _override_get_db() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def data_dir() -> Path:
    return DATA_DIR
