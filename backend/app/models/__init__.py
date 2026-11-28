from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared declarative base. Every ORM model in every phase inherits from this."""


# Imported after Base is defined (models subclass it) and re-exported so a single
# `from app.models import Base` in alembic/env.py registers every table on
# Base.metadata for autogenerate — importing a model module for its side effect only.
from app.models.user import User  # noqa: E402,F401
from app.models.refresh_token import RefreshToken  # noqa: E402,F401
from app.models.voiceprint import Voiceprint  # noqa: E402,F401
from app.models.enrollment_sample import EnrollmentSample  # noqa: E402,F401

from app.models.workspace import Workspace, WorkspaceMember  # noqa: E402,F401
from app.models.project import Project, ProjectMember  # noqa: E402,F401
from app.models.invite import Invite  # noqa: E402,F401

from app.models.meeting import Meeting, MeetingAttendee, ConsentRecord, MeetingAudio  # noqa: E402,F401
from app.models.meeting_result import (  # noqa: E402,F401
    TranscriptSegment,
    SpeakerRename,
    Summary,
    Decision,
    ActionItem,
)
from app.models.recording import RecordingTrack, AudioChunk, BeaconPlay  # noqa: E402,F401
