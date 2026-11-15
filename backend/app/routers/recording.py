from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.recording import (
    BeaconRequest,
    BeaconResponse,
    ChunkUploadRequest,
    ChunkUploadResponse,
    FinishRequest,
    FinishResponse,
    JoinRequest,
    RecordingStartedRequest,
    TrackResponse,
    TracksResponse,
)
from app.services import recording_service

router = APIRouter(tags=["recording"])


# --- lobby and recording -----------------------------------------------------------------------


@router.post("/meetings/{meeting_id}/start", response_model=TrackResponse)
def start_meeting(
    meeting_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TrackResponse:
    return recording_service.start(db, user, meeting_id)


@router.post("/meetings/{meeting_id}/join", response_model=TrackResponse)
def join_meeting(
    meeting_id: UUID,
    payload: JoinRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TrackResponse:
    return recording_service.join(db, user, meeting_id, payload.device_label)


@router.get("/meetings/{meeting_id}/tracks", response_model=TracksResponse)
def get_tracks(
    meeting_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TracksResponse:
    return recording_service.get_tracks(db, user, meeting_id)


@router.post("/meetings/{meeting_id}/attendees/{attendee_id}/skip-recording", response_model=TracksResponse)
def skip_participant(
    meeting_id: UUID, attendee_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TracksResponse:
    return recording_service.skip_participant(db, user, meeting_id, attendee_id)


@router.post("/meetings/{meeting_id}/begin-recording", response_model=TracksResponse)
def begin_recording(
    meeting_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TracksResponse:
    return recording_service.begin_recording(db, user, meeting_id)


@router.post("/meetings/{meeting_id}/recording-started", response_model=TrackResponse)
def recording_started(
    meeting_id: UUID,
    payload: RecordingStartedRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TrackResponse:
    return recording_service.recording_started(db, user, meeting_id, payload.started_at)


@router.post("/meetings/{meeting_id}/beacon", response_model=BeaconResponse, status_code=status.HTTP_201_CREATED)
def play_beacon(
    meeting_id: UUID,
    payload: BeaconRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BeaconResponse:
    return recording_service.play_beacon(db, user, meeting_id, payload)


@router.post("/meetings/{meeting_id}/end", response_model=TracksResponse)
def end_meeting(
    meeting_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TracksResponse:
    return recording_service.end_meeting(db, user, meeting_id)


# --- uploading chunks --------------------------------------------------------------------------


@router.post("/meetings/{meeting_id}/chunks/upload-url", response_model=ChunkUploadResponse)
def request_chunk_upload(
    meeting_id: UUID,
    payload: ChunkUploadRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChunkUploadResponse:
    return recording_service.request_chunk_upload(db, user, meeting_id, payload)


# Declared before the {sequence} route, so "finish" is not read as a chunk number.
@router.post("/meetings/{meeting_id}/chunks/finish", response_model=FinishResponse)
def finish_upload(
    meeting_id: UUID,
    payload: FinishRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FinishResponse:
    return recording_service.finish_upload(db, user, meeting_id, payload.total_chunks)


@router.post("/meetings/{meeting_id}/chunks/{sequence}/confirm", response_model=TrackResponse)
def confirm_chunk(
    meeting_id: UUID, sequence: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TrackResponse:
    return recording_service.confirm_chunk(db, user, meeting_id, sequence)
