"""Finds how far one phone's recording is shifted from another's by lining the sounds up directly.

This is the backup for when the sync chirp was not heard on a phone. See docs/adr/0040-alignment-fallback-and-reference-choice.md.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Only the start of each recording is compared. Phones start recording within seconds of each other, and
# three minutes is enough speech to line up on, without a two hour recording needing a giant transform.
WINDOW_SEC = 180
MAX_SHIFT_SEC = 30
# 20 is a placeholder: the "Test" meeting's real shift stood 150 times above the noise, and unrelated audio stays
# near 5. Retune once there are more recordings (see docs/adr/0040).
MIN_PEAK_RATIO = 20.0
MIN_SEC = 10


@dataclass(frozen=True)
class Offset:
    offset_sec: float  # the other recording's clock minus the reference's, the same sign the chirp offsets use
    confidence: float  # how many times taller the best match is than the typical one


def find_offset(reference: np.ndarray, other: np.ndarray, sample_rate: int) -> Offset | None:
    """None when the two recordings do not clearly share sound, so a guess is never stored as a measurement."""
    window = WINDOW_SEC * sample_rate
    reference, other = reference[:window], other[:window]

    if min(len(reference), len(other)) < MIN_SEC * sample_rate:
        return None

    size = 1 << int(np.ceil(np.log2(len(reference) + len(other))))
    cross = np.fft.rfft(reference, size) * np.conj(np.fft.rfft(other, size))
    # Dividing by the size of each frequency keeps only the timing, so a loud voice cannot outvote a quiet one.
    correlation = np.fft.irfft(cross / (np.abs(cross) + 1e-9), size)
    reach = MAX_SHIFT_SEC * sample_rate
    nearby = np.concatenate([correlation[-reach:], correlation[: reach + 1]])
    best = int(np.argmax(nearby))
    typical = float(np.median(np.abs(nearby)))
    confidence = float(nearby[best] / typical) if typical > 0 else 0.0

    if confidence < MIN_PEAK_RATIO:
        return None

    # A peak at +k means the reference hears at time t+k what the other heard at t, so the other's clock is k behind.
    return Offset(offset_sec=-(best - reach) / sample_rate, confidence=confidence)
