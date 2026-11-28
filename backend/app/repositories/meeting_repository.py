from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.meeting import (
    AudioFormat,
    ConsentMethod,
    ConsentRecord,
    Meeting,
    MeetingAttendee,
    MeetingAudio,
    MeetingStatus,
)
from app.models.recording import AudioChunk, RecordingTrack
from app.models.user import User
from app.repositories import project_repository


def create(db: Session, *, workspace_id: UUID, project_id: UUID, title: str, host_user_id: UUID) -> Meeting:
    meeting = Meeting(workspace_id=workspace_id, project_id=project_id, title=title, host_user_id=host_user_id)
    db.add(meeting)
    db.flush()

    return meeting


def get(db: Session, meeting_id: UUID) -> Meeting | None:
    return db.get(Meeting, meeting_id)


def get_for_update(db: Session, meeting_id: UUID) -> Meeting | None:
    """Locks the row, so two requests cannot both start processing the same meeting."""
    return db.execute(select(Meeting).where(Meeting.id == meeting_id).with_for_update()).scalar_one_or_none()


def _list(db: Session, *conditions) -> list[tuple[Meeting, int, str | None]]:
    attendee_count = (
        select(func.count(MeetingAttendee.id)).where(MeetingAttendee.meeting_id == Meeting.id).scalar_subquery()
    )
    rows = db.execute(
        select(Meeting, attendee_count, User.display_name)
        .outerjoin(User, User.id == Meeting.host_user_id)
        .where(*conditions)
        # now() is the transaction start, so meetings made in one transaction tie on created_at. Ids are UUIDv7,
        # which sort by creation time, so they break the tie the right way round.
        .order_by(Meeting.created_at.desc(), Meeting.id.desc())
    ).all()

    return [(meeting, count, host_name) for meeting, count, host_name in rows]


def list_for_project(db: Session, project_id: UUID) -> list[tuple[Meeting, int, str | None]]:
    """Every meeting in a project, newest first, with the attendee count and the host's name. Anyone who can
    see the project sees all of them."""
    return _list(db, Meeting.project_id == project_id)


def list_for_workspace(
    db: Session, workspace_id: UUID, user_id: UUID, *, sees_all: bool
) -> list[tuple[Meeting, int, str | None]]:
    """Meetings in the projects this person can see. Owners and admins see every project's meetings."""
    conditions = [Meeting.workspace_id == workspace_id]

    if not sees_all:
        conditions.append(Meeting.project_id.in_(project_repository.member_project_ids(workspace_id, user_id)))

    return _list(db, *conditions)


def find_attendee_for_user(db: Session, meeting_id: UUID, user_id: UUID) -> MeetingAttendee | None:
    return db.execute(
        select(MeetingAttendee).where(MeetingAttendee.meeting_id == meeting_id, MeetingAttendee.user_id == user_id)
    ).scalar_one_or_none()


def get_attendee(db: Session, meeting_id: UUID, attendee_id: UUID) -> MeetingAttendee | None:
    return db.execute(
        select(MeetingAttendee).where(MeetingAttendee.meeting_id == meeting_id, MeetingAttendee.id == attendee_id)
    ).scalar_one_or_none()


def add_attendee(
    db: Session, *, meeting_id: UUID, user_id: UUID | None = None, guest_name: str | None = None
) -> MeetingAttendee:
    attendee = MeetingAttendee(meeting_id=meeting_id, user_id=user_id, guest_name=guest_name)
    db.add(attendee)
    db.flush()

    return attendee


def list_attendees(db: Session, meeting_id: UUID) -> list[tuple[MeetingAttendee, User | None]]:
    rows = db.execute(
        select(MeetingAttendee, User)
        .outerjoin(User, User.id == MeetingAttendee.user_id)
        .where(MeetingAttendee.meeting_id == meeting_id)
        .order_by(MeetingAttendee.created_at, MeetingAttendee.id)
    ).all()

    return [(attendee, user) for attendee, user in rows]


def delete_attendee(db: Session, attendee: MeetingAttendee) -> None:
    db.delete(attendee)
    db.flush()


def list_consents(db: Session, meeting_id: UUID) -> list[ConsentRecord]:
    return list(db.scalars(select(ConsentRecord).where(ConsentRecord.meeting_id == meeting_id)))


def save_consent(
    db: Session,
    *,
    meeting_id: UUID,
    attendee_id: UUID,
    granted: bool,
    method: ConsentMethod,
    recorded_by_user_id: UUID | None,
    notice_version: str,
    now: datetime,
) -> ConsentRecord:
    """One current answer per attendee: a second answer replaces the first."""
    record = db.execute(select(ConsentRecord).where(ConsentRecord.attendee_id == attendee_id)).scalar_one_or_none()

    if record is None:
        record = ConsentRecord(meeting_id=meeting_id, attendee_id=attendee_id)
        db.add(record)

    record.granted = granted
    record.granted_at = now
    record.method = method
    record.recorded_by_user_id = recorded_by_user_id
    record.notice_version = notice_version
    db.flush()

    return record


def get_audio(db: Session, meeting_id: UUID) -> MeetingAudio | None:
    return db.execute(select(MeetingAudio).where(MeetingAudio.meeting_id == meeting_id)).scalar_one_or_none()


def save_audio_request(
    db: Session, *, meeting_id: UUID, audio_key: str, audio_format: AudioFormat, now: datetime
) -> MeetingAudio:
    """A new upload URL replaces the previous attempt: one file per meeting for now."""
    audio = get_audio(db, meeting_id)

    if audio is None:
        audio = MeetingAudio(meeting_id=meeting_id)
        db.add(audio)

    audio.audio_key = audio_key
    audio.audio_format = audio_format
    audio.size_bytes = None
    audio.duration_sec = None
    audio.upload_requested_at = now
    audio.uploaded_at = None
    db.flush()

    return audio


def list_processing(db: Session) -> list[Meeting]:
    return list(db.scalars(select(Meeting).where(Meeting.status == MeetingStatus.PROCESSING)))


def stored_audio_keys(db: Session, meeting_id: UUID) -> list[str]:
    chunks = db.scalars(
        select(AudioChunk.audio_key)
        .join(RecordingTrack, RecordingTrack.id == AudioChunk.track_id)
        .where(RecordingTrack.meeting_id == meeting_id)
    )
    audio = db.scalars(select(MeetingAudio.audio_key).where(MeetingAudio.meeting_id == meeting_id))

    return [*chunks, *audio]


def delete(db: Session, meeting: Meeting) -> None:
    """Attendees, consent, tracks, chunks, beacon plays and results go with it (ON DELETE CASCADE)."""
    db.delete(meeting)
    db.flush()
