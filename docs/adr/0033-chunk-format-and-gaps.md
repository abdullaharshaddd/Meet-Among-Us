# 0033 — Record AAC (ADTS) continuously, cut into chunks afterwards

## Context

Android's `MediaRecorder`, which `expo-audio` uses, cannot write WAV or FLAC. It can write
AAC. Stopping and restarting the recorder every 30 seconds builds a new recorder each time,
which probably loses a fraction of a second per restart (not measured yet). Over two hours
that is a lot of missing audio, and alignment later needs an unbroken timeline. An m4a file
also keeps its index at the end, so a crash leaves it unplayable.

## Options considered

- Stop and restart every 30 s — simple, but gaps.
- One continuous recording in `aac_adts`, cut into chunks by frame boundaries — no gaps; ADTS
  frames are self-contained, so a crash leaves a readable file.
- A native `AudioRecord` module writing 30 s chunks — no gaps, but more native code.

## Decision

Record one continuous 16 kHz mono 64 kbps AAC file in ADTS format. While recording, the app
cuts finished 30-second pieces out of that file at frame boundaries (about 64 ms each) and
saves them as chunk files. No re-encoding. The server converts to FLAC after upload.

This is unverified until a real-phone spike confirms the growing file can be read while
recording and the chirp survives AAC. If it fails, fall back to the native `AudioRecord`
module.

## Consequences

- Zero recorder gaps and crash-tolerant files, with no native code if the spike passes.
- Each chunk's exact length comes from counting frames, not from a clock.
- The app needs `expo-file-system` and the background-recording option of `expo-audio`.
- AAC is lossy, so the chirp is kept within 1–5 kHz where 64 kbps AAC is safe.
