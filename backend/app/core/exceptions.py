class AppError(Exception):
    """Base for typed domain exceptions. Services raise these; routers never build an
    HTTPException by hand. One handler (see app/main.py) translates status_code -> HTTP."""

    status_code: int = 500

    def __init__(self, message: str, extra: dict | None = None) -> None:
        self.message = message
        # Extra fields for the app to read next to "detail", for example the chunk numbers that are missing.
        self.extra = extra or {}
        super().__init__(message)


class InvalidCredentialsError(AppError):
    """Google ID token failed verification: expired, bad signature, wrong audience,
    or wrong issuer. Also used for email/password login — same 401 whether the email
    is unknown or the password is wrong, so a response never tells an attacker which
    account exists."""

    status_code = 401


class EmailAlreadyExistsError(AppError):
    """Signup with an email that already has an account — Google-only or password,
    doesn't matter, this phase doesn't offer a "link accounts" flow for signup."""

    status_code = 409


class RateLimitedError(AppError):
    """Too many requests from one source in the current window — see
    core/rate_limit.py and docs/adr/0011-in-memory-rate-limiting.md."""

    status_code = 429


class EnrollmentAlreadyCompleteError(AppError):
    """A voiceprint already exists — submitting another sample would silently mix
    a fourth embedding into a centroid meant to average exactly three. The client
    must call DELETE /enrollment first."""

    status_code = 409


class EnrollmentAudioNotFoundError(AppError):
    """audio_key doesn't exist in R2 — the presigned PUT never completed, or the
    key was already consumed by a reset."""

    status_code = 404


class MLServiceUnavailableError(AppError):
    """The /ml embedding service didn't respond. An infra fault, not a judgment on
    the sample — does not count toward the three-strikes 'failed' status."""

    status_code = 503


class WorkspaceNotFoundError(AppError):
    """Also raised when the workspace exists but the caller is not in it, so a
    response never confirms that someone else's workspace id is real."""

    status_code = 404


class PermissionDeniedError(AppError):
    status_code = 403


class InvalidJoinCodeError(AppError):
    status_code = 404


class CodeJoiningDisabledError(AppError):
    status_code = 403


class ParticipantNotInWorkspaceError(AppError):
    """participant_user_ids named someone who is not a member of the workspace."""

    status_code = 422


class ClipNotInWorkspaceError(AppError):
    """audio_key wasn't uploaded through this workspace's clip upload endpoint."""

    status_code = 400


class TranscriptionUnavailableError(AppError):
    """The transcription engine can't be used right now, for example its API key isn't set.
    The message names what to fix."""

    status_code = 503


class TranscriptionRateLimitedError(AppError):
    status_code = 429


class TranscriptionFailedError(AppError):
    status_code = 502


class TrackAnalysisFailedError(AppError):
    """The ML service could not read one phone's recording, so its tracks could not be lined up."""

    status_code = 502


class SummaryUnavailableError(AppError):
    """The summarizer can't be used right now, for example its API key isn't set.
    The message names what to fix."""

    status_code = 503


class SummaryRateLimitedError(AppError):
    status_code = 429


class SummaryTooLongError(AppError):
    """The transcript doesn't fit in one request to the chosen model."""

    status_code = 413


class SummaryFailedError(AppError):
    status_code = 502


class NothingToSummarizeError(AppError):
    status_code = 422


class InviteNotFoundError(AppError):
    """Unknown token or id. Same 404 for both, so a response never confirms whether a
    guessed token was ever real."""

    status_code = 404


class InviteExpiredError(AppError):
    status_code = 410


class InviteRevokedError(AppError):
    status_code = 410


class InviteAlreadyUsedError(AppError):
    """A different user already accepted this token  - see
    docs/adr/0018-invite-acceptance-not-email-bound.md. The same user re-accepting is
    success, not this error."""

    status_code = 409


class InviteAlreadyPendingError(AppError):
    """An unexpired, unrevoked invite for this email already exists in the workspace."""

    status_code = 409


class AlreadyWorkspaceMemberError(AppError):
    """The invited email already belongs to a member of this workspace."""

    status_code = 409


class MeetingNotFoundError(AppError):
    """Also used when the caller may not see the meeting, so a response never confirms it exists."""

    status_code = 404


class AttendeeNotFoundError(AppError):
    status_code = 404


class InvalidAttendeeError(AppError):
    """An attendee that cannot be added: not a member of the workspace, or a bad guest name."""

    status_code = 422


class DuplicateAttendeeError(AppError):
    status_code = 409


class CannotRemoveHostError(AppError):
    status_code = 409


class MeetingLockedError(AppError):
    """The meeting is processing or done, so attendees, consent and audio can no longer change."""

    status_code = 409


class ConsentMissingError(AppError):
    """Processing needs every attendee's consent. The message names who is missing."""

    status_code = 409


class AudioNotUploadedError(AppError):
    status_code = 409


class AudioTooLargeError(AppError):
    status_code = 413


class NothingToRetryError(AppError):
    status_code = 409


class CannotConsentForError(AppError):
    """Only you can agree for yourself. The host can only answer for a named guest."""

    status_code = 403


class MemberNotFoundError(AppError):
    status_code = 404


class OwnerCannotLeaveError(AppError):
    """The owner must hand the workspace to someone else first."""

    status_code = 409


class InvalidRoleChangeError(AppError):
    status_code = 409


class AccountOwnsSharedWorkspacesError(AppError):
    """The account owns a workspace other people are in. The message says how to hand it over."""

    status_code = 409


class ReauthenticationFailedError(AppError):
    """Wrong password or Google sign-in when confirming a risky action. 403, not 401, so the app does not treat
    it as an expired session."""

    status_code = 403


class EnrollmentRequiredError(AppError):
    """Joining or hosting a recording needs a finished voiceprint, so the speaker can be named later."""

    status_code = 409


class WrongMeetingStateError(AppError):
    """The meeting is not in the state this step needs, for example joining after recording began."""

    status_code = 409


class ChunksMissingError(AppError):
    """The phone says it is done, but the server does not have every chunk. extra["missing"] lists them."""

    status_code = 409


class CannotSkipHostError(AppError):
    status_code = 409


class ParticipantNotFoundError(AppError):
    status_code = 404


class ProjectNotFoundError(AppError):
    """Also raised when the project exists but the caller cannot see it, so a response never confirms that
    someone else's project id is real."""

    status_code = 404


class ProjectNameTakenError(AppError):
    status_code = 409


class ProjectArchivedError(AppError):
    """New meetings and new recordings are blocked in an archived project. Everything already there stays."""

    status_code = 409


class ProjectMemberNotFoundError(AppError):
    status_code = 404


class InvalidProjectMemberError(AppError):
    """The person is not a member of the project's workspace."""

    status_code = 422


class DuplicateProjectMemberError(AppError):
    status_code = 409


class ProjectNotArchivedError(AppError):
    """A project must be archived before it can be deleted, so a delete is never one click away from a live project."""

    status_code = 409


class MeetingBusyError(AppError):
    """A meeting that is being recorded, uploaded or processed cannot be deleted: files are still arriving."""

    status_code = 409
