# 0034 — Lobby, then the host presses Begin

## Context

The first chirp must play after every phone is already recording, or that phone never hears
the shared anchor. Phones cannot be told to start at the same instant, and push or websockets
would add moving parts.

## Options considered

- Everyone records the moment they join — late joiners miss the chirp.
- A lobby where people join, then the host presses Begin — the host knows who is in.
- Fixed countdown after joining — phones with a slow start still miss the chirp.

## Decision

Statuses: `waiting_for_audio` → `lobby` → `recording` → `uploading` → `ready_for_alignment`.

1. The host starts the meeting. It opens the lobby. The host must be enrolled and every
   attendee must have consented.
2. Attendees join. Joining needs a completed enrollment and the attendee's own consent.
3. The host presses Begin. Joining closes (late joiners are blocked in this version).
4. Phones poll the status every few seconds, see `recording` and start recording, then report
   `recording` to the server.
5. When joined phones report recording, the host's phone plays the start chirp.
6. The host can replay the chirp at any time with the manual beacon. The caller must be the
   meeting's host (`meetings.host_user_id`), not just a flagged device.
7. The host ends the meeting: the end chirp plays, recording runs a moment longer, then stops.

A joined participant who never uploads can be skipped by the host, so one dead phone does not
block the meeting.

## Consequences

- Recording is already running when the first chirp plays.
- Polling means a few seconds of delay, and no new infrastructure.
- A late joiner cannot join. Handling that with a fresh chirp is future work.
- The manual beacon gives the host a way to add anchors if a chirp was not heard.

## Endpoints

`start`, `join`, `begin-recording`, `recording-started`, `beacon`, `end`, `tracks` (the one poll the screens
use), `attendees/{id}/skip-recording`, `chunks/upload-url`, `chunks/{n}/confirm` and `chunks/finish`.

- `confirm` exists so the server knows a chunk is really in storage and the host can see upload progress.
- Skip works on a member, not a track: in the lobby it means "I am not waiting for this person" (they then
  cannot join), after the meeting it means "stop waiting for this phone".
- A joined phone that never reported recording is skipped automatically when the meeting ends.
