import os
from pathlib import Path

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

# pydantic-settings reads backend/.env without putting it in os.environ, so the test URL has to be
# read from the file here. This must run before the app is imported, because the app reads
# DATABASE_URL at import time.
_env_file = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
# TEST_DB picks the database: "local" (default) is the Docker Postgres from docker-compose.test.yml, which is fast
# and disposable. "remote" uses TEST_DATABASE_URL (a separate Supabase project), which is slow and drops
# connections, so it is for when Docker is not available.
TEST_DB = (os.environ.get("TEST_DB") or _env_file.get("TEST_DB") or "local").lower()
LOCAL_TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL_LOCAL") or (
    "postgresql+psycopg://postgres:postgres@localhost:54329/meetamongus_test"
)

if TEST_DB == "remote":
    TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or _env_file.get("TEST_DATABASE_URL")
else:
    TEST_DATABASE_URL = LOCAL_TEST_DATABASE_URL

if TEST_DATABASE_URL:
    from app.core.db_projects import describe, same_project

    dev_url = os.environ.get("DATABASE_URL") or _env_file.get("DATABASE_URL") or ""

    if same_project(TEST_DATABASE_URL, dev_url):
        raise pytest.UsageError(
            "TEST_DATABASE_URL points at the same Supabase project as DATABASE_URL "
            f"({describe(TEST_DATABASE_URL)}). Use a separate project for tests."
        )

    # Point the app itself at the test database too, so no code path can reach the dev database
    # while tests run. Environment variables win over .env in pydantic-settings.
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    os.environ["DIRECT_URL"] = TEST_DATABASE_URL

from app.core import rate_limit
from app.core.db import get_db
from app.main import app
from app.models import Base


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    # TestClient reuses the same synthetic client IP for every test, so
    # without this, an earlier test's login/signup attempts would count
    # against a later test's rate-limit budget.
    rate_limit.reset()

# No Docker/testcontainers this phase — engine is created lazily so importing this
# conftest never fails; only tests that actually request `db` skip if it's unset.
_engine = create_engine(TEST_DATABASE_URL) if TEST_DATABASE_URL else None


def _add_new_meeting_statuses() -> None:
    # create_all never changes an enum that already exists, so a test database made before the recorder
    # needs the new values added. ADD VALUE cannot run inside a transaction, hence AUTOCOMMIT.
    with _engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        for value in ("lobby", "recording", "uploading", "ready_for_alignment"):
            connection.execute(text(f"ALTER TYPE meeting_status ADD VALUE IF NOT EXISTS '{value}'"))


def _add_text_roman() -> None:
    # create_all never adds a column to a table that exists, so a test database made before Roman Urdu lacks this one.
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE transcript_segments ADD COLUMN IF NOT EXISTS text_roman text"))


_checked_for_projects = False


def _rebuild_if_before_projects() -> None:
    """create_all never adds a column to a table that exists, so a test database made before projects has no
    meetings.project_id. Its data is throwaway, so the tables are dropped and made again, once per run."""
    global _checked_for_projects

    if _checked_for_projects:
        return

    with _engine.begin() as connection:
        has_meetings = connection.execute(text("select to_regclass('public.meetings')")).scalar() is not None
        has_project_id = connection.execute(
            text("select 1 from information_schema.columns where table_name = 'meetings' and column_name = 'project_id'")
        ).first()

        if has_meetings and not has_project_id:
            Base.metadata.drop_all(connection)

    _checked_for_projects = True


@pytest.fixture()
def db() -> Session:
    if _engine is None:
        pytest.skip("TEST_DATABASE_URL not set — see backend/.env.example")
    # voiceprints/enrollment_samples use pgvector's `vector` column type —
    # create_all fails against a fresh test DB without this. IF NOT EXISTS
    # makes re-running it every test cheap and harmless.
    # users.email and invites.email are CITEXT, which needs the same treatment.
    with _engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
    _rebuild_if_before_projects()
    Base.metadata.create_all(_engine)
    _add_new_meeting_statuses()
    _add_text_roman()
    connection = _engine.connect()
    transaction = connection.begin()
    # join_transaction_mode="create_savepoint": application code (repositories) calls
    # session.commit() as it normally would in a real request. Without this, that
    # commit would commit the *outer* connection-level transaction below, and
    # transaction.rollback() at teardown would no longer undo it — test data would
    # persist in the test database. This wraps each commit in a SAVEPOINT instead and
    # restarts it, so the outer rollback always undoes everything.
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db: Session) -> TestClient:
    # Overrides get_db so requests made through this client run inside the same
    # rolled-back transaction as the `db` fixture — every DB-touching test is
    # isolated and leaves no rows behind, without needing per-test cleanup code.
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
