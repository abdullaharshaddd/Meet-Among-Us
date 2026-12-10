# 0039 — Scribe is the default engine; Groq is the fallback

## Context
On the two-phone "Test" meeting (Roman Urdu reference, scored after transliteration, ADR-0041) the same audio gave
57.6% WER on Groq Whisper and 18.4% on ElevenLabs Scribe. Groq also repeated our own `URDU_PROMPT` back inside the
transcript, looped ("اہمیت کی اہمیت کی…"), and wrote "موسیقی" ("music") over the sync chirp.

## Options considered
- Keep Groq, tune it. Tuning got it to about 42–45%, still unusable as a first choice.
- Scribe only. A key problem or outage would stop every meeting.
- Scribe first, Groq when Scribe fails.

## Decision
- `TRANSCRIBER` defaults to `elevenlabs`. When the request names no engine and the default fails, `/transcribe` retries with Groq once. A request that names an engine uses only that engine.
- Groq now sends `temperature=0` and no prompt. Groq's API has no `condition_on_previous_text` (it answers `unknown_param`), so that switch cannot be set. Prompt variants (word list, Roman Urdu) were no better or unstable.
- Chirps are silenced in the audio before any engine hears it. The length is unchanged, so word times still match the clock.

## Consequences
- Groq as a fallback is outage cover, not quality: repeated runs gave 42–45%, with one 68.6% outlier unexplained.
- The Scribe key needs the `speech_to_text` permission.
- Supersedes the prompt part of ADR-0027. Its Devanagari retry stays.
