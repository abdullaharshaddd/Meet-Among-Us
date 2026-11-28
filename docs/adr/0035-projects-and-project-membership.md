# 0035 — Projects and project membership

## Context

Meetings belonged straight to a workspace, and only the host and attendees could see one. Teams need a middle
level: a project that groups meetings and decides who sees them, without making every meeting a private invitation.

## Options considered

- Keep meetings in the workspace and add tags. No access boundary.
- Projects with a membership table checked only in application code. A bug could let a user into the wrong workspace.
- Projects with membership enforced by composite foreign keys, plus one permissions module.

## Decision

`workspaces → projects → meetings → recording_tracks → audio_chunks (+ beacon_plays)`.

- `projects` is unique on `(workspace_id, name)` (case-insensitive) and on `(id, workspace_id)`. Archiving sets
  `archived_at`; the name stays reserved.
- `project_members` carries `workspace_id` and two composite foreign keys: `(project_id, workspace_id)` to the
  project and `(workspace_id, user_id)` to `workspace_members`, both ON DELETE CASCADE. The database therefore
  refuses a user from another workspace, and removes project memberships when someone leaves the workspace.
- `meetings.project_id` is required, with a composite foreign key `(project_id, workspace_id)`, so a meeting's
  project is always in the meeting's workspace. `workspace_id` stays on the meeting for fast checks.
- Owners and admins see every project with no membership row. Others need a row. A project they cannot see is a
  404, never a 403. Anyone who sees a project sees all its meetings; joining and recording need the attendee list.
- Archived projects: existing meetings stay viewable and uploads already under way finish; new meetings and new
  recordings are blocked. Owners and admins can unarchive.
- Migration: a "General" project per workspace that has meetings, holding them, with every member in it.
- R2 keys move under `workspaces/{w}/projects/{p}/meetings/{m}/…`. The full key is saved on every row, so old rows
  keep working until the copy script has run.

## Consequences

- All checks live in `services/permissions.py`; endpoints never check by meeting id alone.
- `can_create_projects` is no longer used (owners and admins create projects). The column stays, deprecated.
- Moving a meeting between projects later needs no file renames, only a new project id.
