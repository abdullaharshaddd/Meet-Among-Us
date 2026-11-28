"""Every R2 object key and prefix for meeting data, in one place (ADR-0035).

The full key is saved on each audio_chunks row, so rows written under an older layout keep working and a meeting
can move to another project without its files being renamed. Never rebuild a key from ids to read a file.
"""

from uuid import UUID


def workspace_prefix(workspace_id: UUID) -> str:
    return f"workspaces/{workspace_id}/"


def project_prefix(workspace_id: UUID, project_id: UUID) -> str:
    return f"{workspace_prefix(workspace_id)}projects/{project_id}/"


def meeting_prefix(workspace_id: UUID, project_id: UUID, meeting_id: UUID) -> str:
    return f"{project_prefix(workspace_id, project_id)}meetings/{meeting_id}/"


def chunk_key(workspace_id: UUID, project_id: UUID, meeting_id: UUID, user_id: UUID, index: int) -> str:
    return f"{meeting_prefix(workspace_id, project_id, meeting_id)}raw/{user_id}/chunk_{index:05d}.aac"


def aligned_key(workspace_id: UUID, project_id: UUID, meeting_id: UUID, user_id: UUID) -> str:
    return f"{meeting_prefix(workspace_id, project_id, meeting_id)}aligned/{user_id}.flac"


def alignment_report_key(workspace_id: UUID, project_id: UUID, meeting_id: UUID) -> str:
    return f"{meeting_prefix(workspace_id, project_id, meeting_id)}alignment_report.json"


def legacy_audio_key(workspace_id: UUID, project_id: UUID, meeting_id: UUID, name: str, audio_format: str) -> str:
    """The old single-file upload (meeting_audio)."""
    return f"{meeting_prefix(workspace_id, project_id, meeting_id)}legacy/{name}.{audio_format}"


def old_meeting_prefix(meeting_id: UUID) -> str:
    """The layout before projects. Rows made then still point here until the copy script has run."""
    return f"meetings/{meeting_id}/"
