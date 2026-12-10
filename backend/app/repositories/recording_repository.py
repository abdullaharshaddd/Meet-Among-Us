from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.recording import AudioChunk, BeaconKind, BeaconPlay, RecordingTrack, TrackStatus


def get_track_for_user(db: Session, meeting_id: UUID, user_id: UUID) -> RecordingTrack | None:
    return db.execute(
        select(RecordingTrack).where(RecordingTrack.meeting_id == meeting_id, RecordingTrack.user_id == user_id)
    ).scalar_one_or_none()


def get_track(db: Session, meeting_id: UUID, track_id: UUID) -> RecordingTrack | None:
    return db.execute(
        select(RecordingTrack).where(RecordingTrack.meeting_id == meeting_id, RecordingTrack.id == track_id)
    ).scalar_one_or_none()


def list_tracks(db: Session, meeting_id: UUID) -> list[RecordingTrack]:
    return list(
        db.scalars(
            select(RecordingTrack).where(RecordingTrack.meeting_id == meeting_id).order_by(RecordingTrack.created_at)
        )
    )


def create_track(
    db: Session, *, meeting_id: UUID, user_id: UUID, device_label: str | None, is_beacon_device: bool
) -> RecordingTrack:
    track = RecordingTrack(
        meeting_id=meeting_id, user_id=user_id, device_label=device_label, is_beacon_device=is_beacon_device
    )
    db.add(track)
    db.flush()

    return track


def add_beacon_play(
    db: Session, *, meeting_id: UUID, kind: BeaconKind, played_at: datetime, recorded_by_user_id: UUID
) -> BeaconPlay:
    play = BeaconPlay(
        meeting_id=meeting_id, kind=kind, played_at_device_clock=played_at, recorded_by_user_id=recorded_by_user_id
    )
    db.add(play)
    db.flush()

    return play


def get_chunk(db: Session, track_id: UUID, sequence: int) -> AudioChunk | None:
    return db.execute(
        select(AudioChunk).where(AudioChunk.track_id == track_id, AudioChunk.sequence == sequence)
    ).scalar_one_or_none()


def list_uploaded_chunks(db: Session, track_id: UUID) -> list[AudioChunk]:
    return list(
        db.scalars(
            select(AudioChunk)
            .where(AudioChunk.track_id == track_id, AudioChunk.uploaded_at.is_not(None))
            .order_by(AudioChunk.sequence)
        )
    )


def uploaded_sequences(db: Session, track_id: UUID) -> set[int]:
    rows = db.scalars(
        select(AudioChunk.sequence).where(AudioChunk.track_id == track_id, AudioChunk.uploaded_at.is_not(None))
    )

    return set(rows)


def count_uploaded(db: Session, track_id: UUID) -> int:
    return db.scalar(
        select(func.count(AudioChunk.id)).where(AudioChunk.track_id == track_id, AudioChunk.uploaded_at.is_not(None))
    )


def delete_tracks_for_user(db: Session, user_id: UUID) -> list[str]:
    """Used when an account is deleted. Returns the storage keys of their chunks, read from the rows, so the
    files are found whichever layout they were saved under."""
    keys = list(
        db.scalars(
            select(AudioChunk.audio_key)
            .join(RecordingTrack, RecordingTrack.id == AudioChunk.track_id)
            .where(RecordingTrack.user_id == user_id)
        )
    )
    db.execute(delete(RecordingTrack).where(RecordingTrack.user_id == user_id))
    db.flush()

    return keys
