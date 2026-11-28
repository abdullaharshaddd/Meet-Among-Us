"""Checks the recording spike's chunks: are they gapless, and did the chirp survive AAC?

    python scripts/spike_analyze.py [folder]

Needs ffmpeg on the PATH. Reads scripts/spike_out/ (or the folder given) and the chirp in mobile/assets/audio/.
"""

import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from scipy.signal import correlate

folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "spike_out"
chirp_path = Path(__file__).resolve().parent.parent / "mobile" / "assets" / "audio" / "sync-chirp.wav"


def decode(aac_path: Path) -> tuple[np.ndarray, int]:
    wav_path = aac_path.with_suffix(".wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(aac_path), str(wav_path)], check=True)

    with wave.open(str(wav_path)) as wav_file:
        rate = wav_file.getframerate()
        samples = np.frombuffer(wav_file.readframes(wav_file.getnframes()), dtype=np.int16)

    return samples.astype(np.float64) / 32768, rate


notes = json.loads((folder / "notes.json").read_text())
chunk_paths = sorted(folder.glob("chunk_*.aac"), key=lambda path: int(path.stem.split("_")[1]))

print("--- chunks ---")
pieces = []
for path, frame_count in zip(chunk_paths, notes["chunk_frame_counts"]):
    samples, rate = decode(path)
    counted_seconds = frame_count * 1024 / notes["sample_rate"]
    print(f"{path.name}: decoded {len(samples) / rate:.3f} s, counted from frames {counted_seconds:.3f} s")
    pieces.append(samples)

recording = np.concatenate(pieces)
print(f"joined recording: {len(recording) / rate:.2f} s")

chirp_file = wave.open(str(chirp_path))
chirp = np.frombuffer(chirp_file.readframes(chirp_file.getnframes()), dtype=np.int16).astype(np.float64) / 32768

print("--- chirp ---")
# The matched filter: slide the known chirp along the recording and look for the strongest match.
match = np.abs(correlate(recording, chirp, mode="valid", method="fft"))
match /= np.linalg.norm(chirp)
noise_level = np.median(match)

for number, expected in enumerate(notes["chirp_plays_seconds_after_start"], start=1):
    window = int(rate * 4)
    centre = int(expected * rate)
    start = max(0, centre - window)
    end = min(len(match), centre + window)
    peak_position = start + int(np.argmax(match[start:end]))
    peak_height = match[peak_position]
    # Peak far above the median means a clear, sharp hit, which is what alignment needs.
    print(
        f"chirp {number}: pressed at about {expected:.1f} s, found at {peak_position / rate:.3f} s, "
        f"peak is {peak_height / noise_level:.0f}x the typical noise level"
    )
