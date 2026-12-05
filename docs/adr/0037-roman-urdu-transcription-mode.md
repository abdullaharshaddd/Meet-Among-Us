# 0037 - Roman Urdu transcription mode

## Context

The product wants Urdu speech written in Roman Urdu (Latin letters) mixed with English. ADR-0027 sends an Urdu-script prompt and auto-detects the language. On our Urdu-heavy test clips that gave Devanagari or Urdu script, and the Devanagari retry then forces `language=ur`, which also gives Urdu script. A direct Groq test showed that `language=en` with a Latin-script prompt keeps Urdu words in Roman letters, while `auto` with the same prompt does not.

## Options considered

- **Keep ADR-0027.** The output script depends on Whisper's language guess.
- **Auto-detect with a Roman prompt.** Still returned Devanagari or Urdu script on Urdu-heavy clips.
- **Force `language=en` with a Roman Urdu prompt.** Roman output on all six test clips.
- **Transliterate Urdu script afterwards.** An extra component and a new source of errors.

## Decision

- New setting `TRANSCRIPTION_SCRIPT_MODE`: `roman` (default) or `auto`.
- In `roman` mode, a `language=auto` request makes one Groq call with `language=en` and `ROMAN_URDU_PROMPT`. No auto pass, no `ur` retry.
- If any Urdu-script or Devanagari word comes back, `script_warning` reports it. We do not retry.
- `auto` mode keeps ADR-0027 behaviour. Explicit `ur` and `en` requests are unchanged.

## Consequences

- Six clips, hand-written references: WER 51.9% to 27.1%, CER 39.9% to 9.6%. Spelling variants still count as errors.
- The backend tags Roman Urdu segments `en` (ADR-0023). No backend or mobile change.
- ElevenLabs ignores the prompt, so its comparisons are not like-for-like.
- Whisper may translate Urdu into English under `language=en`. Not seen on six clips; keep watching.
- CLAUDE.md and PRODUCT.md describe Urdu script and Nastaliq. The team must confirm this decision.