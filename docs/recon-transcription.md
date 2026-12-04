# Transcription Reconnaissance Report

**Date:** 2026-12-03  
**Scope:** Read-only investigation of `Meet-Among-Us` prior to meeting transcription work.

> **Key finding upfront:** Whisper-based bilingual transcription (Groq `whisper-large-v3` default + ElevenLabs `scribe_v2` comparison), speaker attribution, summarization, and persistence to `transcript_segments` are **already implemented** for the legacy single-file upload flow (`meeting_audio` -> `POST /meetings/{id}/audio/complete` -> `meeting_processing_service.run`). However, the newer **multi-device chunked recording pipeline** (`recording_tracks` + `audio_chunks`, Phase 6) stops at `meeting.status = "ready_for_alignment"` and is **not** wired into transcription or processing yet.

---

## 1. Data Model

### Summary of existing tables and models

All meeting, participant, recording, voiceprint, and transcript tables already exist in `docs/DATA_MODEL.md`, SQLAlchemy models, and Alembic migrations (`backend/alembic/versions/`):

| Domain | Table | SQLAlchemy Model | Migration |
|---|---|---|---|
| Users & voiceprints | `users`, `voiceprints`, `enrollment_samples` | `User` (`backend/app/models/user.py`), `Voiceprint` (`backend/app/models/voiceprint.py`), `EnrollmentSample` (`backend/app/models/enrollment_sample.py`) | `1a5810cab1c2`, `510d52ee6228` |
| Meetings & participants | `meetings`, `meeting_attendees`, `consent_records` | `Meeting`, `MeetingAttendee`, `ConsentRecord` (`backend/app/models/meeting.py`) | `5b9ad24f5c5e`, `d7f3b2a91c54` |
| Legacy single-file audio | `meeting_audio` | `MeetingAudio` (`backend/app/models/meeting.py`) | `5b9ad24f5c5e` |
| Multi-device recording | `recording_tracks`, `audio_chunks`, `beacon_plays` | `RecordingTrack`, `AudioChunk`, `BeaconPlay` (`backend/app/models/recording.py`) | `c4e1a7d92b30`, `e9a4c6b13d78` |
| Transcript & speakers | `transcript_segments`, `speaker_renames` | `TranscriptSegment`, `SpeakerRename` (`backend/app/models/meeting_result.py`) | `5b9ad24f5c5e` |
| Post-transcript intelligence | `summaries`, `decisions`, `action_items` | `Summary`, `Decision`, `ActionItem` (`backend/app/models/meeting_result.py`) | `5b9ad24f5c5e` |

### Relevant quotes from `docs/DATA_MODEL.md`

- **`meetings` (`docs/DATA_MODEL.md:223-244`):**
  > `status` | enum | `waiting_for_audio` / `lobby` / `recording` / `uploading` / `ready_for_alignment` / `processing` / `done` / `failed`. The four recorder values are approved (ADR-0034), not yet migrated
  > `processing_started_at` | timestamptz | nullable. Lets startup spot a meeting stuck in `processing` after a server restart
  > `transcribed_at` | timestamptz | nullable. Set when the transcript is saved
  > `summarized_at` | timestamptz | nullable. Set when the summary is saved
  > `failed_step` | enum | nullable: `transcript` / `summary`. The step to retry
  *(Note: the four recorder statuses were subsequently migrated in `backend/alembic/versions/c4e1a7d92b30_recording_tracks_chunks_and_beacons.py`.)*

- **`meeting_attendees` (`docs/DATA_MODEL.md:246-258`):**
  > Constraint: exactly one of (`user_id` is not null), (`guest_name` is not null), (`former_member` is true).
  > Unique on `(meeting_id, user_id)` where `user_id` is not null. Guest names are unique per meeting, ignoring case.

- **`meeting_audio` (`docs/DATA_MODEL.md:276-289`):**
  > One uploaded file per meeting. Kept for the dev script (`attach_audio_to_meeting.py`) until alignment can feed processing from recorded chunks.
  > `audio_key`: `workspaces/{w}/projects/{p}/meetings/{m}/legacy/{uuid}.{fmt}`
  > `audio_format`: `flac` / `wav` / `m4a` / `webm` / `ogg`
  > `duration_sec`: nullable, filled by processing. Over 1800 s fails the meeting with a readable reason

- **`recording_tracks` & `audio_chunks` (`docs/DATA_MODEL.md:148-202`):**
  > `recording_tracks`: One row per device that joined a meeting. ... `status`: `joined` / `recording` / `uploading` / `uploaded` / `skipped` / `aligned` / `failed` ... `chirp_start_offset_ms`, `chirp_end_offset_ms`, `clock_drift_ppm`, `global_offset_ms`, `is_reference`.
  > `audio_chunks`: `track_id`, `sequence` (0-based, gapless), `audio_key` (`workspaces/{workspace_id}/projects/{project_id}/meetings/{meeting_id}/raw/{user_id}/chunk_{sequence:05d}.aac`), `duration_sec` (~30), `size_bytes`, `checksum` (sha256), `uploaded_at`.

- **`transcript_segments` & `speaker_renames` (`docs/DATA_MODEL.md:290-318`):**
  > `transcript_segments`: Never edited after saving. Renames live in `speaker_renames`.
  > `position` (1-based turn number), `start_sec`, `end_sec`, `text`, `language` (`ur` / `en` / `mixed` / `unknown`), `speaker_kind` (`member` / `unknown` / `unclear`), `speaker_user_id` (nullable FK -> `users`), `unknown_number` (int, nullable), `evidence` (jsonb, nullable).
  > `speaker_renames`: Unique on `(meeting_id, unknown_number)`. Maps `unknown_number` -> `attendee_id` (member or guest).

### Relevant quotes from SQLAlchemy models

From `backend/app/models/meeting_result.py:19-62`:
```python
class SegmentLanguage(str, enum.Enum):
    UR = "ur"
    EN = "en"
    MIXED = "mixed"
    UNKNOWN = "unknown"

class SpeakerKind(str, enum.Enum):
    MEMBER = "member"
    UNKNOWN = "unknown"
    UNCLEAR = "unclear"

class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    __table_args__ = (UniqueConstraint("meeting_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    meeting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[SegmentLanguage] = mapped_column(_enum(SegmentLanguage, "segment_language"), nullable=False)
    speaker_kind: Mapped[SpeakerKind] = mapped_column(_enum(SpeakerKind, "speaker_kind"), nullable=False)
    speaker_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    unknown_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
```

From `backend/app/models/meeting.py:28-37, 147-161`:
```python
class MeetingStatus(str, enum.Enum):
    WAITING_FOR_AUDIO = "waiting_for_audio"
    LOBBY = "lobby"
    RECORDING = "recording"
    UPLOADING = "uploading"
    READY_FOR_ALIGNMENT = "ready_for_alignment"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"
```
`Meeting` (`backend/app/models/meeting.py:61-90`) stores `transcribed_at`, `summarized_at`, `processing_started_at`, `failed_step`, and `failure_reason`. `MeetingAudio` (`backend/app/models/meeting.py:147-161`) stores `audio_key`, `audio_format` (`flac`/`wav`/`m4a`/`webm`/`ogg`), `size_bytes`, `duration_sec`, `upload_requested_at`, and `uploaded_at`.

---

## 2. Audio Flow & Meeting Status Lifecycle

Audio reaches Cloudflare R2 exclusively through **presigned PUT URLs** generated by `backend/app/core/storage.py:presign_put` (S3-compatible `boto3` client, 900s expiry). Three distinct audio upload flows exist today:

### A. Multi-device chunked recording flow (Mobile app — Phase 6, ends before transcription)
1. **Screens:** `mobile/src/app/(app)/live/[id].tsx` dispatches by `tracks.meeting_status` to `LobbyView.tsx`, `RecordingView.tsx`, and `UploadView.tsx` (`mobile/src/features/recording/`).
2. **Capture:** `useChunkRecorder.ts` records continuous 16 kHz mono 64 kbps AAC (ADTS) via `expo-audio` (`outputFormat: "aac_adts"` on Android) and slices frame-aligned 30-second chunks (`adts.ts`), computing SHA-256 checksums and writing to a persistent local queue (`uploadQueue.native.ts`).
3. **Sync beacon:** `RecordingView.tsx` plays `sync-chirp.wav` via `beacon.ts` at start, end, and manual replay, reporting to `POST /meetings/{id}/beacon`.
4. **Chunk upload:** After `POST /meetings/{id}/end`, `useUploadRunner.ts` loops over pending chunks:
   - `POST /meetings/{id}/chunks/upload-url` (`backend/app/routers/recording.py:97`) -> creates/updates `AudioChunk` with key `workspaces/{w}/projects/{p}/meetings/{m}/raw/{user_id}/chunk_{seq:05d}.aac` and returns presigned PUT URL (`audio/aac`).
   - `expo-file-system/legacy` `uploadAsync` PUTs raw bytes straight to R2.
   - `POST /meetings/{id}/chunks/{sequence}/confirm` verifies existence via `storage.object_size()` (`head_object`) and sets `uploaded_at`.
   - `POST /meetings/{id}/chunks/finish` checks `0..total_chunks-1` are gapless and marks the track `uploaded`.
5. **Current terminal state:** `recording_service._move_on_when_everyone_is_done()` (`backend/app/services/recording_service.py:337-346`) sets `meeting.status = MeetingStatus.READY_FOR_ALIGNMENT` once every non-skipped track is `uploaded`. **Nothing consumes `ready_for_alignment` yet.**

### B. Legacy single-file meeting upload flow (Backend + CLI script, no mobile screen)
1. **Upload URL:** Host calls `POST /meetings/{id}/audio/upload-url` (`backend/app/routers/meetings.py:125`) with `audio_format` (`flac`/`wav`/`m4a`/`webm`/`ogg`). Requires all attendees' consent (`409` otherwise). Writes `meeting_audio` (`workspaces/{w}/projects/{p}/meetings/{m}/legacy/{uuid}.{fmt}`) and returns presigned PUT URL + limits (`150 MB`, `7200 s`).
2. **PUT to R2:** Client (currently `scripts/attach_audio_to_meeting.py`, not mobile) PUTs the file to R2.
3. **Confirm & trigger:** Host calls `POST /meetings/{id}/audio/complete` (`backend/app/routers/meetings.py:135`). Verifies R2 object via `head_object`, rejects `> meeting_audio_max_bytes` (`413`), sets `meeting.status = MeetingStatus.PROCESSING`, returns `202`, and schedules `meeting_processing_service.run` in `BackgroundTasks`.

### C. Stateless clip & enrollment uploads
- **Workspace clips:** `POST /workspaces/{id}/uploads` -> R2 (`workspace-clips/{workspace_id}/{uuid}.{fmt}`), used synchronously by `/workspaces/{id}/identify`, `/transcribe`, and `/summarize` (driven by `/dev/transcribe` and `scripts/identify_clip.py`). Nothing is stored in DB.
- **Voice enrollment:** `POST /enrollment/uploads` -> R2 (`enrollment/{user_id}/{lang}/{uuid}.{fmt}`) -> `POST /enrollment/samples`.

### Meeting status lifecycle (`MeetingStatus`)
- **Single-file path:** `waiting_for_audio` -> `processing` -> `done` | `failed` (with `POST /meetings/{id}/retry` -> `processing`).
- **Multi-device path:** `waiting_for_audio` -> `lobby` -> `recording` -> `uploading` -> `ready_for_alignment` *(stalled — no transition to `processing` exists)*.

---

## 3. Backend Layering & Background Jobs

### End-to-end layering example: Meeting audio completion (`POST /meetings/{meeting_id}/audio/complete`)

1. **Router (`backend/app/routers/meetings.py:135-152`):** HTTP-only. Uses `Depends(get_current_user)` (`backend/app/core/deps.py`) for JWT verification, `Depends(get_db)` for a request-scoped sync SQLAlchemy `Session`, `BackgroundTasks`, and declares `response_model=MeetingStatusResponse` (`status_code=202`). Never touches ORM models directly.
2. **Service (`backend/app/services/meeting_service.py:336-367`):** Enforces permissions via `permissions.require_meeting_host()` (`backend/app/services/permissions.py:172` — returns 404 if caller lacks project access, 403 if not host). Acquires a row lock via `meeting_repository.get_for_update()`, checks consent and R2 object size, updates `audio` and `meeting.status = MeetingStatus.PROCESSING`, commits, and returns `(MeetingStatusResponse, should_start)`. Raises typed `AppError` subclasses (`backend/app/core/exceptions.py`), translated to HTTP JSON in one `@app.exception_handler(AppError)` (`backend/app/main.py:75-80`).
3. **Repository (`backend/app/repositories/meeting_repository.py:33-35, 142-143`):** Pure SQLAlchemy 2.0 sync queries (`select(...).with_for_update()`, `db.add()`, `db.flush()`). No permission checks or business rules.
4. **Model & Schema (`backend/app/models/meeting.py:61-90, 147-161`, `backend/app/schemas/meeting.py:78-88`):** `Meeting` and `MeetingAudio` ORM models with `UUID(as_uuid=True)` PKs (`uuid6.uuid7`) and `DateTime(timezone=True)` UTC timestamps; `MeetingStatusResponse` Pydantic v2 model (source of truth for `mobile/src/api/types.gen.ts`).

### Async / background jobs
- **No Celery, Redis, or external worker** (per `docs/adr/0030-background-processing.md`).
- Background work uses FastAPI **`BackgroundTasks`** (`meetings.py:150, 168`; also `invites.py` for SMTP emails per ADR-0017).
- `meeting_processing_service.run(session_factory, meeting_id)` (`backend/app/services/meeting_processing_service.py:70-106`) opens its own sync session (`session_scope` from `app/core/db.py`), commits before long-running R2/ML calls so DB connections aren't held open (`lines 138, 223`), and runs two checkpointed steps:
  1. `_transcript_step`: downloads audio from R2, calls `ml_client.audio_duration_sec`, calls `transcript_service.transcribe_audio`, saves `TranscriptSegment` rows (`meeting_result_repository.replace_segments`), sets `meeting.transcribed_at`.
  2. `_summary_step`: calls `summary_service.summarize_turns`, saves `Summary`, `Decision`, `ActionItem` rows, sets `meeting.summarized_at`.
- Errors raise `StepFailed(step, reason)` -> marks `meeting.status = MeetingStatus.FAILED` with `failed_step` and user-readable `failure_reason`, preserving any completed step for `/retry`.
- **Restart recovery:** `backend/app/startup.py:84-96` calls `meeting_processing_service.recover_interrupted()` during `lifespan` startup, marking any meeting stuck in `processing` as `failed` so it can be retried.
- **Periodic housekeeping:** `main.py:29` spawns `asyncio.create_task(keep_purging_expired_tokens())` (`startup.py:114-118`) to purge expired `refresh_tokens` hourly.

---

## 4. `/ml` Package Inventory

`ml/` is an isolated `uv` project (`ml/pyproject.toml`, CPU-only `torch`/`torchaudio`, `speechbrain`, `silero-vad`, `soundfile`, `numpy`, `requests`, `fastapi`, `uvicorn`) running as a separate local HTTP service on port 8500 (`ml/ml/service.py`, ADR-0014).

It **already contains full transcription and speaker-segmentation pipelines** (but **no blind clustering diarization** like pyannote and **no multi-track sync-chirp alignment** yet):

- `ml/ml/service.py`: Exposes `GET /version` (`API_VERSION = 2`), `GET /health`, `POST /duration`, `POST /embed`, `POST /segments`, `POST /transcribe`, `POST /summarize`.
- `ml/ml/audio.py`: Decodes WAV/FLAC via `soundfile` and MP4/AAC/WebM/OGG via `ffmpeg` subprocess -> 16 kHz mono float32 (`check_ffmpeg_installed()` runs at boot).
- `ml/ml/vad.py`: Silero VAD (`silero-vad` bundled weights) returning `(start_sec, end_sec)` speech intervals.
- `ml/ml/embedding.py`: SpeechBrain ECAPA-TDNN (`speechbrain/spkrec-ecapa-voxceleb`, CPU-only, `MODEL_VERSION = "ecapa-voxceleb-v1"`, 192-dim).
- `ml/ml/quality.py`: Enrollment quality gate (RMS, clipping, Silero speech duration >= 15s, SNR >= 15 dB).
- `ml/ml/segments.py`: Merges close VAD intervals (`merge_gap_sec=0.3`), drops `< 1.0s`, splits segments `> 8.0s` into `4.0s` windows (`absorb_under_sec=2.0`), and extracts normalised ECAPA embeddings per segment. *(Speaker matching against workspace `voiceprints` + `Unknown Speaker N` cosine grouping + `< 3.0s` `Unclear` labeling happens in `backend/app/services/speaker_id_service.py`, and word-to-turn overlap alignment happens in `backend/app/services/transcript_service.py`.)*
- `ml/ml/transcription/base.py`: `Transcriber` protocol (`Word`, `Transcript`), mixed Urdu-English steering `URDU_PROMPT`, `DEVANAGARI` regex + `script_warning()`, and `post_with_retry()` (3 retries with backoff / `retry-after` on 429).
- `ml/ml/transcription/engines.py`: `GroqWhisperTranscriber` (`whisper-large-v3`, `verbose_json`, `word` timestamps) and `ElevenLabsScribeTranscriber` (`scribe_v2`, `diarize="false"`, `word` timestamps).
- `ml/ml/transcription/pipeline.py`: `transcribe_samples()` encodes audio to 16 kHz mono FLAC, splits at the longest Silero VAD silence in the back half of a chunk if FLAC exceeds `groq_max_bytes` (24 MB), and shifts timestamps back onto a single timeline; `transcribe_auto()` runs auto-detect and retries once with `language="ur"` if any Devanagari characters appear (ADR-0027).
- `ml/ml/summarizer.py`: Prompted baseline summarizer (`ChatSummarizer` for Groq `openai/gpt-oss-120b` and Gemini `gemini-2.5-flash-lite`) with turn-citation grounding checks.

---

## 5. ADRs on Whisper Hosting & Job Queue

- **Where Whisper runs (`docs/adr/0023-transcriber-interface.md`, `0027-transcription-language-auto-with-urdu-retry.md`, `0014-ml-as-local-service.md`):**
  - **External API called from `/ml` (`http://localhost:8500`)**: **Groq Whisper (`whisper-large-v3`)** is the default (open-weight so a future fine-tuned model can replace/compare against it), with **ElevenLabs Scribe (`scribe_v2`)** as a comparison engine (`diarize=false`).
  - Not local Whisper, not Colab, and not HF Inference API in the live stack (though `ML_SERVICE_URL` is configurable in `backend/.env` so `/ml` can move to a GPU box later without changing backend code per ADR-0014).
  - Auto-detects language and retries once with `language="ur"` if Whisper outputs Devanagari (ADR-0027).
- **Job queue (`docs/adr/0030-background-processing.md`):**
  - Explicitly **rejected Celery/Redis** for now to avoid an extra service for a single-process API.
  - Uses **FastAPI `BackgroundTasks`** with two committed checkpoints (`transcript`, `summary`) and startup recovery (`recover_interrupted`). Moving to a real job queue is documented as the future multi-worker upgrade path.

---

## 6. Tests Structure & Coverage

- **Execution note:** `uv` is not installed/on PATH in this shell environment and `.venv` folders do not exist locally, so `uv run pytest` could **not** be executed during this recon. Findings below come from inspecting `backend/tests/conftest.py`, `backend/tests/meeting_helpers.py`, `backend/docker-compose.test.yml`, `ml/tests/`, and all test files.
- **Backend (`backend/tests/`, 23 test files, 246 `def test_` functions):**
  - Configured for local Docker Postgres + pgvector (`backend/docker-compose.test.yml`, port 54329) by default, or a separate Supabase test DB (`TEST_DB=remote`). `conftest.py` enforces a safety check (`same_project`) so tests never run against `DATABASE_URL`.
  - Runs each test inside a rolled-back outer transaction with `join_transaction_mode="create_savepoint"`. `TestClient(app)` overrides `get_db` and `get_session_factory` (`world` fixture in `meeting_helpers.py`) so `BackgroundTasks` run synchronously inside the same rolled-back session. R2 (`storage.*`), `ml_client.*`, and SMTP are monkeypatched.
  - **Coverage by file:** `test_meetings.py` (33 — creation, visibility, consent, `audio/upload-url`, `audio/complete`, `BackgroundTasks` processing, failure/retry, renames, tasks), `test_recording.py` (25 — lobby, join, begin, beacons, end, chunk upload/confirm/finish, skip), `test_speaker_id_service.py` (21), `test_projects.py` (19), `test_invites.py` (18), `test_auth.py` (16), `test_transcript_service.py` (13 — word-to-turn overlap, script language detection, `/workspaces/{id}/transcribe`), `test_account_deletion.py` (11), `test_deletion.py` (10), `test_workspaces.py` (10), `test_enrollment.py` (9), `test_member_management.py` (9), `test_summary_service.py` (9), `test_summary_parts.py` (7), `test_invite_email.py` (6), `test_migrations.py` (6 — offline SQL check verifying models match migrations & enum statuses), `test_dev_enroll.py` (5), `test_permissions.py` (5), `test_startup.py` (5), `test_reset_dev_data.py` (4), `test_chunk_presign.py` (2), `test_dev_transcribe.py` (2), `test_health.py` (1).
- **ML (`ml/tests/`, 5 test files, 58 `def test_` functions):**
  - Pure unit tests with `requests.post` / `vad` stubbed (no live API calls): `test_summarizer.py` (25), `test_transcription.py` (16 — Groq/ElevenLabs parsing, 429 retries, Devanagari detection, VAD silence splitting, auto-retry as `ur`), `test_segments.py` (7), `test_audio.py` (5), `test_quality.py` (5).

---

## 7. Gaps & Risks

1. **Multi-device chunked recording stops at `ready_for_alignment` (core pipeline break):**
   - The mobile app records 30s AAC chunks into `recording_tracks` / `audio_chunks` and stops at `meeting.status = "ready_for_alignment"`.
   - `meeting_processing_service._transcript_step()` (`backend/app/services/meeting_processing_service.py:125-155`) only reads `meeting_audio` (`legacy/` single file). There is **no** chunk-stitching, AAC->FLAC conversion, sync-chirp matched-filter alignment, drift solving, reference-track selection, or transition from `ready_for_alignment` into `processing`.
2. **Transcript visibility & coupling to summarization:**
   - `meeting_processing_service.process()` always runs transcript + summary back-to-back, and `mobile/src/app/(app)/meetings/[id]/index.tsx:473` only renders the tabs (`Summary`, `Transcript`, `Decisions`, `Action items`) when `meeting.status === "done" && meeting.summary` is truthy. If summary fails (or if you want transcript-only testing), the mobile UI hides the saved transcript.
3. **2-hour audio memory / HTTP / timeout bottlenecks:**
   - `meeting_processing_service._transcript_step()` downloads the full `audio_bytes` into backend RAM and sends the raw file over HTTP **three separate times** to `/ml` (`/duration`, `/transcribe`, `/segments`), where `/ml` decodes the full audio three times (`ml/ml/audio.py:decode` + FLAC re-encode in `pipeline.py:60`).
   - For a 2-hour meeting (up to 150 MB AAC), decoded float32 PCM is ~440 MB per decode, and CPU ECAPA-TDNN inference on hundreds of 4s windows in `/segments` risks exceeding `ml_client.find_segments`'s `timeout=300`.
4. **Duration limit contradiction in docs vs config:**
   - `docs/DATA_MODEL.md:286` and `docs/handoff/recording-upload.md:102` still say 1800 s (30 min), while `CLAUDE.md:42` and `backend/app/core/config.py:38` set `meeting_max_duration_sec = 7200` (2 hours).
5. **Groq free-tier rate/size limits & Devanagari double-billing:**
   - `transcribe_auto` (`ml/ml/transcription/pipeline.py:81-94`) re-transcribes the **entire** audio as `language="ur"` if even a single word contains Devanagari, doubling Groq requests and latency. Chunked Groq uploads (`> 24 MB` FLAC) run sequentially with no per-chunk checkpointing.
6. **Speaker matching accuracy & no single-mic clustering fallback:**
   - `docs/HANDOFF.md:69-71` and `docs/adr/0020-speaker-matching.md` report 0/55 turns named on real `Recordings/` clips (scores did not reach the `0.72` floor cap; `voiceprints.match_threshold` is ignored). `/ml` has no pyannote/clustering diarizer for unenrolled/single-mic fallback beyond cosine grouping of `Unknown Speaker N` (`> 3.0s`).
7. **No mobile file-upload UI for `meeting_audio`:**
   - Single-file upload (`meeting_audio`) is only reachable via `scripts/attach_audio_to_meeting.py`, not from the mobile app.
8. **Single-process `BackgroundTasks` limitation:**
   - Per ADR-0030, server restarts interrupt processing (recovered as `failed`), and `BackgroundTasks` does not scale past one API worker.

---

## 8. Proposed Implementation Plan (Max 8 Steps)

*(Assuming the goal is getting real recorded/uploaded meeting audio into timestamped `transcript_segments` in Postgres cleanly and reliably)*

1. **Baseline verification:** Start test Postgres (`docker-compose.test.yml`), `/ml`, and `/backend`; run `uv run pytest` in both `backend` and `ml` and smoke-test `scripts/attach_audio_to_meeting.py` on a short bilingual clip to verify the existing `meeting_audio` -> Groq Whisper -> `transcript_segments` path works locally.
2. **Reconcile schema/docs contract:** Update `docs/DATA_MODEL.md` (align the 1800 s vs 7200 s note on `meeting_audio.duration_sec`, and document where aligned track FLAC keys live — e.g. `aligned_audio_key` on `recording_tracks` or `meetings`) before adding any fields (`CLAUDE.md` rule 6).
3. **Allow transcript display independent of summary:** Update `mobile/src/app/(app)/meetings/[id]/index.tsx` to show the `Transcript` tab whenever `meeting.transcript.length > 0` (even if `status === "failed"` at `summary` or before summary finishes), and optionally allow a transcript-only flag/step if needed for milestone testing.
4. **Consolidate `/ml` audio decoding for meeting processing:** Add a single `/ml` endpoint (or pass R2 object key / decoded cache) so `/duration`, `/segments`, and `/transcribe` do not transfer and decode 2-hour audio three separate times over HTTP, and tune timeouts/memory for 2-hour recordings.
5. **Build multi-track alignment in `/ml` + backend:** Implement chunk download & ADTS-to-FLAC concatenation, matched-filter cross-correlation against `mobile/assets/audio/sync-chirp.wav` (start/end/manual beacons), drift estimation (`clock_drift_ppm`, `global_offset_ms`), and `is_reference` selection, writing `aligned/{user_id}.flac` to R2 and transitioning `ready_for_alignment` -> `processing`.
6. **Wire aligned tracks into `meeting_processing_service._transcript_step`:** Update `_transcript_step` to source audio from the aligned reference track (or multi-track channel selection when available) while keeping `meeting_audio` working as a fallback for `attach_audio_to_meeting.py`.
7. **Handle Devanagari & speaker-matching robustness:** Refine `transcribe_auto` so a Devanagari retry only re-runs affected split chunks (not the entire 2-hour file) and re-evaluate `SpeakerIdSettings` thresholds on phone-recorded bilingual data.
8. **End-to-end tests & evaluation:** Add backend + ML tests for `ready_for_alignment` -> `transcript_segments` (single-track, multi-track with skipped participant, retry after failure) and run `scripts/transcription_eval.py` on bilingual recordings.

---

## 9. Questions to Answer Before Coding

1. **Which audio source is the priority right now?** Since single-file `meeting_audio` -> Groq Whisper -> `transcript_segments` is already built, are we now:
   - (a) wiring the mobile multi-track chunked flow (`ready_for_alignment`) into transcription,
   - (b) adding a pre-recorded file upload button in mobile for `meeting_audio`, or
   - (c) adding/swapping a **local/Colab/HF Whisper** engine behind `Transcriber` instead of Groq `whisper-large-v3`?
2. **Should transcription run independently of summarization?** Today `confirm_audio_uploaded` runs both steps sequentially (`transcript` -> `summary`) and mobile hides the transcript unless `summary` exists. Should we decouple them or add a transcript-only mode for testing?
3. **What is the authoritative meeting length cap?** Should `docs/DATA_MODEL.md` (1800 s / 30 min) be updated to match `CLAUDE.md` and `config.py` (7200 s / 2 h), or vice versa?
4. **How should `/ml` handle 2-hour audio bytes?** Can `/ml` be given read access to R2 (or a shared endpoint like `POST /process-meeting-audio` that decodes once for duration + segments + transcription) to avoid 3x HTTP uploads and 3x decodes?
5. **Multi-track vs reference-track transcription first?** When `ready_for_alignment` connects to transcription, should the first pass transcribe only the single `is_reference` aligned track (simpler, matches current `transcribe_audio` signature), or already do per-turn multi-mic channel selection?
