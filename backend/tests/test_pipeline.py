"""The align -> transcript -> summary chain for meetings recorded on phones (ADR-0037, ADR-0038)."""

import uuid
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import update

from app.core.exceptions import MLServiceUnavailableError
from app.core import ml_client
from app.models.meeting import ConsentRecord, Meeting, MeetingStatus
from app.models.recording import RecordingTrack
from app.services import alignment_service, meeting_processing_service, meeting_service
from tests.meeting_helpers import World, _auth, _entry, _user_id, world  # noqa: F401 - a fixture
from tests.test_recording import _attendee, _ended, _post, _status, _upload_all


def _speech(host: dict, world: World) -> None:
    world.entries = [_entry("Host", uuid.UUID(_user_id(host)), 1.0, "ship it")]


def _both_upload(client, host, sara, meeting) -> None:
    _upload_all(client, host, meeting, 2)
    _post(client, host, meeting, "chunks/finish", {"total_chunks": 2})
    _upload_all(client, sara, meeting, 3)
    _post(client, sara, meeting, "chunks/finish", {"total_chunks": 3})


def _alignment(client, tokens, meeting) -> dict:
    return client.get(f"/meetings/{meeting['id']}/alignment", headers=_auth(tokens)).json()


def test_two_phones_are_aligned_and_the_loudest_track_is_transcribed(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    # Host's phone heard the chirps at 2 s and 40 s, Sara's at 3.5 s and 43 s. Sara's phone is louder.
    world.analyses = [([2.0, 40.0], -30.0), ([3.5, 43.0], -20.0)]

    _both_upload(client, host, sara, meeting)

    assert _status(client, host, meeting) == "done"
    # Sara's three stubbed chunks, not the host's two.
    assert world.transcribed_audio == [b"audio" * 3]

    result = _alignment(client, host, meeting)
    by_name = {track["name"]: track for track in result["tracks"]}

    assert result["aligned"] is True
    assert by_name["Sara"]["is_reference"] is True
    assert by_name["Sara"]["offset_ms"] == 0
    assert by_name["Host"]["is_reference"] is False
    assert round(by_name["Host"]["offset_ms"]) == -1500
    assert round(by_name["Host"]["end_offset_ms"]) == -3000
    assert round(by_name["Host"]["drift_ppm"]) == round((38.0 - 39.5) / 39.5 * 1_000_000)


def test_a_missing_chirp_or_a_short_gap_leaves_drift_empty_and_does_not_fail(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    # Chirps only 20 s apart: not enough to see drift. Sara is the reference, and the host heard nothing at all.
    world.analyses = [([], -30.0), ([5.0, 25.0], -20.0)]

    _both_upload(client, host, sara, meeting)

    by_name = {track["name"]: track for track in _alignment(client, host, meeting)["tracks"]}

    assert _status(client, host, meeting) == "done"
    assert by_name["Host"]["offset_ms"] is None
    assert by_name["Host"]["drift_ppm"] is None
    assert by_name["Sara"]["drift_ppm"] is None


def test_one_phone_skips_alignment_and_the_skipped_phone_does_not_hold_it_up(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    _upload_all(client, host, meeting, 2)
    _post(client, host, meeting, "chunks/finish", {"total_chunks": 2})

    assert _status(client, host, meeting) == "uploading"

    _post(client, host, meeting, f"attendees/{_attendee(meeting, 'Sara')['id']}/skip-recording")

    result = _alignment(client, host, meeting)

    assert _status(client, host, meeting) == "done"
    assert world.analyze_calls == 0
    assert world.transcribed_audio == [b"audio" * 2]
    assert result["aligned"] is True
    assert [(t["name"], t["is_reference"], t["offset_ms"], t["drift_ppm"]) for t in result["tracks"]] == [("Host", True, None, None)]


def test_an_align_failure_is_readable_and_the_retry_redoes_only_what_is_missing(client: TestClient, db, world: World, monkeypatch) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    world.analyses = [([2.0], -30.0), ([3.0], -20.0)]
    real_analyze = ml_client.analyze_track

    def unreachable(audio_bytes):
        raise MLServiceUnavailableError("down")

    monkeypatch.setattr(ml_client, "analyze_track", unreachable)
    _both_upload(client, host, sara, meeting)
    failed = client.get(f"/meetings/{meeting['id']}/status", headers=_auth(host)).json()

    assert failed["status"] == "failed"
    assert failed["failed_step"] == "align"
    assert "speech service" in failed["failure_reason"]

    monkeypatch.setattr(ml_client, "analyze_track", real_analyze)
    assert client.post(f"/meetings/{meeting['id']}/retry", headers=_auth(host)).status_code == 202
    assert _status(client, host, meeting) == "done"

    # A later transcript failure keeps the alignment: retrying does not analyze the tracks again.
    calls_after_align = world.analyze_calls
    client.delete(f"/meetings/{meeting['id']}/speaker-renames/1", headers=_auth(host))
    db.execute(update(Meeting).where(Meeting.id == uuid.UUID(meeting["id"])).values(status=MeetingStatus.PROCESSING, transcribed_at=None, summarized_at=None))
    meeting_processing_service.process(db, uuid.UUID(meeting["id"]))

    assert world.analyze_calls == calls_after_align


def test_process_starts_a_meeting_that_is_waiting_and_is_harmless_twice(client: TestClient, db, world: World, monkeypatch) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    world.analyses = [([2.0], -30.0), ([3.0], -20.0)]
    # As if the meeting was recorded before processing started by itself.
    monkeypatch.setattr(meeting_service, "start_processing_if_ready", lambda db, meeting_id: False)
    _both_upload(client, host, sara, meeting)

    assert _status(client, host, meeting) == "ready_for_alignment"
    assert client.post(f"/meetings/{meeting['id']}/process", headers=_auth(sara)).status_code == 403

    first = client.post(f"/meetings/{meeting['id']}/process", headers=_auth(host))

    assert first.status_code == 202
    assert _status(client, host, meeting) == "done"
    assert client.post(f"/meetings/{meeting['id']}/process", headers=_auth(host)).status_code == 202
    assert len(world.transcribed_audio) == 1


def test_process_is_refused_while_recordings_are_still_uploading(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)

    assert client.post(f"/meetings/{meeting['id']}/process", headers=_auth(host)).status_code == 409


def test_nothing_is_processed_without_consent(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    db.execute(update(ConsentRecord).where(ConsentRecord.meeting_id == uuid.UUID(meeting["id"])).values(granted=False))
    db.flush()

    _both_upload(client, host, sara, meeting)

    assert _status(client, host, meeting) == "ready_for_alignment"
    assert client.post(f"/meetings/{meeting['id']}/process", headers=_auth(host)).status_code == 409
    assert world.transcribed_audio == []


def test_a_restart_during_alignment_marks_the_align_step_to_retry(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _both_upload(client, host, sara, meeting)
    # The upload already ran the chain, so put the meeting back to where a restart in the align step would leave it.
    db.execute(update(RecordingTrack).where(RecordingTrack.meeting_id == uuid.UUID(meeting["id"])).values(is_reference=False))
    db.execute(update(Meeting).where(Meeting.id == uuid.UUID(meeting["id"])).values(status=MeetingStatus.PROCESSING, failed_step=None))
    db.flush()

    @contextmanager
    def same_session():
        yield db

    assert meeting_processing_service.recover_interrupted(same_session) >= 1
    status = client.get(f"/meetings/{meeting['id']}/status", headers=_auth(host)).json()

    assert status["status"] == "failed"
    assert status["failed_step"] == "align"


def test_the_loudest_track_is_the_reference_and_a_silent_one_never_wins() -> None:
    first, second, silent = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    heard = lambda times, loudness: ml_client.TrackAnalysis(duration_sec=100, chirp_times_sec=times, speech_sec=5, speech_rms_dbfs=loudness)

    placements = alignment_service.place_tracks({first: heard([1.0], -40.0), silent: heard([1.0], None), second: heard([1.5], -25.0)})

    assert [p.track_id for p in placements if p.is_reference] == [second]
