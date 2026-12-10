# 0038 — Align on the earliest chirp; transcribe the single best track

## Context

Each phone records the room and hears the host's chirps at slightly different times. Phones also start recording
at different moments, and their clocks run at slightly different speeds. A meeting may have a chirp at the start,
at the end, and manual replays; a phone may miss some.

## Options considered

- Mix every track into one. Needs sample-accurate alignment and drift correction first, and mixing can make speech worse.
- Pick the best mic for each speech segment. The real multi-mic step, but it needs the offsets to be trusted first.
- Transcribe one track: the one with the most speech energy.

## Decision

- The ML service finds chirps by sliding the known chirp along a recording (matched filter) and reports where each
  was heard, plus how much speech energy the track has.
- The reference track is the one with the most speech energy. Offsets are the earliest chirp heard in each track
  compared with the reference's earliest. Drift is computed only when a track and the reference each heard a later
  chirp at least 30 s after the first, otherwise it stays null ("not enough signal").
- A missing chirp never fails a meeting. A one-track meeting skips matching entirely.
- Only the reference track is transcribed. Every track's offset and drift are still saved.

## Consequences

- Choosing the best mic per speech segment is the later upgrade. It needs these saved offsets, which is why they
  are kept even though only one track is used now.
- Matching the "earliest chirp" assumes both phones heard the first chirp. A phone that missed it but heard a
  later one gets a wrong offset. Matching by timing is the fix if that shows up.
- Audio is not converted to FLAC on the server yet. The ML service reads the joined chunks directly.

Update: the reference rule (most speech energy) and the missed-chirp case are superseded by ADR-0040.
