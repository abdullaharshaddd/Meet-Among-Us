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


def test_a_missed_chirp_gets_its_offset_from_the_sound_instead(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    # The host's phone heard no chirp. Lining the recordings up by sound finds it 3.4 s behind Sara's.
    world.analyses = [([], -30.0), ([5.0], -20.0)]
    world.sound_offset_sec = -3.4

    _both_upload(client, host, sara, meeting)

    by_name = {track["name"]: track for track in _alignment(client, host, meeting)["tracks"]}

    assert _status(client, host, meeting) == "done"
    assert world.sound_offset_calls == 1
    assert by_name["Sara"]["is_reference"] is True
    assert round(by_name["Host"]["offset_ms"]) == -3400


def test_no_sound_lookup_happens_when_every_chirp_was_heard(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _speech(host, world)
    world.analyses = [([2.0], -30.0), ([3.0], -20.0)]

    _both_upload(client, host, sara, meeting)

    assert _status(client, host, meeting) == "done"
    assert world.sound_offset_calls == 0


def _frames(levels: list[float]) -> ml_client.TrackAnalysis:
    return ml_client.TrackAnalysis(duration_sec=10, chirp_times_sec=[1.0], speech_sec=5, speech_rms_dbfs=-30.0, frame_dbfs=levels, speech_frames=[True] * len(levels))


def test_the_reference_is_the_phone_that_heard_everybody_not_the_loudest_one() -> None:
    near_first, hears_both = uuid.uuid4(), uuid.uuid4()
    # The first phone is much louder for its own speaker, but nearly deaf to the second speaker.
    first_phone = _frames([-10, -10, -10, -70, -70, -70])
    second_phone = _frames([-30, -30, -30, -20, -20, -20])
    loud_first = ml_client.TrackAnalysis(duration_sec=10, chirp_times_sec=[1.0], speech_sec=5, speech_rms_dbfs=-12.0, frame_dbfs=first_phone.frame_dbfs, speech_frames=first_phone.speech_frames)

    placements = alignment_service.place_tracks({near_first: loud_first, hears_both: second_phone})

    assert [p.track_id for p in placements if p.is_reference] == [hears_both]
    assert alignment_service.speech_shortfall_db({near_first: loud_first, hears_both: second_phone}, near_first, {near_first: 0.0, hears_both: 0.0}) == {near_first: 25.0, hears_both: 10.0}


def test_offsets_are_re_based_onto_the_chosen_reference() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    # The second phone heard the chirp half a second later on its own clock, so its recording has one extra frame in front.
    # It also hears both speakers, so it becomes the reference even though the first phone was the starting point.
    near_first = _frames([-10, -10, -10, -70, -70, -70])
    hears_both = ml_client.TrackAnalysis(duration_sec=10, chirp_times_sec=[1.5], speech_sec=5, speech_rms_dbfs=-30.0, frame_dbfs=[-99, -30, -30, -30, -20, -20, -20], speech_frames=[True] * 7)

    placements = {p.track_id: p for p in alignment_service.place_tracks({first: near_first, second: hears_both})}

    assert placements[second].is_reference and placements[second].start_offset_ms == 0.0
    assert round(placements[first].start_offset_ms) == -500  # the first phone's clock is half a second behind the reference's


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


def _urdu_and_english(host: dict, world: World) -> None:
    host_id = uuid.UUID(_user_id(host))
    world.entries = [
        _entry("Host", host_id, 1.0, "ہم کل ملیں گے").model_copy(update={"language": "ur"}),
        _entry("Host", host_id, 6.0, "okay sounds good"),
        _entry("Host", host_id, 11.0, "meeting کل ہے").model_copy(update={"language": "mixed"}),
    ]


def _transcript(client, tokens, meeting) -> list[dict]:
    return client.get(f"/meetings/{meeting['id']}", headers=_auth(tokens)).json()["transcript"]


def test_urdu_lines_get_roman_text_and_english_lines_do_not(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _urdu_and_english(host, world)
    world.analyses = [([2.0], -30.0), ([3.0], -20.0)]

    _both_upload(client, host, sara, meeting)

    rows = _transcript(client, host, meeting)

    assert [row["text_roman"] for row in rows] == ["roman ہم کل ملیں گے", None, "roman meeting کل ہے"]
    # The raw Urdu script stays, and only the Urdu and mixed lines were sent.
    assert rows[0]["text"] == "ہم کل ملیں گے"
    assert world.romanised == [["ہم کل ملیں گے", "meeting کل ہے"]]


def test_the_summary_reads_the_raw_text_not_the_roman_text(client: TestClient, db, world: World, monkeypatch) -> None:
    host, sara, meeting = _ended(client, db)
    _urdu_and_english(host, world)
    world.analyses = [([2.0], -30.0), ([3.0], -20.0)]
    sent = []
    monkeypatch.setattr(meeting_processing_service.summary_service, "summarize_turns", lambda turns, engine: sent.extend(turns) or ml_client.MLSummary(
        engine="groq", model="m", attempts=1, dropped_decisions=0, dropped_action_items=0, parts=1,
        summary=[], key_points=[], decisions=[], action_items=[],
    ))

    _both_upload(client, host, sara, meeting)

    assert sent[0]["text"] == "ہم کل ملیں گے"


def test_a_failed_roman_step_keeps_the_transcript_and_does_not_fail_the_meeting(client: TestClient, db, world: World) -> None:
    host, sara, meeting = _ended(client, db)
    _urdu_and_english(host, world)
    world.analyses = [([2.0], -30.0), ([3.0], -20.0)]
    world.romanise_error = MLServiceUnavailableError("down")

    _both_upload(client, host, sara, meeting)

    rows = _transcript(client, host, meeting)

    assert _status(client, host, meeting) == "done"
    assert [row["text_roman"] for row in rows] == [None, None, None]
    assert rows[0]["text"] == "ہم کل ملیں گے"
