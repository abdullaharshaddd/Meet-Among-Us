# 0036 — Deleting projects and meetings

## Context

Projects and meetings could be archived or left alone, but never removed, and only account deletion cleaned up R2.
Teams need to delete a finished project or a meeting recorded by mistake, including its audio.

## Options considered

- Delete files first, then rows. A storage outage would block deleting, or leave rows pointing at missing files.
- Soft-delete only. The audio would stay in R2 forever.
- Delete rows first and commit, then clean R2 and log what could not be removed.

## Decision

- `DELETE /projects/{id}`: workspace owner or admin only, and the project must already be archived (409 otherwise).
  Refused with 409 while any of its meetings is recording, uploading, ready for alignment or processing.
- `DELETE /meetings/{id}`: the host or a workspace owner/admin. Same busy statuses give 409. A project lead who is
  not the host cannot delete.
- Rows go first through ON DELETE CASCADE and are committed. Then `storage_cleanup.remove` deletes the keys saved
  on the rows (covers chunks still on the pre-project layout), the project or meeting prefix, and the old
  `meetings/{id}/` prefix.
- A storage failure never turns into an error and never brings the rows back. Each leftover prefix is logged at
  ERROR with "R2 leftover", so it can be deleted by hand.
- Deleting a workspace is not built yet.
- Migration `e9a4c6b13d78` adds an index on `beacon_plays.meeting_id`.

## Consequences

- A failed cleanup costs storage, not correctness, and is visible in the logs.
- Deleting is irreversible; the archive step is the only guard for projects.
