# 0032 — Upload chunks after the meeting, not during it

## Context

`CLAUDE.md` and the project brief said chunks upload during the meeting, so a dropped
connection could not lose the whole recording. In a room of five phones on Pakistani mobile
data, uploading while recording also competes with the recorder for CPU and battery, and a
phone that is busy retrying uploads is a phone that may stall the recorder.

## Options considered

- Upload each chunk as soon as it is cut — less waiting at the end, but upload work and
  retries run during the meeting.
- Record everything, upload after the host ends the meeting — recording stays the only job
  during the meeting.
- One file at the end — a single failure loses everything.

## Decision

Each phone saves 30-second chunk files locally. When the host ends the meeting, every phone
uploads its chunks through a persistent queue that retries and survives an app restart. A
chunk is only deleted from the phone after the server confirms it. The phone then tells the
server how many chunks it has (`total_chunks`) so the server can check none are missing.

## Consequences

- Recording is simple and the meeting is not slowed by the network.
- Chunking still means a crash or dead battery loses at most the part after the last chunk
  that was cut, and a failed upload resumes at the chunk it stopped on.
- Everyone waits for uploads after the meeting. A phone that dies before uploading blocks the
  meeting, so the host can skip that participant.
- The phone must keep every chunk until it is confirmed, so storage use is the full recording
  until upload finishes (about 29 MB per hour at 64 kbps).
