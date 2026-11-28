"""Deleting a project or a meeting: who may, when, and what goes with it (ADR-0036)."""

import logging
import uuid
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core import storage, storage_keys
from app.models.meeting import Meeting, MeetingStatus
from app.models.project import Project
from app.models.recording import AudioChunk, BeaconKind, BeaconPlay, RecordingTrack
from tests.meeting_helpers import World, _auth, _user_id, world  # noqa: F401 - world is a fixture
from tests.test_projects import Room, room  # noqa: F401 - room is a fixture


def _add_recording(db: Session, meeting: dict, user: dict, key: str | None = None) -> str:
    """One track with one chunk and one beacon play, written straight to the database."""
    meeting_id, user_id = uuid.UUID(meeting["id"]), uuid.UUID(_user_id(user))
    row = db.get(Meeting, meeting_id)
    key = key or storage_keys.chunk_key(row.workspace_id, row.project_id, meeting_id, user_id, 0)
    track = RecordingTrack(meeting_id=meeting_id, user_id=user_id)
    db.add(track)
    db.flush()
    db.add(AudioChunk(track_id=track.id, sequence=0, audio_key=key, duration_sec=30.0, size_bytes=10, checksum="a" * 64))
    db.add(BeaconPlay(meeting_id=meeting_id, kind=BeaconKind.START, played_at_device_clock=datetime.now(timezone.utc)))
    db.flush()

    return key


def _set_status(db: Session, meeting: dict, status: MeetingStatus) -> None:
    db.get(Meeting, uuid.UUID(meeting["id"])).status = status
    db.flush()


def _archive(room: Room, project: dict) -> None:
    assert room.client.post(f"/projects/{project['id']}/archive", headers=_auth(room.owner)).status_code == 200


def _delete(room: Room, who: dict, url: str):
    return room.client.delete(url, headers=_auth(who))


# --- projects ----------------------------------------------------------------------------------


def test_a_project_must_be_archived_before_it_can_be_deleted(room: Room, world: World) -> None:
    response = _delete(room, room.owner, f"/projects/{room.project['id']}")

    assert response.status_code == 409
    assert world.deleted_prefixes == []


def test_only_owner_and_admin_delete_projects_and_outsiders_get_404(room: Room, world: World) -> None:
    _archive(room, room.project)
    url = f"/projects/{room.project['id']}"

    assert _delete(room, room.lead, url).status_code == 403
    assert _delete(room, room.inside, url).status_code == 403
    assert _delete(room, room.outside, url).status_code == 404
    assert room.get(room.owner, url).status_code == 200


def test_deleting_a_project_removes_everything_in_it_and_its_files(room: Room, world: World, db: Session) -> None:
    meeting = room.meeting(room.lead)
    chunk_key = _add_recording(db, meeting, room.lead)

    # A second meeting whose chunk is still on the layout from before projects.
    old_meeting = room.meeting(room.lead)
    old_key = f"meetings/{old_meeting['id']}/{_user_id(room.lead)}/chunk_0.aac"
    _add_recording(db, old_meeting, room.lead, key=old_key)
    _archive(room, room.project)

    response = _delete(room, room.admin, f"/projects/{room.project['id']}")

    assert response.status_code == 204, response.text
    project_id = uuid.UUID(room.project["id"])
    assert db.get(Project, project_id) is None
    assert db.scalar(sa.select(sa.func.count(Meeting.id)).where(Meeting.project_id == project_id)) == 0
    assert db.scalar(sa.select(sa.func.count(RecordingTrack.id))) == 0
    assert db.scalar(sa.select(sa.func.count(AudioChunk.id))) == 0
    assert db.scalar(sa.select(sa.func.count(BeaconPlay.id))) == 0
    members = sa.text("select count(*) from project_members where project_id = :p")
    assert db.scalar(members, {"p": project_id}) == 0
    assert room.get(room.owner, f"/projects/{room.project['id']}").status_code == 404

    workspace_id = uuid.UUID(room.workspace["id"])
    assert storage_keys.project_prefix(workspace_id, project_id) in world.deleted_prefixes
    assert chunk_key in world.deleted_keys
    assert old_key in world.deleted_keys


def test_other_projects_are_untouched(room: Room, world: World) -> None:
    other = room.create_project("Gemini", lead=room.lead)
    keep = room.meeting(room.lead, project=other)
    _archive(room, room.project)

    assert _delete(room, room.owner, f"/projects/{room.project['id']}").status_code == 204
    assert room.get(room.owner, f"/meetings/{keep['id']}").status_code == 200


def test_a_project_with_a_meeting_being_recorded_cannot_be_deleted(room: Room, world: World, db: Session) -> None:
    meeting = room.meeting(room.lead)
    _set_status(db, meeting, MeetingStatus.RECORDING)
    _archive(room, room.project)

    assert _delete(room, room.owner, f"/projects/{room.project['id']}").status_code == 409
    assert db.get(Project, uuid.UUID(room.project["id"])) is not None


# --- meetings ----------------------------------------------------------------------------------


def test_the_host_and_a_workspace_admin_can_delete_a_meeting(room: Room, world: World, db: Session) -> None:
    mine = room.meeting(room.lead)
    theirs = room.meeting(room.lead)
    key = _add_recording(db, mine, room.lead)

    assert _delete(room, room.lead, f"/meetings/{mine['id']}").status_code == 204
    assert _delete(room, room.admin, f"/meetings/{theirs['id']}").status_code == 204
    assert room.get(room.owner, f"/meetings/{mine['id']}").status_code == 404
    assert db.scalar(sa.select(sa.func.count(AudioChunk.id))) == 0
    assert db.scalar(sa.select(sa.func.count(BeaconPlay.id))) == 0
    assert key in world.deleted_keys

    project = db.get(Project, uuid.UUID(room.project["id"]))
    prefix = storage_keys.meeting_prefix(project.workspace_id, project.id, uuid.UUID(mine["id"]))
    assert prefix in world.deleted_prefixes
    assert storage_keys.old_meeting_prefix(uuid.UUID(mine["id"])) in world.deleted_prefixes


def test_a_non_host_lead_cannot_delete_and_outsiders_get_404(room: Room, world: World) -> None:
    meeting = room.meeting(room.inside)
    url = f"/meetings/{meeting['id']}"

    assert _delete(room, room.lead, url).status_code == 403
    assert _delete(room, room.outside, url).status_code == 404
    assert room.get(room.owner, url).status_code == 200


@pytest.mark.parametrize(
    "status",
    [MeetingStatus.RECORDING, MeetingStatus.UPLOADING, MeetingStatus.READY_FOR_ALIGNMENT, MeetingStatus.PROCESSING],
)
def test_a_meeting_cannot_be_deleted_while_it_is_busy(room: Room, world: World, db: Session, status) -> None:
    meeting = room.meeting(room.lead)
    _set_status(db, meeting, status)

    assert _delete(room, room.owner, f"/meetings/{meeting['id']}").status_code == 409
    assert world.deleted_prefixes == []


def test_a_finished_meeting_can_be_deleted(room: Room, world: World, db: Session) -> None:
    meeting = room.meeting(room.lead)
    _set_status(db, meeting, MeetingStatus.DONE)

    assert _delete(room, room.lead, f"/meetings/{meeting['id']}").status_code == 204


# --- storage failure ---------------------------------------------------------------------------


def test_a_storage_failure_still_deletes_the_rows_and_logs_the_leftover_prefix(
    room: Room, world: World, db: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    meeting = room.meeting(room.lead)

    def broken(prefix: str) -> int:
        raise RuntimeError("R2 is down")

    monkeypatch.setattr(storage, "delete_prefix", broken)

    with caplog.at_level(logging.ERROR):
        response = _delete(room, room.lead, f"/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert db.get(Meeting, uuid.UUID(meeting["id"])) is None
    assert any("R2 leftover" in record.getMessage() and meeting["id"] in record.getMessage() for record in caplog.records)
