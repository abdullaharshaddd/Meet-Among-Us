"""Projects and who is in them. Who may do what is decided in permissions.py (ADR-0035)."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import storage_keys
from app.core.exceptions import (
    DuplicateProjectMemberError,
    InvalidProjectMemberError,
    MeetingBusyError,
    ProjectMemberNotFoundError,
    ProjectNameTakenError,
    ProjectNotArchivedError,
)
from app.models.project import Project, ProjectRole
from app.models.user import User
from app.models.workspace import WorkspaceRole
from app.repositories import project_repository, workspace_member_repository
from app.schemas.project import (
    AddProjectMemberRequest,
    CreateProjectRequest,
    ProjectMemberResponse,
    ProjectResponse,
    UpdateProjectMemberRequest,
    UpdateProjectRequest,
)
from app.services import permissions, storage_cleanup


def _clean_name(raw: str) -> str:
    name = " ".join(raw.split())

    if not name:
        raise InvalidProjectMemberError("A project needs a name.")

    return name


def _require_name_free(db: Session, workspace_id: UUID, name: str, ignoring: UUID | None = None) -> None:
    existing = project_repository.get_by_name(db, workspace_id, name)

    if existing is not None and existing.id != ignoring:
        raise ProjectNameTakenError(f'There is already a project called "{existing.name}" in this workspace.')


def _require_workspace_members(db: Session, workspace_id: UUID, user_ids: set[UUID]) -> None:
    members = {member.user_id for member, _ in workspace_member_repository.list_with_users(db, workspace_id)}

    if user_ids - members:
        raise InvalidProjectMemberError("Only members of this workspace can be added to a project.")


def _commit_project(db: Session, name: str) -> None:
    """The unique constraint is the real guard against two people using the same name at once."""
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()

        raise ProjectNameTakenError(f'There is already a project called "{name}" in this workspace.') from error


def _responses(db: Session, user: User, projects: list[Project]) -> list[ProjectResponse]:
    ids = [project.id for project in projects]
    members = project_repository.member_counts(db, ids) if ids else {}
    meetings = project_repository.meeting_counts(db, ids) if ids else {}
    responses = []

    for project in projects:
        access = permissions.project_access(db, project, user.id)

        responses.append(
            ProjectResponse(
                id=project.id,
                workspace_id=project.workspace_id,
                name=project.name,
                description=project.description,
                created_at=project.created_at,
                archived_at=project.archived_at,
                my_role=access.project_role if access else None,
                can_edit=bool(access and access.is_workspace_admin),
                can_manage_members=bool(access and access.can_manage_members),
                member_count=members.get(project.id, 0),
                meeting_count=meetings.get(project.id, 0),
            )
        )

    return responses


def create_project(db: Session, user: User, workspace_id: UUID, request: CreateProjectRequest) -> ProjectResponse:
    permissions.require_admin_or_owner(db, workspace_id, user.id)
    name = _clean_name(request.name)
    _require_name_free(db, workspace_id, name)

    people = set(request.member_user_ids)

    if request.lead_user_id is not None:
        people.add(request.lead_user_id)

    _require_workspace_members(db, workspace_id, people)

    project = project_repository.create(
        db, workspace_id=workspace_id, name=name, description=request.description, created_by=user.id
    )

    for member_id in people:
        role = ProjectRole.LEAD if member_id == request.lead_user_id else ProjectRole.MEMBER
        project_repository.add_member(db, project=project, user_id=member_id, role=role, added_by=user.id)

    _commit_project(db, name)

    return _responses(db, user, [project])[0]


def list_projects(db: Session, user: User, workspace_id: UUID, include_archived: bool) -> list[ProjectResponse]:
    member = permissions.require_member(db, workspace_id, user.id)
    projects = project_repository.list_in_workspace(
        db, workspace_id, user.id, sees_all=member.role != WorkspaceRole.MEMBER, include_archived=include_archived
    )

    return _responses(db, user, projects)


def get_project(db: Session, user: User, project_id: UUID) -> ProjectResponse:
    project, _ = permissions.require_project_access(db, project_id, user.id)

    return _responses(db, user, [project])[0]


def update_project(db: Session, user: User, project_id: UUID, request: UpdateProjectRequest) -> ProjectResponse:
    project, _ = permissions.require_project_admin(db, project_id, user.id)

    if request.name is not None:
        name = _clean_name(request.name)
        _require_name_free(db, project.workspace_id, name, ignoring=project.id)
        project.name = name

    if "description" in request.model_fields_set:
        project.description = request.description

    _commit_project(db, project.name)

    return _responses(db, user, [project])[0]


def archive_project(db: Session, user: User, project_id: UUID) -> ProjectResponse:
    project, _ = permissions.require_project_admin(db, project_id, user.id)

    if project.archived_at is None:
        project_repository.set_archived(db, project, datetime.now(timezone.utc))
        db.commit()

    return _responses(db, user, [project])[0]


def unarchive_project(db: Session, user: User, project_id: UUID) -> ProjectResponse:
    project, _ = permissions.require_project_admin(db, project_id, user.id)
    project_repository.set_archived(db, project, None)
    db.commit()

    return _responses(db, user, [project])[0]


def delete_project(db: Session, user: User, project_id: UUID) -> None:
    """Owner or admin only, and only once archived. Rows go first and are committed; the files follow and a
    failure there is logged, never raised (ADR-0036)."""
    project, _ = permissions.require_project_admin(db, project_id, user.id)

    if project.archived_at is None:
        raise ProjectNotArchivedError("Archive the project before deleting it.")

    if project_repository.count_busy_meetings(db, project.id) > 0:
        raise MeetingBusyError("A meeting in this project is still being recorded or processed.")

    workspace_id = project.workspace_id
    old_prefixes = [storage_keys.old_meeting_prefix(meeting_id) for meeting_id in project_repository.meeting_ids(db, project.id)]
    stored_keys = project_repository.stored_audio_keys(db, project.id)

    project_repository.delete_with_everything(db, project)
    db.commit()

    storage_cleanup.remove(
        keys=stored_keys, prefixes=[storage_keys.project_prefix(workspace_id, project_id), *old_prefixes]
    )


# --- members ---------------------------------------------------------------------------------------


def _member_response(member, member_user: User, viewer_id: UUID) -> ProjectMemberResponse:
    return ProjectMemberResponse(
        user_id=member.user_id,
        display_name=member_user.display_name,
        role=member.role,
        added_at=member.added_at,
        is_me=member.user_id == viewer_id,
    )


def _one_member(db: Session, project_id: UUID, member_user_id: UUID, viewer_id: UUID) -> ProjectMemberResponse:
    for member, member_user in project_repository.list_members(db, project_id):
        if member.user_id == member_user_id:
            return _member_response(member, member_user, viewer_id)

    raise ProjectMemberNotFoundError("That person is not in this project.")


def list_members(db: Session, user: User, project_id: UUID) -> list[ProjectMemberResponse]:
    project, _ = permissions.require_project_access(db, project_id, user.id)

    return [
        _member_response(member, member_user, user.id)
        for member, member_user in project_repository.list_members(db, project.id)
    ]


def add_member(db: Session, user: User, project_id: UUID, request: AddProjectMemberRequest) -> ProjectMemberResponse:
    project, _ = permissions.require_project_manager(db, project_id, user.id)
    _require_workspace_members(db, project.workspace_id, {request.user_id})

    if project_repository.get_member(db, project.id, request.user_id) is not None:
        raise DuplicateProjectMemberError("That person is already in this project.")

    project_repository.add_member(db, project=project, user_id=request.user_id, role=request.role, added_by=user.id)
    db.commit()

    return _one_member(db, project.id, request.user_id, user.id)


def change_member_role(
    db: Session, user: User, project_id: UUID, target_user_id: UUID, request: UpdateProjectMemberRequest
) -> ProjectMemberResponse:
    project, _ = permissions.require_project_manager(db, project_id, user.id)
    member = project_repository.get_member(db, project.id, target_user_id)

    if member is None:
        raise ProjectMemberNotFoundError("That person is not in this project.")

    project_repository.set_member_role(db, member, request.role)
    db.commit()

    return _one_member(db, project.id, target_user_id, user.id)


def remove_member(db: Session, user: User, project_id: UUID, target_user_id: UUID) -> None:
    """Their uploaded recordings stay in the meeting data. They lose access to the project and its meetings."""
    project, _ = permissions.require_project_manager(db, project_id, user.id)
    member = project_repository.get_member(db, project.id, target_user_id)

    if member is None:
        raise ProjectMemberNotFoundError("That person is not in this project.")

    project_repository.delete_member(db, member)
    db.commit()
