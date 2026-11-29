"""Shared pytest fixtures: a real PostgreSQL 16 database built by the Alembic chain.

The table under test is created by ``alembic upgrade head`` (migrations/versions/
0001_create_acad_learning_record.py), never by ``Base.metadata.create_all``, so the
unique constraint and the CHECK constraints exercised by the tests are the ones the
migration actually installs.

Connection settings come from the ``TEST_DATABASE_URL`` environment variable, for
example ``postgresql+psycopg://postgres@<db-host>:5432/postgres``. Each test session
creates a throw-away database, migrates it, and drops it afterwards.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import sessionmaker

from tests.pg_env import database_url_pinned
from acad.services.crm_stub import InMemoryCrmClient
from acad.services.enrollment_stub import CourseSession, Enrollment

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_POSTGRES_MAJOR = 16


def _require_base_url() -> URL:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.exit(
            "TEST_DATABASE_URL is not set. These tests run against PostgreSQL 16, "
            "not SQLite. Example:\n"
            "  TEST_DATABASE_URL=postgresql+psycopg://postgres@<db-host>:5432/postgres "
            "python -m pytest -v",
            returncode=2,
        )
    url = make_url(raw)
    if url.get_backend_name() != "postgresql":
        pytest.exit(
            f"TEST_DATABASE_URL must point at PostgreSQL, got {url.drivername!r}.",
            returncode=2,
        )
    if not url.drivername.endswith("+psycopg") and not url.drivername.endswith("+psycopg2"):
        url = url.set(drivername="postgresql+psycopg")
    if not url.database:
        url = url.set(database="postgres")
    return url


def _admin_engine(base_url: URL) -> sa.Engine:
    """Engine on the maintenance database, used to CREATE/DROP the scratch database."""
    return sa.create_engine(
        base_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        poolclass=sa.pool.NullPool,
    )


def _create_scratch_database(base_url: URL) -> tuple[URL, str]:
    name = "acad_test_" + uuid.uuid4().hex[:12]
    admin = _admin_engine(base_url)
    try:
        with admin.connect() as connection:
            connection.execute(sa.text(f'CREATE DATABASE "{name}"'))
    finally:
        admin.dispose()
    return base_url.set(database=name), name


def _drop_scratch_database(base_url: URL, name: str) -> None:
    admin = _admin_engine(base_url)
    try:
        with admin.connect() as connection:
            connection.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


def _alembic_config(database_url: URL) -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.set_main_option(
        "sqlalchemy.url", database_url.render_as_string(hide_password=False)
    )
    return config


@pytest.fixture(scope="session")
def base_url() -> URL:
    return _require_base_url()


@pytest.fixture(scope="session")
def server_version(base_url) -> int:
    engine = sa.create_engine(base_url, poolclass=sa.pool.NullPool)
    try:
        with engine.connect() as connection:
            version_num = connection.scalar(sa.text("SHOW server_version_num"))
    finally:
        engine.dispose()
    return int(version_num) // 10000


@pytest.fixture(scope="session")
def migrated_url(base_url) -> URL:
    """A scratch database migrated with the real Alembic chain."""
    url, name = _create_scratch_database(base_url)
    try:
        with database_url_pinned():
            command.upgrade(_alembic_config(url), "head")
    except Exception:
        _drop_scratch_database(base_url, name)
        raise
    yield url
    _drop_scratch_database(base_url, name)


@pytest.fixture(scope="session")
def migrated_engine(migrated_url):
    eng = sa.create_engine(migrated_url)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture()
def engine(migrated_engine):
    """Live connection to the migrated schema; rows are cleared before each test."""
    with migrated_engine.connect() as connection:
        connection.execute(sa.text("TRUNCATE TABLE acad_learning_record"))
        connection.commit()
        yield connection


@pytest.fixture()
def db_session(migrated_engine):
    factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
    session = factory()
    try:
        session.execute(sa.text("TRUNCATE TABLE acad_learning_record"))
        session.commit()
        yield session
    finally:
        session.close()


@pytest.fixture()
def ids():
    return {
        "org_id": uuid.uuid4(),
        "site_id": uuid.uuid4(),
        "contact_id": uuid.uuid4(),
        "company_id": uuid.uuid4(),
        "course_id": uuid.uuid4(),
        "session_id": uuid.uuid4(),
        "enrollment_id": uuid.uuid4(),
        "employee_id": uuid.uuid4(),
    }


@pytest.fixture()
def crm(ids):
    return InMemoryCrmClient({ids["contact_id"]})


@pytest.fixture()
def course_session(ids):
    return CourseSession(
        id=ids["session_id"], course_id=ids["course_id"], duration_min=90
    )


@pytest.fixture()
def enrollment(ids):
    return Enrollment(
        id=ids["enrollment_id"],
        contact_id=ids["contact_id"],
        company_id=ids["company_id"],
        course_id=ids["course_id"],
        session_id=ids["session_id"],
    )

