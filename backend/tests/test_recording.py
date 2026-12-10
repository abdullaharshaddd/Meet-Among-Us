import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.models.meeting import ConsentRecord
from app.models.recording import AudioChunk
from app.models.user import EnrollmentStatus, User
from tests.meeting_helpers import (
    World,
    _attendee,
    _auth,
    _create_meeting,
    _everyone_consents,
    _join,
    _signup,
    _user_id,
    _workspace,
    world,  # noqa: F401 - a fixture, pytest finds it by name
)


def _enroll(db, tokens: dict) -> None:
    db.execute(update(User).where(User.id == uuid.UUID(_user_id(tokens))).values(enrollment_status=EnrollmentStatus.COMPLETE))
    db.flush()


def _chunk(sequence: int, sha: str = "a" * 64) -> dict:
    return {"sequence": sequence, "duration_sec": 30.0, "size_bytes": 1000, "sha256": sha}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _post(client: TestClient, tokens: dict, meeting: dict, path: str, body: dict | None = None):
    return client.post(f"/meetings/{meeting['id']}/{path}", json=body or {}, headers=_auth(tokens))


def _lobby(client: TestClient, db):
    """A host and Sara, both enrolled, everyone consented, host started the lobby. Sara has not joined yet."""
    host = _signup(client, "Host")
    sara = _signup(client, "Sara")
    _enroll(db, host)
    _enroll(db, sara)
    workspace = _workspace(client, host)
    _join(client, workspace, sara)
    meeting = _create_meeting(client, host, workspace, [sara])
    _everyone_consents(client, meeting, host, {"Sara": sara})
    assert _post(client, host, meeting, "start").status_code == 200

    return host, sara, meeting


def _recording(client: TestClient, db):
    """Both phones joined and reported recording."""
    host, sara, meeting = _lobby(client, db)
    assert _post(client, sara, meeting, "join").status_code == 200
    assert _post(client, host, meeting, "begin-recording").status_code == 200
    assert _post(client, host, meeting, "recording-started").status_code == 200
    assert _post(client, sara, meeting, "recording-started").status_code == 200

    return host, sara, meeting


def _ended(client: TestClient, db):
    host, sara, meeting = _recording(client, db)
    assert _post(client, host, meeting, "end").status_code == 200

    return host, sara, meeting


def _upload_all(client: TestClient, tokens: dict, meeting: dict, count: int) -> None:
    for number in range(count):
        assert _post(client, tokens, meeting, "chunks/upload-url", _chunk(number)).status_code == 200
        assert _post(client, tokens, meeting, f"chunks/{number}/confirm").status_code == 200


def _status(client: TestClient, tokens: dict, meeting: dict) -> str:
    return client.get(f"/meetings/{meeting['id']}/status", headers=_auth(tokens)).json()["status"]


# --- start and join ----------------------------------------------------------------------------


def test_start_opens_the_lobby_for_an_enrolled_host_after_consent(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)

    assert _status(client, host, meeting) == "lobby"
    tracks = client.get(f"/meetings/{meeting['id']}/tracks", headers=_auth(host)).json()
    host_row = next(p for p in tracks["participants"] if p["is_host"])
    sara_row = next(p for p in tracks["participants"] if p["name"] == "Sara")

    assert host_row["track_status"] == "joined"
    assert sara_row["track_id"] is None


def test_only_the_host_can_start_and_the_host_must_be_enrolled_and_consented(client: TestClient, db) -> None:
    host = _signup(client, "Host")
    sara = _signup(client, "Sara")
    _enroll(db, sara)
    _enroll(db, host)
    workspace = _workspace(client, host)
    _join(client, workspace, sara)
    meeting = _create_meeting(client, host, workspace, [sara])

    assert _post(client, sara, meeting, "start").status_code == 403
    assert "consent" in _post(client, host, meeting, "start").json()["detail"].lower()

    _everyone_consents(client, meeting, host, {"Sara": sara})
    db.execute(update(User).where(User.id == uuid.UUID(_user_id(host))).values(enrollment_status=EnrollmentStatus.NOT_STARTED))
    db.flush()
    not_enrolled = _post(client, host, meeting, "start")

    assert not_enrolled.status_code == 409
    assert "enrollment" in not_enrolled.json()["detail"].lower()

    _enroll(db, host)

    assert _post(client, host, meeting, "start").status_code == 200
    assert _post(client, host, meeting, "start").status_code == 409


def test_join_needs_enrollment(client: TestClient, db) -> None:
    host = _signup(client, "Host")
    sara = _signup(client, "Sara")
    _enroll(db, host)
    workspace = _workspace(client, host)
    _join(client, workspace, sara)
    meeting = _create_meeting(client, host, workspace, [sara])
    _everyone_consents(client, meeting, host, {"Sara": sara})
    _post(client, host, meeting, "start")

    refused = _post(client, sara, meeting, "join")

    assert refused.status_code == 409
    assert "enrollment" in refused.json()["detail"].lower()

    _enroll(db, sara)

    assert _post(client, sara, meeting, "join").status_code == 200


def test_join_needs_the_persons_own_consent(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    saras_attendee = _attendee(meeting, "Sara")
    db.execute(update(ConsentRecord).where(ConsentRecord.attendee_id == uuid.UUID(saras_attendee["id"])).values(granted=False))
    db.flush()

    refused = _post(client, sara, meeting, "join")

    assert refused.status_code == 409
    assert "agreed" in refused.json()["detail"].lower()


def test_joining_twice_gives_the_same_track_and_a_stranger_gets_404(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    outsider = _signup(client, "Outsider")

    first = _post(client, sara, meeting, "join").json()
    second = _post(client, sara, meeting, "join").json()

    assert first["track_id"] == second["track_id"]
    assert _post(client, outsider, meeting, "join").status_code == 404


def test_nobody_can_join_after_recording_begins(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    _post(client, host, meeting, "begin-recording")

    late = _post(client, sara, meeting, "join")

    assert late.status_code == 409
    assert "too late" in late.json()["detail"].lower()


# --- begin, beacon, end ------------------------------------------------------------------------


def test_only_the_host_can_begin_and_end(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    _post(client, sara, meeting, "join")

    assert _post(client, sara, meeting, "begin-recording").status_code == 403
    assert _post(client, host, meeting, "begin-recording").status_code == 200
    assert _post(client, sara, meeting, "end").status_code == 403
    assert _post(client, host, meeting, "end").status_code == 200


def test_everyone_recording_turns_true_only_when_every_joined_phone_reports_in(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    _post(client, sara, meeting, "join")
    _post(client, host, meeting, "begin-recording")
    _post(client, host, meeting, "recording-started")

    def everyone_recording() -> bool:
        return client.get(f"/meetings/{meeting['id']}/tracks", headers=_auth(host)).json()["everyone_recording"]

    assert everyone_recording() is False

    _post(client, sara, meeting, "recording-started")

    assert everyone_recording() is True


def test_only_the_host_can_report_a_beacon_and_all_three_kinds_are_accepted(client: TestClient, db) -> None:
    host, sara, meeting = _recording(client, db)

    refused = _post(client, sara, meeting, "beacon", {"kind": "manual", "played_at": _now()})

    assert refused.status_code == 403

    for kind in ("start", "manual", "end"):
        response = _post(client, host, meeting, "beacon", {"kind": kind, "played_at": _now()})

        assert response.status_code == 201, response.text
        assert response.json()["kind"] == kind

    assert _post(client, host, meeting, "beacon", {"kind": "wrong", "played_at": _now()}).status_code == 422


def test_a_beacon_is_refused_outside_recording(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)

    assert _post(client, host, meeting, "beacon", {"kind": "start", "played_at": _now()}).status_code == 409


def test_ending_skips_a_phone_that_never_reported_recording(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    _post(client, sara, meeting, "join")
    _post(client, host, meeting, "begin-recording")
    _post(client, host, meeting, "recording-started")
    ended = _post(client, host, meeting, "end").json()
    sara_row = next(p for p in ended["participants"] if p["name"] == "Sara")

    assert sara_row["track_status"] == "skipped"
    assert ended["meeting_status"] == "uploading"


# --- uploading chunks --------------------------------------------------------------------------


def test_chunk_uploads_open_only_after_the_meeting_ends(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _recording(client, db)

    assert _post(client, sara, meeting, "chunks/upload-url", _chunk(0)).status_code == 409


def test_the_key_uses_the_user_id_from_the_token(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)

    response = _post(client, sara, meeting, "chunks/upload-url", _chunk(3)).json()

    # The project layout (ADR-0035): workspace, project, meeting, then raw/{user}/chunk_{index:05d}.aac.
    assert response["audio_key"] == (
        f"workspaces/{meeting['workspace_id']}/projects/{meeting['project_id']}/meetings/{meeting['id']}"
        f"/raw/{_user_id(sara)}/chunk_00003.aac"
    )
    assert response["upload_url"] == f"https://r2.test/{response['audio_key']}"
    assert response["already_uploaded"] is False


def test_uploading_the_same_chunk_twice_keeps_one_row_and_skips_the_second_upload(
    client: TestClient, db, world: World
) -> None:
    host, sara, meeting = _ended(client, db)

    _post(client, sara, meeting, "chunks/upload-url", _chunk(0))
    # Asking again before the PUT was confirmed hands out a fresh URL, because the file may never have arrived.
    again = _post(client, sara, meeting, "chunks/upload-url", _chunk(0)).json()

    assert again["upload_url"] is not None

    _post(client, sara, meeting, "chunks/0/confirm")
    done = _post(client, sara, meeting, "chunks/upload-url", _chunk(0)).json()

    assert done["already_uploaded"] is True
    assert done["upload_url"] is None
    assert len(db.scalars(select(AudioChunk)).all()) == 1


def test_a_chunk_with_different_content_replaces_the_old_one(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _post(client, sara, meeting, "chunks/upload-url", _chunk(0))
    _post(client, sara, meeting, "chunks/0/confirm")

    replaced = _post(client, sara, meeting, "chunks/upload-url", _chunk(0, sha="b" * 64)).json()

    assert replaced["already_uploaded"] is False
    assert replaced["upload_url"] is not None
    assert len(db.scalars(select(AudioChunk)).all()) == 1


def test_confirming_a_chunk_that_is_not_in_storage_is_refused(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _post(client, sara, meeting, "chunks/upload-url", _chunk(0))
    world.object_size = None

    refused = _post(client, sara, meeting, "chunks/0/confirm")

    assert refused.status_code == 409


def test_finish_lists_the_missing_chunks(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _upload_all(client, sara, meeting, 2)

    refused = _post(client, sara, meeting, "chunks/finish", {"total_chunks": 4})

    assert refused.status_code == 409
    assert refused.json()["missing"] == [2, 3]
    assert "2 chunk" in refused.json()["detail"]


def test_a_chunk_that_was_asked_for_but_never_confirmed_counts_as_missing(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _post(client, sara, meeting, "chunks/upload-url", _chunk(0))

    refused = _post(client, sara, meeting, "chunks/finish", {"total_chunks": 1})

    assert refused.status_code == 409
    assert refused.json()["missing"] == [0]


# --- skipping and being ready ------------------------------------------------------------------


def test_the_meeting_is_ready_only_when_everyone_has_finished(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _upload_all(client, host, meeting, 2)

    host_done = _post(client, host, meeting, "chunks/finish", {"total_chunks": 2})

    assert host_done.json() == {"track_status": "uploaded", "meeting_status": "uploading"}
    assert _status(client, host, meeting) == "uploading"

    _upload_all(client, sara, meeting, 3)
    sara_done = _post(client, sara, meeting, "chunks/finish", {"total_chunks": 3})

    assert sara_done.json() == {"track_status": "uploaded", "meeting_status": "ready_for_alignment"}
    # The last upload starts processing by itself (ADR-0037); the stubbed transcript has no speech, so it fails there.
    assert _status(client, sara, meeting) == "failed"


def test_finishing_twice_is_harmless(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _upload_all(client, host, meeting, 1)

    first = _post(client, host, meeting, "chunks/finish", {"total_chunks": 1})
    second = _post(client, host, meeting, "chunks/finish", {"total_chunks": 1})

    assert first.status_code == 200
    assert second.status_code == 200


def test_the_host_can_skip_a_participant_who_is_stuck(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _upload_all(client, host, meeting, 1)
    _post(client, host, meeting, "chunks/finish", {"total_chunks": 1})
    saras_attendee = _attendee(meeting, "Sara")

    assert _status(client, host, meeting) == "uploading"

    skipped = client.post(
        f"/meetings/{meeting['id']}/attendees/{saras_attendee['id']}/skip-recording", headers=_auth(host)
    )

    assert skipped.status_code == 200
    assert skipped.json()["meeting_status"] == "ready_for_alignment"
    assert next(p for p in skipped.json()["participants"] if p["name"] == "Sara")["track_status"] == "skipped"
    # Uploads are closed once everyone is done, so a skipped phone cannot add anything.
    assert _post(client, sara, meeting, "chunks/upload-url", _chunk(0)).status_code == 409


def test_skip_is_for_the_host_only_and_never_for_the_host_themselves(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    hosts_attendee = _attendee(meeting, "Host")
    saras_attendee = _attendee(meeting, "Sara")

    def skip(tokens: dict, attendee: dict):
        return client.post(f"/meetings/{meeting['id']}/attendees/{attendee['id']}/skip-recording", headers=_auth(tokens))

    assert skip(sara, saras_attendee).status_code == 403
    assert skip(host, hosts_attendee).status_code == 409
    assert skip(host, saras_attendee).status_code == 200
    # Someone skipped in the lobby cannot join afterwards.
    assert _post(client, sara, meeting, "join").status_code == 409


def test_a_skipped_phone_does_not_stop_everyone_recording_from_turning_true(client: TestClient, db) -> None:
    host, sara, meeting = _lobby(client, db)
    saras_attendee = _attendee(meeting, "Sara")
    client.post(f"/meetings/{meeting['id']}/attendees/{saras_attendee['id']}/skip-recording", headers=_auth(host))
    _post(client, host, meeting, "begin-recording")
    _post(client, host, meeting, "recording-started")

    tracks = client.get(f"/meetings/{meeting['id']}/tracks", headers=_auth(host)).json()

    assert tracks["everyone_recording"] is True


def test_the_old_single_file_upload_path_still_works_for_a_meeting_that_has_not_started(
    client: TestClient, db, world: World
) -> None:
    host = _signup(client, "Host")
    workspace = _workspace(client, host)
    meeting = _create_meeting(client, host, workspace)
    _everyone_consents(client, meeting, host, {})

    response = client.post(f"/meetings/{meeting['id']}/audio/upload-url", json={"audio_format": "m4a"}, headers=_auth(host))

    assert response.status_code == 200
    assert response.json()["max_duration_sec"] == 7200


# --- an unexpected error must still reach the browser ------------------------------------------


def test_an_unexpected_error_is_a_json_500_that_carries_cors_headers(client: TestClient, db, monkeypatch) -> None:
    from app.main import app
    from app.services import meeting_service

    host = _signup(client, "Host")

    def explode():
        raise RuntimeError("the table is missing")

    monkeypatch.setattr(meeting_service, "consent_notice", explode)
    response = TestClient(app, raise_server_exceptions=False).get(
        "/meetings/consent-notice", headers={**_auth(host), "Origin": "http://localhost:8081"}
    )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:8081"
    assert "went wrong" in response.json()["detail"]
    assert "table is missing" not in response.text
