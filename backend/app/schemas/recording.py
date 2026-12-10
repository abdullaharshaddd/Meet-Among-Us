from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.meeting import MeetingStatus
from app.models.recording import BeaconKind, TrackStatus


class JoinRequest(BaseModel):
    device_label: str | None = Field(default=None, max_length=80)


class RecordingStartedRequest(BaseModel):
    started_at: datetime | None = None


class BeaconRequest(BaseModel):
    kind: BeaconKind
    played_at: datetime


class BeaconResponse(BaseModel):
    id: UUID
    kind: BeaconKind
    played_at: datetime


class ParticipantResponse(BaseModel):
    """One member of the meeting. Guests are not listed: they have no phone and no recording."""

    attendee_id: UUID
    user_id: UUID
    name: str
    is_host: bool
    is_me: bool
    # Null means this person has not joined.
    track_id: UUID | None
    track_status: TrackStatus | None
    total_chunks: int | None
    chunks_received: int


class TracksResponse(BaseModel):
    """What the lobby, recording and upload screens poll. The meeting status is included so one request
    tells a phone both who is here and whether the meeting moved on."""

    meeting_status: MeetingStatus
    participants: list[ParticipantResponse]
    # True once every joined phone has said it is recording, which is when the host's phone may play the chirp.
    everyone_recording: bool


class TrackResponse(BaseModel):
    track_id: UUID
    status: TrackStatus
    is_beacon_device: bool


class ChunkUploadRequest(BaseModel):
    sequence: int = Field(ge=0, le=399)
    recorded_started_at: datetime | None = None
    duration_sec: float = Field(gt=0, le=60)
    size_bytes: int = Field(gt=0, le=5_000_000)
    sha256: str = Field(min_length=64, max_length=64)


class ChunkUploadResponse(BaseModel):
    # Null when the same chunk is already stored, so the phone can skip it.
    upload_url: str | None
    audio_key: str
    already_uploaded: bool
    expires_in_seconds: int


class FinishRequest(BaseModel):
    total_chunks: int = Field(ge=1, le=400)


class FinishResponse(BaseModel):
    track_status: TrackStatus
    meeting_status: MeetingStatus


class AlignedTrackResponse(BaseModel):
    name: str
    device_label: str | None
    is_reference: bool
    # This track's time minus the reference's, for the same chirp. Null when no chirp was heard or there is nothing
    # to compare with (a one-track meeting).
    offset_ms: float | None
    end_offset_ms: float | None
    # Null means "not enough signal": no second chirp at least 30 s after the first.
    drift_ppm: float | None


class AlignmentResponse(BaseModel):
    # False until the align step has run.
    aligned: bool
    tracks: list[AlignedTrackResponse]
