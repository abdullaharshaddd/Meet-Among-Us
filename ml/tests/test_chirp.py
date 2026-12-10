import numpy as np

from ml import chirp


def _recording(seconds: float, chirp_times: list[float], noise: float = 0.02) -> np.ndarray:
    generator = np.random.default_rng(1)
    samples = generator.normal(0, noise, int(seconds * chirp.SAMPLE_RATE)).astype(np.float32)

    for time in chirp_times:
        start = int(time * chirp.SAMPLE_RATE)
        samples[start : start + len(chirp.template())] += 0.5 * chirp.template()

    return samples


def test_finds_each_chirp_to_within_a_millisecond_and_in_order():
    found = chirp.find_chirps(_recording(90, [2.5, 70.0]))

    assert [round(item.time_sec, 3) for item in found] == [2.5, 70.0]
    assert all(item.strength > 0.5 for item in found)


def test_finds_a_chirp_that_sits_across_a_block_boundary():
    boundary = chirp.BLOCK_SAMPLES / chirp.SAMPLE_RATE
    found = chirp.find_chirps(_recording(100, [boundary - 1.0]))

    assert len(found) == 1
    assert abs(found[0].time_sec - (boundary - 1.0)) < 0.001


def test_noise_and_a_loud_tone_are_not_chirps():
    tone = 0.9 * np.sin(2 * np.pi * 440 * np.arange(20 * chirp.SAMPLE_RATE) / chirp.SAMPLE_RATE).astype(np.float32)

    assert chirp.find_chirps(_recording(20, [])) == []
    assert chirp.find_chirps(tone) == []


def test_a_recording_shorter_than_the_chirp_has_none():
    assert chirp.find_chirps(np.zeros(1000, dtype=np.float32)) == []
