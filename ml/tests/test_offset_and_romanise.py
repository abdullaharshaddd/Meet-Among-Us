import numpy as np
import pytest

from ml import chirp, offset, romanise
from ml.config import SummaryConfig
from ml.transcription import base

RATE = 16000


def noise(seconds: float, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(int(seconds * RATE)).astype(np.float32)


def test_offset_has_the_sign_the_chirp_offsets_use() -> None:
    reference = noise(60, seed=1)
    # The other phone started 3.4 s later, so at its time t it hears what the reference heard at t + 3.4.
    other = reference[int(3.4 * RATE) :]

    found = offset.find_offset(reference, other, RATE)

    assert found is not None
    assert found.offset_sec == pytest.approx(-3.4, abs=0.001)


def test_unrelated_recordings_give_no_offset() -> None:
    assert offset.find_offset(noise(60, seed=1), noise(60, seed=2), RATE) is None


def test_a_very_short_recording_gives_no_offset() -> None:
    assert offset.find_offset(noise(5, seed=1), noise(5, seed=1), RATE) is None


def test_silencing_a_chirp_keeps_the_length() -> None:
    samples = np.ones(RATE * 10, dtype=np.float32)
    quiet = chirp.silence_chirps(samples, [chirp.Chirp(time_sec=2.0, strength=0.5)])

    assert len(quiet) == len(samples)
    assert quiet[int(2.5 * RATE)] == 0 and quiet[0] == 1 and quiet[-1] == 1


def make_config() -> SummaryConfig:
    return SummaryConfig(
        default_engine="groq", groq_api_key="secret-key", groq_chat_url="https://groq.example/chat", groq_model="m",
        groq_romanise_model="romanise-model", gemini_api_key=None, gemini_chat_url="https://g.example", gemini_model="g",
    )


class FakeReply:
    def __init__(self, content: str) -> None:
        self.status_code = 200
        self.ok = True
        self.headers: dict = {}
        self.text = content
        self._content = content

    def json(self) -> dict:
        return {"choices": [{"message": {"content": self._content}}]}


def replies(monkeypatch: pytest.MonkeyPatch, *contents: str) -> list[dict]:
    calls: list[dict] = []
    queue = list(contents)

    def fake_post(url, headers, json, timeout):
        calls.append(json)

        return FakeReply(queue.pop(0))

    monkeypatch.setattr(romanise.requests, "post", fake_post)

    return calls


def test_romanise_sends_urdu_text_only_and_keeps_english_as_is(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = replies(monkeypatch, "1: yaar deadline qareeb hai\n2: aur testing")

    result = romanise.romanise_texts(["یار deadline قریب ہے", "Okay fine", "اور testing"], make_config())

    assert result == ["yaar deadline qareeb hai", "Okay fine", "aur testing"]
    assert len(calls) == 1 and calls[0]["temperature"] == 0 and calls[0]["model"] == "romanise-model"
    assert "Okay fine" not in calls[0]["messages"][1]["content"]


def test_a_cut_short_reply_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    long_text = "یہ " * 20
    calls = replies(monkeypatch, "1: yeh yeh", "1: " + "yeh " * 20)

    result = romanise.romanise_texts([long_text], make_config())

    assert result == [("yeh " * 20).strip()]
    assert len(calls) == 2


def test_a_reply_that_stays_wrong_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    replies(monkeypatch, "1: yeh", "1: yeh")

    with pytest.raises(base.ProviderError):
        romanise.romanise_texts(["یہ " * 20], make_config())


def test_romanise_without_a_key_names_the_variable() -> None:
    config = make_config()
    config = SummaryConfig(**{**config.__dict__, "groq_api_key": None})

    with pytest.raises(base.MissingApiKeyError) as error:
        romanise.romanise_texts(["یار"], config)

    assert "GROQ_API_KEY" in str(error.value)
