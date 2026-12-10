# 0041 — Roman Urdu by transliteration after transcription

## Context
Meetings are Urdu and English mixed, and people read and write Roman Urdu. Neither engine will write it on request:
Whisper kept Urdu script even with a Roman prompt, and Scribe writes Urdu script with English words in Latin letters.

## Options considered
- Prompt the engine in Roman Urdu. Did not change the script.
- Transcribe in Urdu script, then convert with a language model (transliteration only, temperature 0).

## Decision
- The ML service has `POST /romanise`: Groq `gpt-oss-120b` at temperature 0, told to transliterate and never correct. Text with no Urdu script is returned as it is.
- Groq's token limit answers 429 often, so the call waits 5, 10, 20, 30, 30 s (or what Groq asks for).
- If the reply is 25% shorter or longer than the input, it is retried and then fails loudly. One bad reply scored 59.6% WER before this check existed.
- `scripts/transcription_eval.py --roman` scores Roman output the same way the product produces it.

## Proposed, not built: storing it
`DATA_MODEL.md` has no place for it. Proposal: add `transcript_segments.text_roman` (text, nullable). `text` stays the engine's raw Urdu script; the app shows `text_roman` when set. Summaries keep reading `text`, which is more accurate for a model, unless the team prefers otherwise. Waiting for approval before any migration.

## Consequences
- One extra Groq call per meeting. Roman spelling varies ("mein/main"), which puts a floor of a few WER points under any Roman score.
