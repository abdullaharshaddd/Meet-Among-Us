# 0040 — Missed chirps fall back to sound; the reference is the phone that heard everybody

## Context
On the "Test" meeting the phone across the table heard all three chirps at 0.18–0.19, under the 0.25 cut-off, so it got no
offset. Speech and room noise never scored above 0.06. Separately, the "loudest speech" reference rule picked the phone
that heard one speaker well and the other at about −25 dB; the other phone transcribed better (12.7% against 18.4% WER).

## Options considered
- Only lower the threshold: does not help a phone that truly missed the chirp.
- Highest minimum per-speaker level: needs speaker identity, which the align step does not have yet.
- Smallest average shortfall (below).

## Decision
- `MIN_STRENGTH` 0.25 → 0.12 (placeholder, retune with more data).
- When either track has no chirp, the ML service lines the two recordings up by PHAT cross-correlation over the first 3 minutes, within ±30 s. It answers only if the peak is 20 times the typical level. The result goes in `global_offset_ms` only; `chirp_start_offset_ms` stays chirp-only.
- **Reference rule:** over every half second where anyone spoke, take each phone's level minus the loudest phone's level. The phone with the smallest average gap wins, so a phone deaf to one speaker loses. With no comparable levels, it falls back to the loudest speech. Offsets are measured against a starting track first, then re-based onto the winner.
- The API reports `global_offset_ms`.

## Consequences
- ML API version 4. On the Test meeting the rule picks Manahil's phone (6.6 dB against 10.8 dB); the sound fallback finds 3.3998 s against the chirp's 3.4 s.
- A sentence-level "louder phone per sentence" merge scored 15.4% against 14.6% for the best whole track. Per-segment channel selection is not built.
- Supersedes the reference rule in ADR-0038.
