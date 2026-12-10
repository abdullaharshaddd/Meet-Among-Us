"""The recording flow from the lobby to "ready for alignment": start, join, begin, beacon, end, upload chunks.
Statuses move waiting_for_audio -> lobby -> recording -> uploading -> ready_for_alignment (ADR-0034).
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.core import storage, storage_keys
from app.core.exceptions import (
    AttendeeNotFoundError,
    AudioNotUploadedError,
    CannotSkipHostError,
    ChunksMissingError,
    ConsentMissingError,
    EnrollmentRequiredError,
    ParticipantNotFoundError,
    WrongMeetingStateError,
)
from app.models.meeting import Meeting, MeetingStatus
from app.models.recording import AudioChunk, BeaconKind, RecordingTrack, TrackStatus
from app.models.user import EnrollmentStatus, User
from app.repositories import meeting_repository, project_repository, recording_repository
from app.schemas.recording import (
    AlignedTrackResponse,
    AlignmentResponse,
    BeaconRequest,
    BeaconResponse,
    ChunkUploadRequest,
    ChunkUploadResponse,
    FinishResponse,
    ParticipantResponse,
    TrackResponse,
    TracksResponse,
)
from app.services import meeting_service, permissions

CHUNK_URL_EXPIRES_IN_SECONDS = 900
CHUNK_CONTENT_TYPE = "audio/aac"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def chunk_key(meeting: Meeting, user_id: UUID, sequence: int) -> str:
    return storage_keys.chunk_key(meeting.workspace_id, meeting.project_id, meeting.id, user_id, sequence)


def _require_enrolled(user: User) -> None:
    if user.enrollment_status != EnrollmentStatus.COMPLETE:
        raise EnrollmentRequiredError("Finish voice enrollment first, so your voice can be named in the transcript.")


def _require_status(meeting: Meeting, expected: MeetingStatus, message: str) -> None:
    if meeting.status != expected:
        raise WrongMeetingStateError(message)


def _require_own_track(db: Session, meeting: Meeting, user: User) -> RecordingTrack:
    track = recording_repository.get_track_for_user(db, meeting.id, user.id)

    if track is None or track.status == TrackStatus.SKIPPED:
        raise ParticipantNotFoundError("You are not part of this recording.")

    return track


def _track_response(track: RecordingTrack) -> TrackResponse:
    return TrackResponse(track_id=track.id, status=track.status, is_beacon_device=track.is_beacon_device)


# --- lobby -------------------------------------------------------------------------------------


def start(db: Session, user: User, meeting_id: UUID) -> TrackResponse:
    """The host opens the lobby. Everyone must already have agreed to be recorded."""
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)
    _require_status(meeting, MeetingStatus.WAITING_FOR_AUDIO, "This meeting has already started or is finished.")
    # A new recording. Uploads and processing that are already under way are not blocked by archiving.
    permissions.require_project_active(project_repository.get(db, meeting.project_id))
    _require_enrolled(user)
    meeting_service.require_consent(db, meeting)

    track = recording_repository.create_track(
        db, meeting_id=meeting.id, user_id=user.id, device_label=None, is_beacon_device=True
    )
    meeting.status = MeetingStatus.LOBBY
    db.commit()

    return _track_response(track)


def join(db: Session, user: User, meeting_id: UUID, device_label: str | None) -> TrackResponse:
    meeting = permissions.require_meeting_attendee(db, meeting_id, user.id)
    existing = recording_repository.get_track_for_user(db, meeting.id, user.id)

    if existing is not None and existing.status != TrackStatus.SKIPPED:
        # Joining twice, for example after the app restarted, just gives the same track back.
        return _track_response(existing)

    if existing is not None:
        raise WrongMeetingStateError("The host skipped you in this recording.")

    if meeting.status == MeetingStatus.RECORDING:
        raise WrongMeetingStateError("Recording has already begun, so it is too late to join.")

    _require_status(meeting, MeetingStatus.LOBBY, "The host has not opened the lobby yet.")
    _require_enrolled(user)

    attendee = meeting_repository.find_attendee_for_user(db, meeting.id, user.id)
    consent = next((c for c in meeting_repository.list_consents(db, meeting.id) if c.attendee_id == attendee.id), None)

    if consent is None or not consent.granted:
        raise ConsentMissingError("You have not agreed to be recorded in this meeting.")

    track = recording_repository.create_track(
        db, meeting_id=meeting.id, user_id=user.id, device_label=device_label, is_beacon_device=False
    )
    db.commit()

    return _track_response(track)


def get_tracks(db: Session, user: User, meeting_id: UUID) -> TracksResponse:
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)
    tracks = {track.user_id: track for track in recording_repository.list_tracks(db, meeting.id)}
    participants = []

    for attendee, member in meeting_repository.list_attendees(db, meeting.id):
        if member is None:
            continue

        track = tracks.get(member.id)
        participants.append(
            ParticipantResponse(
                attendee_id=attendee.id,
                user_id=member.id,
                name=member.display_name,
                is_host=member.id == meeting.host_user_id,
                is_me=member.id == user.id,
                track_id=track.id if track else None,
                track_status=track.status if track else None,
                total_chunks=track.total_chunks if track else None,
                chunks_received=track.chunks_received if track else 0,
            )
        )

    joined = [p for p in participants if p.track_status not in (None, TrackStatus.SKIPPED)]
    everyone_recording = bool(joined) and all(p.track_status == TrackStatus.RECORDING for p in joined)

    return TracksResponse(meeting_status=meeting.status, participants=participants, everyone_recording=everyone_recording)


def skip_participant(db: Session, user: User, meeting_id: UUID, attendee_id: UUID) -> TracksResponse:
    """The host stops waiting for someone: in the lobby because they will not join, or after the meeting because
    their phone never finished uploading."""
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)
    attendee = meeting_repository.get_attendee(db, meeting.id, attendee_id)

    if attendee is None or attendee.user_id is None:
        raise AttendeeNotFoundError("That person is not a member of this meeting.")

    if attendee.user_id == meeting.host_user_id:
        raise CannotSkipHostError("The host's own recording cannot be skipped.")

    if meeting.status not in (MeetingStatus.LOBBY, MeetingStatus.RECORDING, MeetingStatus.UPLOADING):
        raise WrongMeetingStateError("Nobody can be skipped right now.")

    track = recording_repository.get_track_for_user(db, meeting.id, attendee.user_id)

    if track is None:
        track = recording_repository.create_track(
            db, meeting_id=meeting.id, user_id=attendee.user_id, device_label=None, is_beacon_device=False
        )

    if track.status != TrackStatus.UPLOADED:
        track.status = TrackStatus.SKIPPED

    _move_on_when_everyone_is_done(db, meeting)
    db.commit()

    return get_tracks(db, user, meeting_id)


def get_alignment(db: Session, user: User, meeting_id: UUID) -> AlignmentResponse:
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)
    names = {member.id: member.display_name for _, member in meeting_repository.list_attendees(db, meeting.id) if member is not None}
    tracks = [track for track in recording_repository.list_tracks(db, meeting.id) if track.status != TrackStatus.SKIPPED]

    return AlignmentResponse(
        aligned=any(track.is_reference for track in tracks),
        tracks=[
            AlignedTrackResponse(
                name=names.get(track.user_id, "Former member"),
                device_label=track.device_label,
                is_reference=track.is_reference,
                offset_ms=track.chirp_start_offset_ms,
                end_offset_ms=track.chirp_end_offset_ms,
                drift_ppm=track.clock_drift_ppm,
            )
            for track in tracks
        ],
    )


# --- recording ---------------------------------------------------------------------------------


def begin_recording(db: Session, user: User, meeting_id: UUID) -> TracksResponse:
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)
    _require_status(meeting, MeetingStatus.LOBBY, "Open the lobby first.")
    meeting_service.require_consent(db, meeting)
    meeting.status = MeetingStatus.RECORDING
    db.commit()

    return get_tracks(db, user, meeting_id)


def recording_started(db: Session, user: User, meeting_id: UUID, started_at: datetime | None) -> TrackResponse:
    """Each phone says it is recording, so the host's phone knows the chirp will be heard by everyone."""
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)
    _require_status(meeting, MeetingStatus.RECORDING, "The host has not begun recording.")
    track = _require_own_track(db, meeting, user)

    if track.status == TrackStatus.JOINED:
        track.status = TrackStatus.RECORDING
        track.started_at_device_clock = started_at

    db.commit()

    return _track_response(track)


def play_beacon(db: Session, user: User, meeting_id: UUID, request: BeaconRequest) -> BeaconResponse:
    """Only the meeting's host may report a chirp. Their phone is the beacon device."""
    meeting = permissions.require_meeting_host(db, meeting_id, user.id)
    _require_status(meeting, MeetingStatus.RECORDING, "A beacon can only be played while recording.")
    play = recording_repository.add_beacon_play(
        db, meeting_id=meeting.id, kind=request.kind, played_at=request.played_at, recorded_by_user_id=user.id
    )
    track = recording_repository.get_track_for_user(db, meeting.id, user.id)

    if track is not None and request.kind == BeaconKind.START and track.chirp_start_played_at is None:
        track.chirp_start_played_at = request.played_at

    if track is not None and request.kind == BeaconKind.END and track.chirp_end_played_at is None:
        track.chirp_end_played_at = request.played_at

    db.commit()

    return BeaconResponse(id=play.id, kind=play.kind, played_at=play.played_at_device_clock)


def end_meeting(db: Session, user: User, meeting_id: UUID) -> TracksResponse:
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)
    _require_status(meeting, MeetingStatus.RECORDING, "This meeting is not being recorded.")

    for track in recording_repository.list_tracks(db, meeting.id):
        if track.status == TrackStatus.JOINED:
            # This phone never reported that it was recording, so there is nothing to upload from it.
            track.status = TrackStatus.SKIPPED
        elif track.status == TrackStatus.RECORDING:
            track.status = TrackStatus.UPLOADING

    meeting.status = MeetingStatus.UPLOADING
    _move_on_when_everyone_is_done(db, meeting)
    db.commit()

    return get_tracks(db, user, meeting_id)


# --- uploading chunks --------------------------------------------------------------------------


def request_chunk_upload(
    db: Session, user: User, meeting_id: UUID, request: ChunkUploadRequest
) -> ChunkUploadResponse:
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)
    _require_status(meeting, MeetingStatus.UPLOADING, "Uploads open when the host ends the meeting.")
    track = _require_own_track(db, meeting, user)
    # The user id in the file name comes from the login token, so nobody can write into another person's folder.
    key = chunk_key(meeting, user.id, request.sequence)
    chunk = recording_repository.get_chunk(db, track.id, request.sequence)

    if chunk is not None and chunk.uploaded_at is not None and chunk.checksum == request.sha256:
        return ChunkUploadResponse(
            upload_url=None, audio_key=key, already_uploaded=True, expires_in_seconds=CHUNK_URL_EXPIRES_IN_SECONDS
        )

    if chunk is None:
        chunk = AudioChunk(track_id=track.id, sequence=request.sequence, audio_key=key)
        db.add(chunk)

    chunk.duration_sec = request.duration_sec
    chunk.recorded_started_at = request.recorded_started_at
    chunk.size_bytes = request.size_bytes
    chunk.checksum = request.sha256
    chunk.uploaded_at = None
    db.commit()

    upload_url = storage.presign_put(key, content_type=CHUNK_CONTENT_TYPE, expires_in=CHUNK_URL_EXPIRES_IN_SECONDS)

    return ChunkUploadResponse(
        upload_url=upload_url, audio_key=key, already_uploaded=False, expires_in_seconds=CHUNK_URL_EXPIRES_IN_SECONDS
    )


def confirm_chunk(db: Session, user: User, meeting_id: UUID, sequence: int) -> TrackResponse:
    """The phone calls this after its PUT. The server checks the file really is in storage."""
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)
    track = _require_own_track(db, meeting, user)
    chunk = recording_repository.get_chunk(db, track.id, sequence)

    if chunk is None:
        raise AudioNotUploadedError("Ask for an upload URL for this chunk first.")

    if storage.object_size(chunk.audio_key) is None:
        raise AudioNotUploadedError("That chunk has not arrived yet. Finish the upload, then confirm it.")

    chunk.uploaded_at = chunk.uploaded_at or _now()
    db.flush()
    track.chunks_received = recording_repository.count_uploaded(db, track.id)
    db.commit()

    return _track_response(track)


def finish_upload(db: Session, user: User, meeting_id: UUID, total_chunks: int) -> FinishResponse:
    """The phone says how many chunks it recorded. Nothing is accepted until every one of them is stored."""
    permissions.require_meeting_access(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)
    track = _require_own_track(db, meeting, user)

    if meeting.status not in (MeetingStatus.UPLOADING, MeetingStatus.READY_FOR_ALIGNMENT):
        raise WrongMeetingStateError("Uploads open when the host ends the meeting.")

    stored = recording_repository.uploaded_sequences(db, track.id)
    missing = [number for number in range(total_chunks) if number not in stored]

    if missing:
        raise ChunksMissingError(
            f"{len(missing)} chunk(s) have not arrived yet. Upload them, then finish again.", {"missing": missing}
        )

    track.total_chunks = total_chunks
    track.chunks_received = len(stored)
    track.status = TrackStatus.UPLOADED
    _move_on_when_everyone_is_done(db, meeting)
    db.commit()

    return FinishResponse(track_status=track.status, meeting_status=meeting.status)


def _move_on_when_everyone_is_done(db: Session, meeting: Meeting) -> None:
    """Ready for alignment once every joined phone that was not skipped has finished uploading."""
    if meeting.status != MeetingStatus.UPLOADING:
        return

    db.flush()
    tracks = [t for t in recording_repository.list_tracks(db, meeting.id) if t.status != TrackStatus.SKIPPED]

    if tracks and all(track.status == TrackStatus.UPLOADED for track in tracks):
        meeting.status = MeetingStatus.READY_FOR_ALIGNMENT
