# 0037 — One processing chain for both upload paths, started by the last upload

## Context

Meetings recorded on phones stopped at `ready_for_alignment`: nothing aligned the tracks or started transcription.
The older single-file upload (used by `scripts/attach_audio_to_meeting.py`) already ran transcript and summary in
the background (ADR-0030). Four meetings were stuck waiting.

## Options considered

- A second job just for chunk meetings. Two pipelines to keep in step.
- One chain, with the audio source the only difference. One place for retry, recovery and failure reasons.
- A queue and worker. Still more than one API process needs (see ADR-0030).

## Decision

`meeting_processing_service` runs three steps: **align**, **transcript**, **summary**. The next step is whatever
is not done yet (no reference track, no `transcribed_at`, no `summarized_at`), so a retry or a restart recovery
resumes there and keeps what succeeded. A single-file meeting has no tracks, so the align step does not apply to it.

The transcript step reads the single-file audio when there is one, otherwise it joins the reference track's chunks.

Processing starts when the last non-skipped track finishes uploading (after `end`, `chunks/finish` or
`skip-recording`), and the host can start it with `POST /meetings/{id}/process` for a meeting waiting at
`ready_for_alignment`. Both check consent first. The automatic start only leaves the meeting waiting if consent is
missing, so it never breaks an upload call.

## Consequences

- `failed_step` gains `align`, which needs a migration.
- A failed align or transcript step does not repeat the work before it.
- Still one API process only. The steps would not change under a queue.
