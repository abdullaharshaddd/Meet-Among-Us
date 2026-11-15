"""Checks that run once when the backend starts. They only warn: a problem here should never stop the API."""

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.core import ml_client
from app.core.db import session_scope
from app.repositories import refresh_token_repository
from app.services import meeting_processing_service

logger = logging.getLogger("app.startup")


PURGE_EVERY_SECONDS = 60 * 60


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def run_startup_checks() -> None:
    check_database_is_migrated()
    check_ml_service_version()
    recover_interrupted_meetings()
    purge_expired_refresh_tokens()


def latest_migration() -> str:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))

    return ScriptDirectory.from_config(config).get_current_head()


def applied_migration() -> str | None:
    with session_scope() as db:
        return db.execute(text("select version_num from alembic_version")).scalar()


def check_database_is_migrated() -> None:
    """A database one migration behind makes the first request that touches a new table fail with a plain 500,
    which a browser reports as "Failed to fetch". Saying so at startup saves a long search."""
    try:
        applied = applied_migration()
    except Exception:  # noqa: BLE001 - no alembic_version table or no connection: the other checks will complain too
        logger.exception("Could not read which database migration is applied")

        return

    latest = latest_migration()

    if applied != latest:
        logger.warning(
            "DATABASE IS BEHIND: it is at migration %s, this code needs %s. Requests that use the newer tables will "
            "fail with a 500. Apply it with: cd backend && uv run alembic upgrade head",
            applied,
            latest,
        )


def check_ml_service_version() -> None:
    version = ml_client.ml_api_version()

    if version is None:
        logger.warning(
            "ML SERVICE: not reachable, or too old to report its version. Speech features (voice enrollment, "
            "speaker matching, transcripts, summaries) will fail until it is running from the latest code. "
            "Start it with: cd ml && uv run uvicorn ml.service:app --port 8500 --env-file .env"
        )
    elif version < ml_client.REQUIRED_ML_API_VERSION:
        logger.warning(
            "ML SERVICE IS OUTDATED: it reports API version %s, this backend needs %s or newer. Restart it from the "
            "latest code: cd ml && uv run uvicorn ml.service:app --port 8500 --env-file .env",
            version,
            ml_client.REQUIRED_ML_API_VERSION,
        )


def recover_interrupted_meetings() -> None:
    try:
        count = meeting_processing_service.recover_interrupted(session_scope)
    except Exception:  # noqa: BLE001 - startup must not fail because the database is slow or down
        logger.exception("Could not check for meetings interrupted by the last shutdown")

        return

    if count:
        logger.warning(
            "%s meeting(s) were still processing when the server stopped. They are marked failed and can be retried.",
            count,
        )


def purge_expired_refresh_tokens() -> int:
    try:
        with session_scope() as db:
            removed = refresh_token_repository.delete_expired(db, datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001 - housekeeping must never stop the server
        logger.exception("Could not purge expired refresh tokens")

        return 0

    if removed:
        logger.info("Removed %s expired refresh token(s).", removed)

    return removed


async def keep_purging_expired_tokens() -> None:
    """Runs for as long as the server does, so a server that is never restarted still cleans up."""
    while True:
        await asyncio.sleep(PURGE_EVERY_SECONDS)
        await asyncio.to_thread(purge_expired_refresh_tokens)
