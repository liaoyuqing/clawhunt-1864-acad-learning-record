"""Reproduce the PostgreSQL 16 evidence: fresh database, real migration chain, constraint tests.

Usage:
    python scripts/pg_evidence.py --database-url postgresql+psycopg://postgres@127.0.0.1:5432/postgres

Creates a throw-away database, runs alembic upgrade head / downgrade -1 / upgrade head
against it, dumps the schema objects the migration installed, then runs the test suite
against it. Logs land in docs/checks/.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import uuid

import sqlalchemy as sa
from sqlalchemy.engine import make_url

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
CHECKS = REPO_ROOT / "docs" / "checks"

SCHEMA_QUERY = """
SELECT c.conname AS constraint_name,
       c.contype AS constraint_type,
       pg_get_constraintdef(c.oid) AS definition
FROM pg_constraint c
JOIN pg_class t ON t.oid = c.conrelid
WHERE t.relname = 'acad_learning_record'
ORDER BY c.contype, c.conname
"""

INDEX_QUERY = """
SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename = 'acad_learning_record'
ORDER BY indexname
"""

COLUMN_QUERY = """
SELECT column_name, data_type, is_nullable, character_maximum_length
FROM information_schema.columns
WHERE table_name = 'acad_learning_record'
ORDER BY ordinal_position
"""


def run(argv, env):
    return subprocess.run(argv, cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False)


def dump(engine, title, query):
    lines = [f"-- {title}"]
    with engine.connect() as connection:
        rows = connection.execute(sa.text(query)).mappings().all()
    for row in rows:
        lines.append(" | ".join("" if v is None else str(v) for v in row.values()))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args()

    CHECKS.mkdir(parents=True, exist_ok=True)
    base = make_url(args.database_url)
    scratch = "acad_evidence_" + uuid.uuid4().hex[:10]

    admin = sa.create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(sa.text(f'CREATE DATABASE "{scratch}"'))
        target = base.set(database=scratch)
        target_str = target.render_as_string(hide_password=False)

        env = dict(os.environ)
        env["DATABASE_URL"] = target_str
        env.pop("TEST_DATABASE_URL", None)

        version_engine = sa.create_engine(target)
        try:
            with version_engine.connect() as connection:
                server_version = connection.exec_driver_sql("SHOW server_version").scalar()
        finally:
            version_engine.dispose()
        upgrade = run([sys.executable, "-m", "alembic", "upgrade", "head"], env)
        (CHECKS / "alembic-upgrade.log").write_text(
            f"$ createdb {scratch}\n"
            f"$ psql -c 'SHOW server_version' -> PostgreSQL {server_version}\n"
            f"$ DATABASE_URL=postgresql+psycopg://<host>/<db> python -m alembic upgrade head\n"
            + upgrade.stdout
            + upgrade.stderr
            + f"\nexit_code={upgrade.returncode}\n",
            encoding="utf-8",
        )
        print("upgrade", upgrade.returncode)

        probe = sa.create_engine(target)
        try:
            schema_report = (
                dump(probe, "columns", COLUMN_QUERY)
                + dump(probe, "constraints", SCHEMA_QUERY)
                + dump(probe, "indexes", INDEX_QUERY)
            )
        finally:
            probe.dispose()
        (CHECKS / "schema-postgres.log").write_text(schema_report, encoding="utf-8")

        downgrade = run([sys.executable, "-m", "alembic", "downgrade", "-1"], env)
        (CHECKS / "alembic-downgrade.log").write_text(
            "$ DATABASE_URL=postgresql+psycopg://<host>/<db> python -m alembic downgrade -1\n"
            + downgrade.stdout
            + downgrade.stderr
            + f"\nexit_code={downgrade.returncode}\n",
            encoding="utf-8",
        )
        print("downgrade", downgrade.returncode)

        restore = run([sys.executable, "-m", "alembic", "upgrade", "head"], env)
        print("re-upgrade", restore.returncode)

        env["TEST_DATABASE_URL"] = target_str
        env.pop("DATABASE_URL", None)
        pytest_run = run([sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider"], env)
        (CHECKS / "pytest-postgres.log").write_text(
            "$ TEST_DATABASE_URL=postgresql+psycopg://<host>/<db> python -m pytest -v\n"
            + pytest_run.stdout
            + pytest_run.stderr
            + f"\nexit_code={pytest_run.returncode}\n",
            encoding="utf-8",
        )
        print("pytest", pytest_run.returncode)
        ok = upgrade.returncode == downgrade.returncode == restore.returncode == pytest_run.returncode == 0
    finally:
        with admin.connect() as connection:
            connection.execute(sa.text(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)'))
        admin.dispose()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
