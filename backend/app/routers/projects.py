from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.meeting import CreateMeetingRequest, MeetingDetailResponse, MeetingListItem
from app.schemas.project import (
    AddProjectMemberRequest,
    CreateProjectRequest,
    ProjectMemberResponse,
    ProjectResponse,
    UpdateProjectMemberRequest,
    UpdateProjectRequest,
)
from app.services import meeting_service, project_service

router = APIRouter(tags=["projects"])


@router.post("/workspaces/{workspace_id}/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    workspace_id: UUID,
    payload: CreateProjectRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    return project_service.create_project(db, user, workspace_id, payload)


@router.get("/workspaces/{workspace_id}/projects", response_model=list[ProjectResponse])
def list_projects(
    workspace_id: UUID,
    include_archived: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectResponse]:
    return project_service.list_projects(db, user, workspace_id, include_archived)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ProjectResponse:
    return project_service.get_project(db, user, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: UUID,
    payload: UpdateProjectRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    return project_service.update_project(db, user, project_id, payload)


@router.post("/projects/{project_id}/archive", response_model=ProjectResponse)
def archive_project(
    project_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ProjectResponse:
    return project_service.archive_project(db, user, project_id)


@router.post("/projects/{project_id}/unarchive", response_model=ProjectResponse)
def unarchive_project(
    project_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ProjectResponse:
    return project_service.unarchive_project(db, user, project_id)


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Response:
    project_service.delete_project(db, user, project_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- members -----------------------------------------------------------------------------------


@router.get("/projects/{project_id}/members", response_model=list[ProjectMemberResponse])
def list_members(
    project_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[ProjectMemberResponse]:
    return project_service.list_members(db, user, project_id)


@router.post(
    "/projects/{project_id}/members", response_model=ProjectMemberResponse, status_code=status.HTTP_201_CREATED
)
def add_member(
    project_id: UUID,
    payload: AddProjectMemberRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectMemberResponse:
    return project_service.add_member(db, user, project_id, payload)


@router.patch("/projects/{project_id}/members/{user_id}", response_model=ProjectMemberResponse)
def change_member_role(
    project_id: UUID,
    user_id: UUID,
    payload: UpdateProjectMemberRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectMemberResponse:
    return project_service.change_member_role(db, user, project_id, user_id, payload)


@router.delete("/projects/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    project_id: UUID, user_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Response:
    project_service.remove_member(db, user, project_id, user_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- meetings ----------------------------------------------------------------------------------


@router.post(
    "/projects/{project_id}/meetings", response_model=MeetingDetailResponse, status_code=status.HTTP_201_CREATED
)
def create_meeting(
    project_id: UUID,
    payload: CreateMeetingRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingDetailResponse:
    return meeting_service.create_meeting_in_project(db, user, project_id, payload)


@router.get("/projects/{project_id}/meetings", response_model=list[MeetingListItem])
def list_meetings(
    project_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[MeetingListItem]:
    return meeting_service.list_project_meetings(db, user, project_id)
