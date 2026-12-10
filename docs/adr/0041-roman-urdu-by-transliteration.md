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

## Storing it
`transcript_segments.text_roman` (text, nullable, approved). The transcript step romanises the Urdu and mixed lines in one call after transcription and saves the result. `text` stays the engine's raw Urdu script and is what summaries read. The meeting detail returns both, and the app shows `text_roman` when set. If the call fails the transcript is kept with `text_roman` empty and the app shows the Urdu script, because a display aid should not throw away a paid transcription.

## Consequences
- One extra Groq call per meeting. Roman spelling varies ("mein/main"), which puts a floor of a few WER points under any Roman score.
