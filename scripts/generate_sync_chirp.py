"""Makes the sync beacon: a 3 second linear chirp from 1 kHz to 5 kHz.

The same file is played by the host's phone and used as the template the server slides along each
recording. Run it again only if the settings change, and then every phone needs the new app build.

    python scripts/generate_sync_chirp.py
"""

import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
SECONDS = 3.0
START_HZ = 1000
END_HZ = 5000
FADE_SECONDS = 0.05
LOUDNESS = 0.9

output_path = Path(__file__).resolve().parent.parent / "mobile" / "assets" / "audio" / "sync-chirp.wav"

times = np.arange(int(SAMPLE_RATE * SECONDS)) / SAMPLE_RATE
sweep_rate = (END_HZ - START_HZ) / SECONDS
phase = 2 * np.pi * (START_HZ * times + 0.5 * sweep_rate * times**2)
samples = np.sin(phase)

# The short fade stops the speaker from clicking, and a click would look like a second sound to the matched filter.
fade_length = int(SAMPLE_RATE * FADE_SECONDS)
fade = np.linspace(0, 1, fade_length)
samples[:fade_length] *= fade
samples[-fade_length:] *= fade[::-1]

pcm = (samples * LOUDNESS * 32767).astype(np.int16)

output_path.parent.mkdir(parents=True, exist_ok=True)

with wave.open(str(output_path), "wb") as wav_file:
    wav_file.setnchannels(1)
    wav_file.setsampwidth(2)
    wav_file.setframerate(SAMPLE_RATE)
    wav_file.writeframes(pcm.tobytes())

print(f"Wrote {output_path} ({len(pcm) / SAMPLE_RATE:.1f} s, {START_HZ}-{END_HZ} Hz, {SAMPLE_RATE} Hz sampling)")
