"""Finds the host's sync chirp in a recording, and measures how loud the speech in it is.

The chirp must stay in step with scripts/generate_sync_chirp.py, which makes the file the host's phone plays.
See docs/adr/0038-alignment-and-best-track.md.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
SECONDS = 3.0
START_HZ = 1000
END_HZ = 5000
FADE_SECONDS = 0.05

# 0.12 sits between what the "Test" meeting measured: speech and room noise never scored above 0.06, while the
# chirp scored 0.44-0.50 on the phone next to the speaker and 0.18-0.19 on the phone across the table. The old
# 0.25 missed the far phone completely. Retune once there is more recorded data (see docs/adr/0038 and 0040).
MIN_STRENGTH = 0.12
BLOCK_SAMPLES = 1 << 20
MAX_PER_BLOCK = 20


@dataclass(frozen=True)
class Chirp:
    time_sec: float
    strength: float


def template() -> np.ndarray:
    times = np.arange(int(SAMPLE_RATE * SECONDS)) / SAMPLE_RATE
    sweep_rate = (END_HZ - START_HZ) / SECONDS
    samples = np.sin(2 * np.pi * (START_HZ * times + 0.5 * sweep_rate * times**2))
    fade_length = int(SAMPLE_RATE * FADE_SECONDS)
    fade = np.linspace(0, 1, fade_length)
    samples[:fade_length] *= fade
    samples[-fade_length:] *= fade[::-1]

    return samples


def find_chirps(samples: np.ndarray, min_strength: float = MIN_STRENGTH) -> list[Chirp]:
    """Slides the chirp along the recording and returns where it was heard, earliest first.

    Done in blocks so a two hour recording never needs one giant transform. The score is the correlation divided
    by the loudness of the stretch it was measured against, so a loud voice does not look like a chirp."""
    chirp = template()
    length = len(chirp)
    chirp_norm = float(np.sqrt(np.sum(chirp**2)))
    chirp_spectrum = np.conj(np.fft.rfft(chirp, BLOCK_SAMPLES))
    step = BLOCK_SAMPLES - length + 1
    found: list[Chirp] = []

    for start in range(0, max(len(samples) - length + 1, 0), step):
        block = samples[start : start + BLOCK_SAMPLES].astype(np.float64)

        if len(block) < length:
            break

        correlation = np.fft.irfft(np.fft.rfft(block, BLOCK_SAMPLES) * chirp_spectrum, BLOCK_SAMPLES)[: len(block) - length + 1]
        running = np.concatenate(([0.0], np.cumsum(block**2)))
        window_energy = running[length:] - running[:-length]
        scores = correlation / (chirp_norm * np.sqrt(np.maximum(window_energy, 1e-8 * length)))

        for _ in range(MAX_PER_BLOCK):
            best = int(np.argmax(scores))

            if scores[best] < min_strength:
                break

            found.append(Chirp(time_sec=(start + best) / SAMPLE_RATE, strength=float(scores[best])))
            scores[max(best - length, 0) : best + length] = 0

    return _keep_strongest_of_neighbours(found, length / SAMPLE_RATE)


def _keep_strongest_of_neighbours(found: list[Chirp], window_sec: float) -> list[Chirp]:
    kept: list[Chirp] = []

    for chirp in sorted(found, key=lambda item: item.time_sec):
        if kept and chirp.time_sec - kept[-1].time_sec < window_sec:
            if chirp.strength > kept[-1].strength:
                kept[-1] = chirp

            continue

        kept.append(chirp)

    return kept


def without_chirps(samples: np.ndarray, chirps: list[Chirp]) -> np.ndarray:
    """The chirp is loud and would count as speech energy, so it is cut out before measuring."""
    keep = np.ones(len(samples), dtype=bool)

    for chirp in chirps:
        keep[int(chirp.time_sec * SAMPLE_RATE) : int((chirp.time_sec + SECONDS) * SAMPLE_RATE)] = False

    return samples[keep]


def silence_chirps(samples: np.ndarray, chirps: list[Chirp]) -> np.ndarray:
    """Like without_chirps, but keeps the length, so word times from a transcription still line up with the meeting clock."""
    quiet = samples.copy()

    for chirp in chirps:
        quiet[int(chirp.time_sec * SAMPLE_RATE) : int((chirp.time_sec + SECONDS) * SAMPLE_RATE)] = 0

    return quiet
