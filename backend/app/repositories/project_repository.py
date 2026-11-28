from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.meeting import Meeting, MeetingAudio, MeetingStatus
from app.models.recording import AudioChunk, RecordingTrack
from app.models.project import Project, ProjectMember, ProjectRole
from app.models.user import User

GENERAL = "General"


def get(db: Session, project_id: UUID) -> Project | None:
    return db.get(Project, project_id)


def get_by_name(db: Session, workspace_id: UUID, name: str) -> Project | None:
    return db.execute(
        select(Project).where(Project.workspace_id == workspace_id, Project.name == name)
    ).scalar_one_or_none()


def create(db: Session, *, workspace_id: UUID, name: str, description: str | None, created_by: UUID) -> Project:
    project = Project(workspace_id=workspace_id, name=name, description=description, created_by=created_by)
    db.add(project)
    db.flush()

    return project


def list_in_workspace(
    db: Session, workspace_id: UUID, user_id: UUID, *, sees_all: bool, include_archived: bool
) -> list[Project]:
    """Owners and admins see every project. Everyone else sees only the projects they are a member of."""
    query = select(Project).where(Project.workspace_id == workspace_id).order_by(Project.created_at, Project.id)

    if not sees_all:
        query = query.where(
            Project.id.in_(select(ProjectMember.project_id).where(ProjectMember.user_id == user_id))
        )

    if not include_archived:
        query = query.where(Project.archived_at.is_(None))

    return list(db.scalars(query))


def member_project_ids(workspace_id: UUID, user_id: UUID):
    """A subquery of the project ids this person is a member of in a workspace (not counting admin access)."""
    return select(ProjectMember.project_id).where(
        ProjectMember.workspace_id == workspace_id, ProjectMember.user_id == user_id
    )


def member_counts(db: Session, project_ids: list[UUID]) -> dict[UUID, int]:
    rows = db.execute(
        select(ProjectMember.project_id, func.count(ProjectMember.id))
        .where(ProjectMember.project_id.in_(project_ids))
        .group_by(ProjectMember.project_id)
    ).all()

    return {project_id: count for project_id, count in rows}


def meeting_counts(db: Session, project_ids: list[UUID]) -> dict[UUID, int]:
    rows = db.execute(
        select(Meeting.project_id, func.count(Meeting.id))
        .where(Meeting.project_id.in_(project_ids))
        .group_by(Meeting.project_id)
    ).all()

    return {project_id: count for project_id, count in rows}


def set_archived(db: Session, project: Project, archived_at: datetime | None) -> Project:
    project.archived_at = archived_at
    db.flush()

    return project


# --- members ---------------------------------------------------------------------------------------


def get_member(db: Session, project_id: UUID, user_id: UUID) -> ProjectMember | None:
    return db.execute(
        select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
    ).scalar_one_or_none()


def add_member(
    db: Session, *, project: Project, user_id: UUID, role: ProjectRole, added_by: UUID | None
) -> ProjectMember:
    member = ProjectMember(
        project_id=project.id, workspace_id=project.workspace_id, user_id=user_id, role=role, added_by=added_by
    )
    db.add(member)
    db.flush()

    return member


def list_members(db: Session, project_id: UUID) -> list[tuple[ProjectMember, User]]:
    rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
        .order_by(ProjectMember.role, ProjectMember.added_at, ProjectMember.id)
    ).all()

    return [(member, user) for member, user in rows]


def set_member_role(db: Session, member: ProjectMember, role: ProjectRole) -> ProjectMember:
    member.role = role
    db.flush()

    return member


def delete_member(db: Session, member: ProjectMember) -> None:
    db.delete(member)
    db.flush()



# Statuses in which files are still arriving or being read, so nothing may be deleted underneath them.
BUSY_STATUSES = (
    MeetingStatus.RECORDING,
    MeetingStatus.UPLOADING,
    MeetingStatus.READY_FOR_ALIGNMENT,
    MeetingStatus.PROCESSING,
)


def count_busy_meetings(db: Session, project_id: UUID) -> int:
    return db.execute(
        select(func.count(Meeting.id)).where(Meeting.project_id == project_id, Meeting.status.in_(BUSY_STATUSES))
    ).scalar_one()


def meeting_ids(db: Session, project_id: UUID) -> list[UUID]:
    return list(db.scalars(select(Meeting.id).where(Meeting.project_id == project_id)))


def stored_audio_keys(db: Session, project_id: UUID) -> list[str]:
    """Every key saved on the project's rows. Read from the rows, because some may still be on the layout from
    before projects, outside the project's own prefix."""
    chunks = db.scalars(
        select(AudioChunk.audio_key)
        .join(RecordingTrack, RecordingTrack.id == AudioChunk.track_id)
        .join(Meeting, Meeting.id == RecordingTrack.meeting_id)
        .where(Meeting.project_id == project_id)
    )
    audio = db.scalars(
        select(MeetingAudio.audio_key).join(Meeting, Meeting.id == MeetingAudio.meeting_id).where(Meeting.project_id == project_id)
    )

    return [*chunks, *audio]


def delete_with_everything(db: Session, project: Project) -> None:
    """The foreign keys' ON DELETE CASCADE remove the meetings, attendees, tracks, chunks, beacon plays, results
    and project members with the project."""
    db.execute(delete(Project).where(Project.id == project.id))
    db.flush()
