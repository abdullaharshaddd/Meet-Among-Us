"""Every workspace, project and meeting permission check lives here. Services call these; routers never
reimplement them. A non-member gets the same 'not found' as a missing workspace."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import (
    MeetingNotFoundError,
    PermissionDeniedError,
    ProjectArchivedError,
    ProjectNotFoundError,
    WorkspaceNotFoundError,
)
from app.models.meeting import Meeting
from app.models.project import Project, ProjectRole
from app.models.workspace import WorkspaceMember, WorkspaceRole
from app.repositories import meeting_repository, project_repository, workspace_member_repository


def require_member(db: Session, workspace_id: UUID, user_id: UUID) -> WorkspaceMember:
    member = workspace_member_repository.get(db, workspace_id, user_id)

    if member is None:
        raise WorkspaceNotFoundError("Workspace not found.")

    return member


def require_admin_or_owner(db: Session, workspace_id: UUID, user_id: UUID) -> WorkspaceMember:
    member = require_member(db, workspace_id, user_id)

    if member.role == WorkspaceRole.MEMBER:
        raise PermissionDeniedError("Only the workspace owner or an admin can do this.")

    return member


def require_owner(db: Session, workspace_id: UUID, user_id: UUID) -> WorkspaceMember:
    member = require_member(db, workspace_id, user_id)

    if member.role != WorkspaceRole.OWNER:
        raise PermissionDeniedError("Only the workspace owner can do this.")

    return member


def can_create_projects(member: WorkspaceMember) -> bool:
    return member.role != WorkspaceRole.MEMBER or member.can_create_projects


@dataclass(frozen=True)
class ProjectAccess:
    """What one person may do in one project. Built only for someone who can see the project."""

    workspace_member: WorkspaceMember
    project_role: ProjectRole | None

    @property
    def is_workspace_admin(self) -> bool:
        return self.workspace_member.role != WorkspaceRole.MEMBER

    @property
    def can_manage_members(self) -> bool:
        return self.is_workspace_admin or self.project_role == ProjectRole.LEAD


def project_access(db: Session, project: Project, user_id: UUID) -> ProjectAccess | None:
    """None means "cannot see this project". Workspace owners and admins see every project in their workspace
    with no project_members row. Everyone else needs a row, and must still be in the workspace."""
    workspace_member = workspace_member_repository.get(db, project.workspace_id, user_id)

    if workspace_member is None:
        return None

    row = project_repository.get_member(db, project.id, user_id)

    if workspace_member.role == WorkspaceRole.MEMBER and row is None:
        return None

    return ProjectAccess(workspace_member=workspace_member, project_role=row.role if row else None)


def require_project_access(db: Session, project_id: UUID, user_id: UUID) -> tuple[Project, ProjectAccess]:
    """A project the caller cannot see is a 404, the same as one that does not exist."""
    project = project_repository.get(db, project_id)
    access = project_access(db, project, user_id) if project is not None else None

    if project is None or access is None:
        raise ProjectNotFoundError("Project not found.")

    return project, access


def require_project_manager(db: Session, project_id: UUID, user_id: UUID) -> tuple[Project, ProjectAccess]:
    """Owner, admin or the project's lead: whoever may change who is in the project."""
    project, access = require_project_access(db, project_id, user_id)

    if not access.can_manage_members:
        raise PermissionDeniedError("Only a workspace admin or the project lead can do this.")

    return project, access


def require_project_admin(db: Session, project_id: UUID, user_id: UUID) -> tuple[Project, ProjectAccess]:
    """Renaming, archiving and unarchiving are for the workspace owner and admins only."""
    project, access = require_project_access(db, project_id, user_id)

    if not access.is_workspace_admin:
        raise PermissionDeniedError("Only the workspace owner or an admin can do this.")

    return project, access


def require_project_active(project: Project) -> None:
    """New meetings and new recordings are blocked once a project is archived. Uploads and processing that
    are already under way carry on, and everything already recorded stays viewable."""
    if project.archived_at is not None:
        raise ProjectArchivedError("This project is archived. Ask a workspace admin to unarchive it.")


def can_access_project(db: Session, project: Project, user_id: UUID) -> bool:
    return project_access(db, project, user_id) is not None


def require_meeting_access(db: Session, meeting_id: UUID, user_id: UUID) -> Meeting:
    """Goes meeting -> project -> workspace, never by the meeting id alone. Anyone who can see the project sees
    its meetings; everyone else gets the same 404 as for a meeting that does not exist."""
    meeting, _ = _meeting_with_access(db, meeting_id, user_id)

    return meeting


def _meeting_with_access(db: Session, meeting_id: UUID, user_id: UUID) -> tuple[Meeting, ProjectAccess]:
    meeting = meeting_repository.get(db, meeting_id)
    project = project_repository.get(db, meeting.project_id) if meeting is not None else None
    access = project_access(db, project, user_id) if project is not None else None

    if meeting is None or access is None:
        raise MeetingNotFoundError("Meeting not found.")

    return meeting, access


def require_meeting_attendee(db: Session, meeting_id: UUID, user_id: UUID) -> Meeting:
    """Joining and recording are for people on the meeting's attendee list, not everyone who can see it."""
    meeting = require_meeting_access(db, meeting_id, user_id)

    if meeting_repository.find_attendee_for_user(db, meeting_id, user_id) is None:
        raise PermissionDeniedError("You are not on this meeting's attendee list.")

    return meeting


def require_meeting_participant(db: Session, meeting_id: UUID, user_id: UUID) -> Meeting:
    """Attendees, the host, and people who manage the project may work on the results (rename a speaker, tick
    off an action item). Someone who can only see the project may read."""
    meeting, access = _meeting_with_access(db, meeting_id, user_id)
    is_participant = (
        meeting.host_user_id == user_id
        or access.can_manage_members
        or meeting_repository.find_attendee_for_user(db, meeting_id, user_id) is not None
    )

    if not is_participant:
        raise PermissionDeniedError("Only people in this meeting can do this.")

    return meeting


def require_meeting_host(db: Session, meeting_id: UUID, user_id: UUID) -> Meeting:
    meeting = require_meeting_access(db, meeting_id, user_id)

    if meeting.host_user_id != user_id:
        raise PermissionDeniedError("Only the host of this meeting can do this.")

    return meeting


def require_meeting_host_or_admin(db: Session, meeting_id: UUID, user_id: UUID) -> Meeting:
    """The host, or a workspace owner or admin. A project lead who is not the host cannot."""
    meeting, access = _meeting_with_access(db, meeting_id, user_id)

    if meeting.host_user_id != user_id and not access.is_workspace_admin:
        raise PermissionDeniedError("Only the host or a workspace admin can delete this meeting.")

    return meeting


def require_can_remove(actor: WorkspaceMember, target: WorkspaceMember) -> None:
    """The owner can remove anyone but themselves. An admin can remove plain members. Nobody else removes anyone.
    Leaving is a different case, handled by the caller: a person may always remove themselves, except the owner."""
    if actor.role == WorkspaceRole.OWNER:
        return

    if actor.role == WorkspaceRole.ADMIN and target.role == WorkspaceRole.MEMBER:
        return

    raise PermissionDeniedError("You do not have permission to remove this member.")
