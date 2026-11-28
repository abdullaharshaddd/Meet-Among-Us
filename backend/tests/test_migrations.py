"""Guards against the models and the migrations drifting apart, which only shows up as a 500 on a real database.
Runs offline: it renders the migrations to SQL and never connects."""

import io
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.models import Base
from app.models.meeting import MeetingStatus
from app import startup

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _all_migrations_as_sql() -> str:
    output = io.StringIO()
    config = Config(str(BACKEND_ROOT / "alembic.ini"), output_buffer=output)
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    command.upgrade(config, "base:head", sql=True)

    return output.getvalue()


def test_there_is_a_single_migration_head() -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))

    from alembic.script import ScriptDirectory

    assert len(ScriptDirectory.from_config(config).get_heads()) == 1


def test_the_migrations_create_every_table_the_models_have() -> None:
    sql = _all_migrations_as_sql()
    missing = [name for name in Base.metadata.tables if f"CREATE TABLE {name} " not in sql]

    assert missing == [], f"No migration creates: {missing}"


def test_the_migrations_know_every_meeting_status_the_code_can_set() -> None:
    sql = _all_migrations_as_sql()
    missing = [status.value for status in MeetingStatus if f"'{status.value}'" not in sql]

    assert missing == [], f"No migration adds these meeting statuses: {missing}"


def test_new_meeting_statuses_are_added_outside_a_transaction() -> None:
    sql = _all_migrations_as_sql()
    commit_before_alter = sql.index("COMMIT;") < sql.index("ALTER TYPE meeting_status ADD VALUE IF NOT EXISTS 'lobby'")

    assert commit_before_alter


def test_an_out_of_date_database_gets_a_clear_warning(monkeypatch, caplog) -> None:
    import logging

    monkeypatch.setattr(startup, "applied_migration", lambda: "5b9ad24f5c5e")
    monkeypatch.setattr(startup, "latest_migration", lambda: "c4e1a7d92b30")

    with caplog.at_level(logging.WARNING, logger="app.startup"):
        startup.check_database_is_migrated()

    assert "DATABASE IS BEHIND" in caplog.text and "alembic upgrade head" in caplog.text


def test_an_up_to_date_database_is_silent(monkeypatch, caplog) -> None:
    import logging

    monkeypatch.setattr(startup, "applied_migration", lambda: "c4e1a7d92b30")
    monkeypatch.setattr(startup, "latest_migration", lambda: "c4e1a7d92b30")

    with caplog.at_level(logging.WARNING, logger="app.startup"):
        startup.check_database_is_migrated()

    assert caplog.text == ""
