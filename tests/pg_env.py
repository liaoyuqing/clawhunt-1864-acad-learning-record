"""Helpers shared by the PostgreSQL test fixtures and the migration tests."""
from __future__ import annotations

import contextlib
import os


@contextlib.contextmanager
def database_url_pinned():
    """Hide DATABASE_URL so migrations/env.py honours the URL the caller pins.

    migrations/env.py lets the DATABASE_URL environment variable win over
    alembic.ini, which is what production wants. The tests choose their target
    database per run, so the variable is masked while alembic runs.
    """
    saved = os.environ.pop("DATABASE_URL", None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ["DATABASE_URL"] = saved
