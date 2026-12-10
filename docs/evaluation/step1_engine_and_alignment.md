# Step 1: engine, alignment and the channel-selection experiment

Meeting: "Test", two phones, Roman Urdu reference `test_meeting_reference.txt` (245 words, scripted, so real speech
deviates a little). Every row is scored after Roman-Urdu transliteration (ADR-0041) with `transcription_eval.py --roman`.
Roman spellings vary ("mein/main", "kar doon gi/kar dungi"), so differences under about 3 points are noise.

## WER at each step (language `ur`)

| Step | Groq ref track | Groq Manahil | Scribe ref track | Scribe Manahil |
|---|---|---|---|---|
| Before (old prompt, no temperature, chirp left in) | 56.3% | 60.0%\* | 15.5% | 15.5% |
| After Groq fixes + chirp silenced (3 runs) | 68.6%, 45.3%, 42.9% | 42.0% ×3 | 17.1% | 14.7% |

\* A harness run once scored 87.3% / 59.6% because a Roman conversion came back cut short; the length check in ADR-0041 now catches that.
Groq stays a weak fallback (42–45%, one unexplained 68.6%). Scribe is 13–17% on either phone.

## Alignment (real audio, nothing written to the database)

- Chirp threshold 0.12: Manahil's phone now hears all three chirps (3.44, 100.46, 107.38 s). Offset 3400 ms, end offset 3388 ms, drift −112 ppm.
- Sound fallback alone (her chirps removed): 3.3998 s.
- Reference rule: Manahil's phone 6.6 dB, Abdullah's 10.8 dB average shortfall, so Manahil's is the reference.

## Channel selection: best whole track vs sentence-level merge (Scribe, 3 runs)

| Input | Mean WER | Mean CER |
|---|---|---|
| Manahil's whole track (chosen reference) | 14.6% | 4.6% |
| Abdullah's whole track | 16.9% | 7.8% |
| Sentence-level merge (22 sentences, louder phone per sentence) | 15.4% | 6.9% |

The merge does not beat the best single track, so per-segment channel selection is not built.
A first attempt cut windows at silences and got only 3 windows (speakers talk back to back); it was discarded.

## As seen in the app (after reprocessing the Test meeting)
Scribe, Manahil's phone as reference, Roman Urdu stored in `text_roman`. Scored on what the app shows (`text_roman`, else `text`): **13.1% WER, 4.9% CER**, 8 of 9 segments romanised. This is inside the noise of the earlier whole-track runs (14.6-17.1%).
