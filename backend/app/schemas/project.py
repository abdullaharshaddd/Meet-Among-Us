from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.project import ProjectRole


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    # Both must already be workspace members. The lead is also added as a member with the lead role.
    lead_user_id: UUID | None = None
    member_user_ids: list[UUID] = []


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class ProjectResponse(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    description: str | None
    created_at: datetime
    archived_at: datetime | None
    # The caller's own role in the project. Null for an owner or admin who has no membership row.
    my_role: ProjectRole | None
    # True for owners and admins: they may rename, archive and unarchive.
    can_edit: bool
    # True for owners, admins and the project's lead: they may change who is in the project.
    can_manage_members: bool
    member_count: int
    meeting_count: int


class AddProjectMemberRequest(BaseModel):
    user_id: UUID
    role: ProjectRole = ProjectRole.MEMBER


class UpdateProjectMemberRequest(BaseModel):
    role: ProjectRole


class ProjectMemberResponse(BaseModel):
    user_id: UUID
    display_name: str
    role: ProjectRole
    added_at: datetime
    is_me: bool
