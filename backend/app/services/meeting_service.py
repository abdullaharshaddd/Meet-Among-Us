"""Everything a person does to a meeting except processing it: create it, change who is in it, give consent,
hand over audio, rename a speaker, tick off an action item. Processing itself is in meeting_processing_service.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core import storage, storage_keys
from app.core.config import settings
from app.core.exceptions import (
    AttendeeNotFoundError,
    AudioNotUploadedError,
    AudioTooLargeError,
    CannotConsentForError,
    CannotRemoveHostError,
    ConsentMissingError,
    WrongMeetingStateError,
    DuplicateAttendeeError,
    InvalidAttendeeError,
    MeetingBusyError,
    MeetingLockedError,
    MeetingNotFoundError,
    NothingToRetryError,
)
from app.models.meeting import AudioFormat, ConsentMethod, Meeting, MeetingAttendee, MeetingStatus
from app.models.project import Project, ProjectRole
from app.models.user import User
from app.models.workspace import WorkspaceRole
from app.repositories import (
    meeting_repository,
    meeting_result_repository,
    project_repository,
    workspace_member_repository,
    workspace_repository,
)
from app.schemas.meeting import (
    AddAttendeeRequest,
    ConsentNoticeResponse,
    CreateMeetingRequest,
    MeetingDetailResponse,
    MeetingListItem,
    MeetingStatusResponse,
    MeetingUploadUrlResponse,
    RenameSpeakerRequest,
    TaskResponse,
)
from app.services import meeting_view, permissions, storage_cleanup
from app.services.enrollment_service import CONTENT_TYPES, UPLOAD_URL_EXPIRES_IN_SECONDS

_NOTICE_PATH = Path(__file__).resolve().parent.parent / "content" / "consent_notice.json"
MAX_GUEST_NAME_LENGTH = 80


def _now() -> datetime:
    return datetime.now(timezone.utc)


def consent_notice() -> ConsentNoticeResponse:
    # Read per call, like the enrollment passages, so editing the wording needs no restart.
    return ConsentNoticeResponse(**json.loads(_NOTICE_PATH.read_text(encoding="utf-8")))


def _clean_guest_name(raw: str) -> str:
    name = " ".join(raw.split())

    if not name or len(name) > MAX_GUEST_NAME_LENGTH:
        raise InvalidAttendeeError(f"A guest name must be 1 to {MAX_GUEST_NAME_LENGTH} characters.")

    return name


def _require_project_members(db: Session, project: Project, user_ids: set[UUID]) -> None:
    """Attendees must be able to see the project: members of it, or workspace owners and admins."""
    if not all(permissions.can_access_project(db, project, user_id) for user_id in user_ids):
        raise InvalidAttendeeError("Attendees must be members of this project.")


def _require_editable(meeting: Meeting) -> None:
    if not meeting_view.is_editable(meeting):
        raise MeetingLockedError("This meeting has started recording or is finished, so it can no longer be changed.")


def create_meeting(db: Session, user: User, workspace_id: UUID, request: CreateMeetingRequest) -> MeetingDetailResponse:
    """The old workspace-level endpoint (deprecated): the meeting goes into the "General" project of the workspace.
    The first call in a workspace with no "General" creates it with every current member, the way the migration
    did, so old clients keep working."""
    permissions.require_member(db, workspace_id, user.id)
    general = project_repository.get_by_name(db, workspace_id, project_repository.GENERAL)

    if general is None:
        general = project_repository.create(
            db, workspace_id=workspace_id, name=project_repository.GENERAL, description=None, created_by=user.id
        )
        workspace = workspace_repository.get_by_id(db, workspace_id)

        for member, _ in workspace_member_repository.list_with_users(db, workspace_id):
            role = ProjectRole.LEAD if member.user_id == workspace.owner_user_id else ProjectRole.MEMBER
            project_repository.add_member(db, project=general, user_id=member.user_id, role=role, added_by=user.id)

    return create_meeting_in_project(db, user, general.id, request)


def create_meeting_in_project(
    db: Session, user: User, project_id: UUID, request: CreateMeetingRequest
) -> MeetingDetailResponse:
    project, _ = permissions.require_project_access(db, project_id, user.id)
    permissions.require_project_active(project)
    title = " ".join(request.title.split())

    if not title:
        raise InvalidAttendeeError("A meeting needs a title.")

    member_ids = set(request.attendee_user_ids) | {user.id}
    _require_project_members(db, project, member_ids)

    guest_names: list[str] = []

    for raw_name in request.guest_names:
        name = _clean_guest_name(raw_name)

        if name.casefold() in {existing.casefold() for existing in guest_names}:
            raise DuplicateAttendeeError(f"{name} is listed twice.")

        guest_names.append(name)

    meeting = meeting_repository.create(
        db, workspace_id=project.workspace_id, project_id=project.id, title=title, host_user_id=user.id
    )
    meeting_repository.add_attendee(db, meeting_id=meeting.id, user_id=user.id)

    for member_id in member_ids - {user.id}:
        meeting_repository.add_attendee(db, meeting_id=meeting.id, user_id=member_id)

    for name in guest_names:
        meeting_repository.add_attendee(db, meeting_id=meeting.id, guest_name=name)

    db.commit()

    return meeting_view.build_detail(db, meeting, user.id)


def _list_item(meeting: Meeting, attendee_count: int, host_name: str | None) -> MeetingListItem:
    return MeetingListItem(
        id=meeting.id,
        workspace_id=meeting.workspace_id,
        project_id=meeting.project_id,
        title=meeting.title,
        status=meeting.status,
        failed_step=meeting.failed_step,
        failure_reason=meeting.failure_reason,
        host_name=host_name or meeting_view.FORMER_MEMBER,
        attendee_count=attendee_count,
        created_at=meeting.created_at,
    )


def list_meetings(db: Session, user: User, workspace_id: UUID) -> list[MeetingListItem]:
    """The meetings in every project this person can see."""
    member = permissions.require_member(db, workspace_id, user.id)
    rows = meeting_repository.list_for_workspace(
        db, workspace_id, user.id, sees_all=member.role != WorkspaceRole.MEMBER
    )

    return [_list_item(*row) for row in rows]


def list_project_meetings(db: Session, user: User, project_id: UUID) -> list[MeetingListItem]:
    project, _ = permissions.require_project_access(db, project_id, user.id)

    return [_list_item(*row) for row in meeting_repository.list_for_project(db, project.id)]


def delete_meeting(db: Session, user: User, meeting_id: UUID) -> None:
    """The host or a workspace owner/admin. Rows first, then the files; a storage failure is logged (ADR-0036)."""
    meeting = permissions.require_meeting_host_or_admin(db, meeting_id, user.id)

    if meeting.status in project_repository.BUSY_STATUSES:
        raise MeetingBusyError("This meeting is being recorded or processed. Delete it once it has finished.")

    workspace_id, project_id = meeting.workspace_id, meeting.project_id
    stored_keys = meeting_repository.stored_audio_keys(db, meeting_id)

    meeting_repository.delete(db, meeting)
    db.commit()

    storage_cleanup.remove(
        keys=stored_keys,
        prefixes=[storage_keys.meeting_prefix(workspace_id, project_id, meeting_id), storage_keys.old_meeting_prefix(meeting_id)],
    )


def get_meeting(db: Session, user: User, meeting_id: UUID) -> MeetingDetailResponse:
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)

    return meeting_view.build_detail(db, meeting, user.id)


def get_status(db: Session, user: User, meeting_id: UUID) -> MeetingStatusResponse:
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)

    return meeting_view.build_status(db, meeting)


# --- attendees and consent ---------------------------------------------------------------------


def add_attendee(db: Session, user: User, meeting_id: UUID, request: AddAttendeeRequest) -> MeetingDetailResponse:
    meeting = permissions.require_meeting_host(db, meeting_id, user.id)
    _require_editable(meeting)

    if request.user_id is not None:
        _require_project_members(db, project_repository.get(db, meeting.project_id), {request.user_id})

        if meeting_repository.find_attendee_for_user(db, meeting.id, request.user_id) is not None:
            raise DuplicateAttendeeError("That person is already in this meeting.")

        meeting_repository.add_attendee(db, meeting_id=meeting.id, user_id=request.user_id)
    else:
        name = _clean_guest_name(request.guest_name)
        guests = [a.guest_name for a, _ in meeting_repository.list_attendees(db, meeting.id) if a.guest_name]

        if name.casefold() in {guest.casefold() for guest in guests}:
            raise DuplicateAttendeeError(f"{name} is already in this meeting.")

        meeting_repository.add_attendee(db, meeting_id=meeting.id, guest_name=name)

    db.commit()

    return meeting_view.build_detail(db, meeting, user.id)


def remove_attendee(db: Session, user: User, meeting_id: UUID, attendee_id: UUID) -> MeetingDetailResponse:
    """The host removes someone who did not show up or does not agree, so one missing person cannot block
    processing forever. The host cannot remove themselves."""
    meeting = permissions.require_meeting_host(db, meeting_id, user.id)
    _require_editable(meeting)
    attendee = meeting_repository.get_attendee(db, meeting.id, attendee_id)

    if attendee is None:
        raise AttendeeNotFoundError("That attendee is not in this meeting.")

    if attendee.user_id is not None and attendee.user_id == meeting.host_user_id:
        raise CannotRemoveHostError("The host cannot be removed from their own meeting.")

    meeting_repository.delete_attendee(db, attendee)
    db.commit()

    return meeting_view.build_detail(db, meeting, user.id)


def set_consent(
    db: Session, user: User, meeting_id: UUID, attendee_id: UUID, granted: bool
) -> MeetingDetailResponse:
    meeting = permissions.require_meeting_access(db, meeting_id, user.id)
    _require_editable(meeting)
    attendee = meeting_repository.get_attendee(db, meeting.id, attendee_id)

    if attendee is None:
        raise AttendeeNotFoundError("That attendee is not in this meeting.")

    if attendee.user_id == user.id:
        method = ConsentMethod.IN_APP
        recorded_by = None
    elif attendee.guest_name is not None and meeting.host_user_id == user.id:
        # The host answers for a named guest, who has no account to answer with.
        method = ConsentMethod.VERBAL_ATTESTED_BY_HOST
        recorded_by = user.id
    else:
        raise CannotConsentForError("You can only agree for yourself. The host can answer for a named guest.")

    meeting_repository.save_consent(
        db,
        meeting_id=meeting.id,
        attendee_id=attendee.id,
        granted=granted,
        method=method,
        recorded_by_user_id=recorded_by,
        notice_version=consent_notice().version,
        now=_now(),
    )
    db.commit()

    return meeting_view.build_detail(db, meeting, user.id)


def require_consent(db: Session, meeting: Meeting) -> None:
    attendees = meeting_repository.list_attendees(db, meeting.id)
    waiting = meeting_view.waiting_for_consent(attendees, meeting_repository.list_consents(db, meeting.id))

    if waiting:
        raise ConsentMissingError("Waiting for consent from: " + ", ".join(waiting) + ".")


# --- audio hand-off (the part the mobile recorder calls) ---------------------------------------------


def request_audio_upload(
    db: Session, user: User, meeting_id: UUID, audio_format: AudioFormat
) -> MeetingUploadUrlResponse:
    meeting = permissions.require_meeting_host(db, meeting_id, user.id)
    _require_editable(meeting)
    permissions.require_project_active(project_repository.get(db, meeting.project_id))
    # Nothing is recorded or stored for a meeting until everyone in it has agreed, so this comes first.
    require_consent(db, meeting)
    previous = meeting_repository.get_audio(db, meeting.id)
    audio_key = storage_keys.legacy_audio_key(
        meeting.workspace_id, meeting.project_id, meeting.id, str(uuid4()), audio_format.value
    )

    if previous is not None:
        # New audio means the old transcript and summary no longer describe this meeting.
        storage.delete_objects([previous.audio_key])
        meeting.transcribed_at = None
        meeting.summarized_at = None

    meeting_repository.save_audio_request(
        db, meeting_id=meeting.id, audio_key=audio_key, audio_format=audio_format, now=_now()
    )
    db.commit()
    upload_url = storage.presign_put(
        audio_key, content_type=CONTENT_TYPES[audio_format.value], expires_in=UPLOAD_URL_EXPIRES_IN_SECONDS
    )

    return MeetingUploadUrlResponse(
        upload_url=upload_url,
        audio_key=audio_key,
        expires_in_seconds=UPLOAD_URL_EXPIRES_IN_SECONDS,
        max_bytes=settings.meeting_audio_max_bytes,
        max_duration_sec=settings.meeting_max_duration_sec,
    )


def confirm_audio_uploaded(db: Session, user: User, meeting_id: UUID) -> tuple[MeetingStatusResponse, bool]:
    """The app calls this when the upload has finished. Returns the status and whether processing should now
    be started (False when it is already running or finished, so a repeated call is harmless)."""
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)

    if meeting.status in (MeetingStatus.PROCESSING, MeetingStatus.DONE):
        return meeting_view.build_status(db, meeting), False

    require_consent(db, meeting)
    audio = meeting_repository.get_audio(db, meeting.id)

    if audio is None:
        raise AudioNotUploadedError("Ask for an upload URL first, upload the file, then call this again.")

    size = storage.object_size(audio.audio_key)

    if size is None:
        raise AudioNotUploadedError("No audio has arrived yet. Finish the upload, then call this again.")

    if size > settings.meeting_audio_max_bytes:
        storage.delete_objects([audio.audio_key])
        db.delete(audio)
        db.commit()
        raise AudioTooLargeError(f"That file is larger than the {settings.meeting_audio_max_bytes // 1_000_000} MB limit.")

    audio.size_bytes = size
    audio.uploaded_at = _now()
    _start_processing(meeting)
    db.commit()

    return meeting_view.build_status(db, meeting), True


def retry_processing(db: Session, user: User, meeting_id: UUID) -> tuple[MeetingStatusResponse, bool]:
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)

    if meeting.status != MeetingStatus.FAILED:
        raise NothingToRetryError("Only a meeting that failed can be retried.")

    if not meeting_view.has_audio(db, meeting):
        raise AudioNotUploadedError("There is no uploaded audio to process.")

    require_consent(db, meeting)
    _start_processing(meeting)
    db.commit()

    return meeting_view.build_status(db, meeting), True


def process_meeting(db: Session, user: User, meeting_id: UUID) -> tuple[MeetingStatusResponse, bool]:
    """The host starts processing a meeting whose recordings have all arrived but that has not started by itself,
    for example one recorded before processing was automatic. A failed meeting does the same as retry."""
    permissions.require_meeting_host(db, meeting_id, user.id)
    meeting = meeting_repository.get_for_update(db, meeting_id)

    if meeting.status in (MeetingStatus.PROCESSING, MeetingStatus.DONE):
        return meeting_view.build_status(db, meeting), False

    if meeting.status == MeetingStatus.FAILED:
        db.rollback()

        return retry_processing(db, user, meeting_id)

    if meeting.status != MeetingStatus.READY_FOR_ALIGNMENT:
        raise WrongMeetingStateError("Processing starts once every recording has been uploaded.")

    require_consent(db, meeting)
    _start_processing(meeting)
    db.commit()

    return meeting_view.build_status(db, meeting), True


def start_processing_if_ready(db: Session, meeting_id: UUID) -> bool:
    """Called after an upload step that may have been the last one. Returns True when processing was just started
    and the caller should schedule it. Missing consent only leaves the meeting waiting, so it never breaks the
    upload call that triggered this."""
    meeting = meeting_repository.get_for_update(db, meeting_id)

    if meeting.status != MeetingStatus.READY_FOR_ALIGNMENT:
        db.rollback()

        return False

    try:
        require_consent(db, meeting)
    except ConsentMissingError:
        db.rollback()

        return False

    _start_processing(meeting)
    db.commit()

    return True


def _start_processing(meeting: Meeting) -> None:
    meeting.status = MeetingStatus.PROCESSING
    meeting.processing_started_at = _now()
    meeting.failed_step = None
    meeting.failure_reason = None


# --- renaming a speaker, and action items ---------------------------------------------------------


def rename_speaker(
    db: Session, user: User, meeting_id: UUID, unknown_number: int, request: RenameSpeakerRequest
) -> MeetingDetailResponse:
    """Applies to every segment, decision and action item with that Unknown Speaker number. Segments are not
    changed, and nothing here feeds voiceprints."""
    meeting = permissions.require_meeting_participant(db, meeting_id, user.id)
    segments = meeting_result_repository.list_segments(db, meeting.id)

    if not any(segment.unknown_number == unknown_number for segment in segments):
        raise MeetingNotFoundError(f"There is no Unknown Speaker {unknown_number} in this meeting.")

    if request.attendee_id is not None:
        attendee = meeting_repository.get_attendee(db, meeting.id, request.attendee_id)

        if attendee is None:
            raise AttendeeNotFoundError("That attendee is not in this meeting.")
    else:
        attendee = _guest_named(db, meeting, _clean_guest_name(request.guest_name))

    meeting_result_repository.save_rename(
        db,
        meeting_id=meeting.id,
        unknown_number=unknown_number,
        attendee_id=attendee.id,
        renamed_by_user_id=user.id,
    )
    db.commit()

    return meeting_view.build_detail(db, meeting, user.id)


def _guest_named(db: Session, meeting: Meeting, name: str) -> MeetingAttendee:
    for attendee, _ in meeting_repository.list_attendees(db, meeting.id):
        if attendee.guest_name is not None and attendee.guest_name.casefold() == name.casefold():
            return attendee

    return meeting_repository.add_attendee(db, meeting_id=meeting.id, guest_name=name)


def clear_rename(db: Session, user: User, meeting_id: UUID, unknown_number: int) -> MeetingDetailResponse:
    meeting = permissions.require_meeting_participant(db, meeting_id, user.id)
    rename = meeting_result_repository.get_rename(db, meeting.id, unknown_number)

    if rename is not None:
        meeting_result_repository.delete_rename(db, rename)
        db.commit()

    return meeting_view.build_detail(db, meeting, user.id)


def list_tasks(db: Session, user: User, workspace_id: UUID | None) -> list[TaskResponse]:
    if workspace_id is not None:
        permissions.require_member(db, workspace_id, user.id)

    pairs = meeting_result_repository.list_action_items_for_user(db, user.id, workspace_id)
    names_by_meeting = {}
    segments_by_meeting = {}
    tasks = []

    for item, meeting in pairs:
        if meeting.id not in names_by_meeting:
            segments = meeting_result_repository.list_segments(db, meeting.id)
            segments_by_meeting[meeting.id] = {segment.position: segment for segment in segments}
            names_by_meeting[meeting.id] = meeting_view.load_names(db, meeting.id, segments)

        names = names_by_meeting[meeting.id]
        first_segment = segments_by_meeting[meeting.id].get(min(item.turns)) if item.turns else None
        tasks.append(
            TaskResponse(
                id=item.id,
                task=item.task,
                owner=names.person(item.owner_attendee_id, item.owner_unknown_number, meeting_view.OWNER_NOT_IDENTIFIED),
                deadline_text=item.deadline_text,
                done=item.done_at is not None,
                done_at=item.done_at,
                meeting_id=meeting.id,
                meeting_title=meeting.title,
                workspace_id=meeting.workspace_id,
                first_turn_number=first_segment.position if first_segment else None,
                first_turn_start=first_segment.start_sec if first_segment else None,
            )
        )

    return tasks


def set_action_item_done(db: Session, user: User, action_item_id: UUID, done: bool) -> TaskResponse:
    item = meeting_result_repository.get_action_item(db, action_item_id)

    if item is None:
        raise MeetingNotFoundError("Action item not found.")

    # Same 404 as a meeting you cannot see.
    meeting = permissions.require_meeting_participant(db, item.meeting_id, user.id)
    item.done_at = _now() if done else None
    item.done_by_user_id = user.id if done else None
    db.commit()

    return next(task for task in list_tasks(db, user, meeting.workspace_id) if task.id == item.id)
