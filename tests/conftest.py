"""Shared pytest fixtures: in-memory SQLite database and fake domain objects."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from acad.db.base import Base
from acad.models import acad_learning_record  # noqa: F401  (register the table)
from acad.services.crm_stub import InMemoryCrmClient
from acad.services.enrollment_stub import CourseSession, Enrollment


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture()
def db_session(engine):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
        session.rollback()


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
