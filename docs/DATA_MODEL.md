# DATA_MODEL.md — Schema Contract

This file is the **single source of truth for the data model**. Nothing gets a field that isn't here. To add one, edit this file first and get agreement.

Conventions: UUIDv7 primary keys, `timestamptz` in UTC, `snake_case`, soft-delete via `deleted_at` where noted.

---

## Milestone 1 tables

### `users`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `email` | citext | unique |
| `password_hash` | text | null when Google-only |
| `google_sub` | text | unique, nullable — Google's stable user ID |
| `display_name` | text | |
| `avatar_url` | text | nullable |
| `enrollment_status` | enum | `not_started` / `in_progress` / `complete` / `failed` |
| `created_at`, `updated_at` | timestamptz | |

Soft gate: users with `enrollment_status != 'complete'` can browse everything but cannot join a meeting.

### `refresh_tokens`
One row per issued refresh token. Needed so a stolen/replayed refresh token can be detected and
revoked — a stateless JWT alone can't be revoked before it expires. See
docs/adr/0010-refresh-token-rotation.md.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK — also embedded in the JWT as its `jti` claim |
| `user_id` | uuid | FK → users |
| `family_id` | uuid | shared by every token in one rotation chain; a fresh login starts a new chain (its own `id` becomes the family root) |
| `revoked_at` | timestamptz | nullable — set when rotated away or when reuse is detected |
| `expires_at` | timestamptz | mirrors the JWT's own `exp`; kept for a future cleanup job, not re-checked at refresh time since `jwt.decode` already enforces it |
| `created_at` | timestamptz | |

### `voiceprints`
Keyed by **user, not project** — one voiceprint reused across every workspace and meeting.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `user_id` | uuid | FK → users, unique |
| `centroid` | vector(192) | rolling centroid. ECAPA-TDNN output is 192-dim |
| `sample_count` | int | how many embeddings are folded in |
| `intra_speaker_variance` | float | mean pairwise cosine distance across enrollment samples — used to calibrate the threshold empirically |
| `match_threshold` | float | default 0.75, per-user overridable |
| `model_version` | text | e.g. `ecapa-voxceleb-v1`. Invalidate centroids on model change. |
| `updated_at` | timestamptz | |

### `enrollment_samples`
Kept so centroids can be recomputed if the model changes.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `user_id` | uuid | FK |
| `audio_key` | text | R2 object key |
| `language` | enum | `en` / `ur` / `mixed` |
| `duration_sec` | float | |
| `snr_db` | float | quality gate metric |
| `speech_duration_sec` | float | post-VAD, must be ≥ 15s (`min_speech_seconds`, ADR-0013) |
| `embedding` | vector(192) | |
| `accepted` | bool | false if it failed the quality gate |
| `rejection_reason` | text | nullable |
| `created_at` | timestamptz | |

### `workspaces`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `name` | text | |
| `owner_user_id` | uuid | FK → users. Exactly one, transferable. |
| `join_code` | text | unique, 8-char Crockford Base32, uppercase, no dash stored. Permanent — shared verbally or by screenshot — until an owner/admin regenerates it. See docs/adr/0016-two-workspace-join-mechanisms.md. |
| `code_joining_enabled` | bool | default true. Owner/admin can disable code-joining entirely without touching the code itself. |
| `created_at` | timestamptz | |

### `workspace_members`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `workspace_id` | uuid | FK |
| `user_id` | uuid | FK |
| `role` | enum | `owner` / `admin` / `member` |
| `can_create_projects` | bool | **Deprecated, unused** (ADR-0035). Only owners and admins create projects. Column kept, no longer read for decisions |
| `joined_at` | timestamptz | |

Unique on `(workspace_id, user_id)`.

### `invites`
Covers both workspace invites and project invites. Only email invites now — the shareable
code moved to `workspaces.join_code` (and already lived on `projects.join_code`), so every
row here is a targeted, single-use, auditable invite. See
docs/adr/0016-two-workspace-join-mechanisms.md.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `scope` | enum | `workspace` / `project` — `project` still unused: project membership is managed after joining the workspace |
| `workspace_id` | uuid | FK |
| `project_id` | uuid | nullable, FK → projects, on delete cascade. Required when scope=`project` |
| `email` | citext | NOT NULL — every invite is targeted now |
| `token` | text | unique, 32-byte urlsafe. Used in the emailed link. |
| `invited_by_user_id` | uuid | FK |
| `expires_at` | timestamptz | 7 days |
| `accepted_at` | timestamptz | nullable |
| `accepted_by_user_id` | uuid | FK → users, nullable. Recorded separately from `email` because acceptance isn't email-bound — see docs/adr/0018-invite-acceptance-not-email-bound.md. |
| `revoked_at` | timestamptz | nullable — set when an owner/admin revokes a pending invite |
| `email_status` | enum | `sending` / `sent` / `failed`. Backs the UI's pending-invite status. See docs/adr/0017-gmail-smtp-behind-notifier.md. |
| `email_error` | text | nullable — last send failure reason, shown to the inviting admin |
| `created_at` | timestamptz | |

### `projects`
Built by migration `d7f3b2a91c54`. See docs/adr/0035-projects-and-project-membership.md.

A scoped container for meetings. Owners and admins see every project in their workspace; everyone else sees only
the projects they are a member of.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `workspace_id` | uuid | FK → workspaces, on delete cascade, not null |
| `name` | citext | unique within a workspace, archived projects included |
| `description` | text | nullable |
| `created_by` | uuid | nullable, FK → users, on delete set null |
| `created_at` | timestamptz | |
| `archived_at` | timestamptz | nullable. Archived: no new meetings or recordings, everything else unchanged |

Also unique on `(id, workspace_id)`, the target of the composite foreign keys below.

### `project_members`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `project_id` | uuid | FK `(project_id, workspace_id)` → projects, on delete cascade |
| `workspace_id` | uuid | FK `(workspace_id, user_id)` → workspace_members, on delete cascade |
| `user_id` | uuid | |
| `role` | enum | `lead` / `member` |
| `added_by` | uuid | nullable, FK → users, on delete set null |
| `added_at` | timestamptz | |

Unique on `(project_id, user_id)`. The two composite keys make the database refuse someone who is not in the
project's workspace, and remove their project memberships when they leave the workspace. Owners and admins
need no row.

### `recording_tracks`
*Approved 2026-11-13 (ADR-0032, 0033, 0034). Migration not written yet.*

One row per device that joined a meeting. Created when the attendee joins, so it also records who joined.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `user_id` | uuid | FK → users, nullable, on delete set null — whose device |
| `device_label` | text | e.g. "Vanillah's Pixel 6" |
| `sample_rate` | int | 16000 |
| `is_beacon_device` | bool | true for the host's phone, the one that plays the chirp |
| `chirp_start_played_at` | timestamptz | nullable. Host device clock when the start chirp was played. Diagnostics only |
| `chirp_end_played_at` | timestamptz | nullable. Same, for the end chirp |
| `started_at_device_clock` | timestamptz | nullable. Device's own clock — unreliable, kept for diagnostics |
| `chirp_start_offset_ms` | float | nullable. The earliest chirp heard in this track: this track's time minus the reference track's time for the same chirp (ADR-0038). Zero for the reference. Null for a one-track meeting or when no chirp was heard. An offset found from the sound instead (ADR-0040) is not stored here |
| `chirp_end_offset_ms` | float | nullable. The same, for the latest chirp heard, only when it is at least 30 s after the earliest. Otherwise null |
| `clock_drift_ppm` | float | nullable. How much faster or slower this phone's clock runs than the reference, from the two offsets. Null when there is no second chirp 30 s or more after the first ("not enough signal") |
| `global_offset_ms` | float | nullable. The shift that lines this track up with the reference. Equals `chirp_start_offset_ms` when the chirp was heard; when it was not, the offset found by lining the sound up (ADR-0040). Null only when neither worked |
| `is_reference` | bool | the phone that heard everybody best (smallest average shortfall, ADR-0040), chosen by the align step. It is the track that gets transcribed. A one-track meeting marks its only track |
| `status` | enum | `joined` / `recording` / `uploading` / `uploaded` / `skipped` / `aligned` / `failed` |
| `total_chunks` | int | nullable, sent by the phone when it finishes uploading |
| `chunks_received` | int | |

Unique on `(meeting_id, user_id)`. `skipped` is set by the host for a participant who will never upload.

### `beacon_plays`
Every chirp the host's phone played, so a manual replay is not lost. The start and end columns on the
track only hold the first two.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `kind` | enum | `start` / `end` / `manual` |
| `played_at_device_clock` | timestamptz | host's device clock |
| `recorded_by_user_id` | uuid | nullable, FK → users, on delete set null. Must be `meetings.host_user_id` |
| `created_at` | timestamptz | |

### `audio_chunks`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `track_id` | uuid | FK → recording_tracks, on delete cascade |
| `sequence` | int | 0-based, gapless |
| `audio_key` | text | The full R2 key, always saved whole and never rebuilt from ids: `workspaces/{workspace_id}/projects/{project_id}/meetings/{meeting_id}/raw/{user_id}/chunk_{sequence:05d}.aac`. Rows from before projects still hold `meetings/{meeting_id}/{user_id}/chunk_{sequence}.aac` until `scripts/move_audio_to_project_layout.py` runs |
| `duration_sec` | float | ~30, counted from AAC frames on the phone |
| `recorded_started_at` | timestamptz | device clock when the chunk began. Diagnostics only |
| `size_bytes` | bigint | |
| `checksum` | text | sha256, for idempotent retry |
| `uploaded_at` | timestamptz | nullable. Null until the object is confirmed in R2 |

Unique on `(track_id, sequence)` — makes retries idempotent. The user id in the key comes from the
login token, never from the request body.

---

## Meetings and their results

Built by migration `5b9ad24f5c5e`. Approved 2026-11-13.

Decisions behind this design:
- **Meetings belong to a project** (migration `d7f3b2a91c54`, ADR-0035). `workspace_id` stays for fast checks, and a
  composite foreign key keeps the project in the same workspace.
- **Who sees a meeting:** everyone who can see its project: its members, and the workspace owner and admins. Everyone
  else gets 404, as do other workspaces. Joining and recording are limited to the meeting's attendees.
- **A rename is a mapping row** (`speaker_renames`), not a per-segment field. An Unknown Speaker number is one voice for the
  whole meeting, so one row fixes every segment and can be undone without rewriting segments.
- **Consent hangs off the attendee row** (`consent_records.attendee_id`), so there is one place to anonymise when an
  account is deleted. `consent_given_at` is therefore not on the attendee.
- **Recording-era fields are left out until the recorder exists:** `kind`, `scheduled_start`, `actual_start/end`,
  `consent_required` (consent is always required), `is_recording_device`.
- `meetings.status` has four values, the states the app shows. The recorder adds `lobby`, `recording`, `uploading` and `ready_for_alignment` (see below).

### `meetings`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `workspace_id` | uuid | FK → workspaces, on delete cascade |
| `project_id` | uuid | not null. Composite FK `(project_id, workspace_id)` → projects `(id, workspace_id)`, on delete cascade |
| `title` | text | |
| `host_user_id` | uuid | FK → users, nullable, on delete set null. Null means the host deleted their account ("Former member") |
| `status` | enum | `waiting_for_audio` / `lobby` / `recording` / `uploading` / `ready_for_alignment` / `processing` / `done` / `failed`. The last upload moves a meeting from `ready_for_alignment` to `processing` by itself (ADR-0037) |
| `processing_started_at` | timestamptz | nullable. Lets startup spot a meeting stuck in `processing` after a server restart |
| `transcribed_at` | timestamptz | nullable. Set when the transcript is saved |
| `summarized_at` | timestamptz | nullable. Set when the summary is saved |
| `failed_step` | enum | nullable: `align` / `transcript` / `summary`. The step to retry (ADR-0037) |
| `failure_reason` | text | nullable. A readable sentence, never a stack trace or a key |
| `created_at`, `updated_at` | timestamptz | |

Index on `(workspace_id, created_at)`.

Status moves: `waiting_for_audio` → (audio confirmed and every attendee has consented) → `processing` → `done`
or `failed`. A failed meeting can be retried: the steps already saved (`transcribed_at`, `summarized_at`)
are kept and only the failed step runs again. Audio can be replaced while the meeting is `waiting_for_audio`
or `failed`.

### `meeting_attendees`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `user_id` | uuid | nullable, FK → users, on delete set null |
| `guest_name` | text | nullable, set only for a named outside guest |
| `former_member` | bool | default false. True after the account was deleted: `user_id` is then null and the app shows "Former member" |
| `created_at` | timestamptz | |

Constraint: exactly one of (`user_id` is not null), (`guest_name` is not null), (`former_member` is true).
Unique on `(meeting_id, user_id)` where `user_id` is not null. Guest names are unique per meeting, ignoring case.
The host is always an attendee (a service rule, not a constraint).

### `consent_records`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `attendee_id` | uuid | FK → meeting_attendees, on delete cascade, unique. One current answer per attendee |
| `granted` | bool | false means the attendee declined |
| `granted_at` | timestamptz | when the answer was given |
| `method` | enum | `in_app` / `verbal_attested_by_host` (the host answering for a named guest) |
| `recorded_by_user_id` | uuid | nullable, FK → users, on delete set null. The host who attested, for `verbal_attested_by_host` |
| `notice_version` | text | which wording the person agreed to, for example `2026-11-v1`. It names the outside services audio is sent to |

Rule: processing starts only when every attendee has a row with `granted = true`. The host can remove any attendee
who declines or does not show up (never the host themselves), so one missing person cannot block processing forever.
Attendees can only be changed while the meeting is `waiting_for_audio` or `failed`.

### `meeting_audio`
One uploaded file per meeting. Kept for the dev script (`attach_audio_to_meeting.py`) until alignment can feed processing from recorded chunks.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade, unique |
| `audio_key` | text | R2 object key: `workspaces/{w}/projects/{p}/meetings/{m}/legacy/{uuid}.{fmt}` (older rows: `meetings/{meeting_id}/{uuid}.{fmt}`) |
| `audio_format` | enum | `flac` / `wav` / `m4a` / `webm` / `ogg` |
| `size_bytes` | bigint | nullable, filled when the upload is confirmed |
| `duration_sec` | float | nullable, filled by processing. Over 1800 s fails the meeting with a readable reason |
| `upload_requested_at` | timestamptz | |
| `uploaded_at` | timestamptz | nullable. Set when the app confirms the upload. Null means still waiting |

### `transcript_segments`
Never edited after saving. Renames live in `speaker_renames`.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `position` | int | 1-based turn number. This is the number citations use. Unique with `meeting_id` |
| `start_sec`, `end_sec` | float | |
| `text` | text | exactly what the engine heard. Urdu script for Urdu speech. Summaries read this |
| `text_roman` | text | nullable. The same words in Roman Urdu (Latin letters), made by transliteration (ADR-0041). Null when the segment is English, or when the transliteration step failed. The app shows this when set and falls back to `text` |
| `language` | enum | `ur` / `en` / `mixed` / `unknown` (from the script of `text`) |
| `speaker_kind` | enum | `member` / `unknown` / `unclear` |
| `speaker_user_id` | uuid | nullable, FK → users, on delete set null. With kind `member` and a null id, the app shows "Former member" |
| `unknown_number` | int | nullable, set when kind is `unknown` (the N in "Unknown Speaker N") |
| `evidence` | jsonb | nullable. Best score, runner-up, margin, floor. For debugging, never shown to users |

### `speaker_renames`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `unknown_number` | int | which "Unknown Speaker N" |
| `attendee_id` | uuid | FK → meeting_attendees, on delete cascade. A member or a guest. Typing a new outside name first creates a guest attendee |
| `renamed_by_user_id` | uuid | nullable, FK → users, on delete set null |
| `created_at` | timestamptz | |

Unique on `(meeting_id, unknown_number)`. Applies to every segment, decision and action item that carries
that number. Not used to build voiceprints. "Unclear" cannot be renamed, since it is not a voice group.

### `summaries`
One per meeting. Summary sentences and key points are never queried one by one, so they stay as JSON.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade, unique |
| `engine`, `model` | text | for example `groq`, `openai/gpt-oss-120b` |
| `attempts` | int | 2 means the first reply failed the checks |
| `parts` | int | 1 for one request, more when a long transcript was split and merged |
| `dropped_decisions`, `dropped_action_items` | int | items removed because the transcript did not back them (ADR-0026) |
| `sentences` | jsonb | list of `{text, turns: [int], warnings: [text]}` |
| `key_points` | jsonb | same shape |
| `created_at` | timestamptz | |

### `decisions`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `position` | int | order in the summary |
| `decision` | text | |
| `quote` | text | copied from a cited turn, original script |
| `turns` | int[] | citations: `transcript_segments.position` values. Time and speaker are read from the segments, so a rename shows up in citations too |
| `decided_by_attendee_id` | uuid | nullable, FK → meeting_attendees, on delete set null |
| `decided_by_unknown_number` | int | nullable |
| `warnings` | text[] | |

### `action_items`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `meeting_id` | uuid | FK → meetings, on delete cascade |
| `position` | int | |
| `task` | text | |
| `deadline_text` | text | nullable, as said, not parsed |
| `quote` | text | |
| `turns` | int[] | citations, as in `decisions` |
| `owner_attendee_id` | uuid | nullable, FK → meeting_attendees, on delete set null |
| `owner_unknown_number` | int | nullable |
| `warnings` | text[] | |
| `done_at` | timestamptz | nullable. Null means not done |
| `done_by_user_id` | uuid | nullable, FK → users, on delete set null |

Who is named, for decisions and action items: if the attendee id is set, that attendee (a guest name, a member,
or "Former member"). Otherwise, if the unknown number is set, the renamed name or "Unknown Speaker N".
Otherwise "owner not identified" or "speaker not identified". Any attendee may mark an item done or undone.

### What deleting an account touches
| Data | On account deletion |
|---|---|
| `users`, `voiceprints`, `enrollment_samples`, `refresh_tokens` | Deleted, with the enrollment audio in R2 |
| `invites` they sent | All deleted (pending or not, since `invited_by_user_id` cannot stay empty). `accepted_by_user_id` is set to null |
| `workspace_members` | Their rows are deleted, and `project_members` rows follow through the composite foreign key |
| Workspaces they own | Sole member: the workspace goes, with its meetings, audio in R2 and everything under them (cascade). Otherwise deletion is blocked until ownership is transferred |
| `meetings.host_user_id`, `transcript_segments.speaker_user_id`, `speaker_renames.renamed_by_user_id`, `consent_records.recorded_by_user_id`, `action_items.done_by_user_id` | Set to null |
| `meeting_attendees` | `user_id` set to null and `former_member` set to true, so transcripts, attendee lists and task owners read "Former member" |
| `consent_records` | Kept, because they belong to the attendee row. The record that the person agreed stays with the meeting |

### Indexes
`meetings (workspace_id, created_at)`, `meetings (project_id, created_at)`, `projects (workspace_id)`, `project_members (user_id)`, `project_members (project_id)`, `beacon_plays (meeting_id)`, `meeting_attendees (user_id)`, `transcript_segments (meeting_id, position)` unique.
The migration also declares `ix_workspace_members_user_id` and `ix_invites_workspace_id_email` in the models, which already
existed in the database, so `alembic check` is clean.

---

## Reserved for later milestones — do not build yet

`decision_status_history`, `embeddings_index`, `agent_tool_calls`, and the projects tables marked above.

Listed here only so nobody accidentally reuses these names for something else.

---

## Key invariants

1. A voiceprint belongs to a **user account**, never to a project or a meeting.
2. Guests never have voiceprints, accounts, or recording tracks.
3. `audio_chunks.sequence` must be gapless per track (checked against the phone's `total_chunks`) before that track is `uploaded`. A meeting becomes `ready_for_alignment` when every joined, non-skipped track is `uploaded`.
4. Every meeting has exactly one `is_reference = true` track once the align step has run. A one-track meeting skips the matching and only marks its track, with offsets left null. This is also how the pipeline knows the step is done.
5. A user can be in many workspaces; a voiceprint is shared across all of them.
6. Exactly one `workspace_members` row per workspace has `role='owner'`, matching `workspaces.owner_user_id`. Transfer, never delete-and-recreate.
7. An `invites` row's `accepted_by_user_id` need not match its `email` — whoever holds the token and is signed in can accept it.
8. Every meeting belongs to one workspace. Someone who may not see it gets 404, never 403.
9. A meeting cannot enter `processing` unless every attendee has a granted consent record.
10. Segments are never edited. A rename is a `speaker_renames` row, and citations are turn numbers.
11. A guest has no account and no voiceprint. "Unknown Speaker N" and "Unclear" are labels, never attendees. A
    `former_member` attendee is neither a guest nor an account.
12. Only members who are attendees are passed to speaker matching as `participant_user_ids`.

### What deleting a project or a meeting touches (ADR-0036)
`DELETE /projects/{id}` (owner/admin, project archived first) and `DELETE /meetings/{id}` (host or owner/admin) are refused
with 409 while a meeting is recording, uploading, ready for alignment or processing. Otherwise the rows are deleted and
committed first: a project takes its meetings, attendees, consent, tracks, chunks, beacon plays, results and
`project_members` with it (ON DELETE CASCADE). Then the R2 prefix is removed (`workspaces/{w}/projects/{p}/` or
`.../meetings/{m}/`), plus every key saved on the rows and the old `meetings/{m}/` prefix. If R2 fails, the rows stay
deleted and the leftover prefix is logged ("R2 leftover").
