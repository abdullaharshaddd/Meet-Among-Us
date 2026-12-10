"""Writes Urdu-script text in Latin letters ("Roman Urdu"), the way people text it. See docs/adr/0041-roman-urdu-by-transliteration.md.

A language model does it because Whisper and Scribe cannot be told to write Roman Urdu themselves. The prompt allows
transliteration only, so a wrong word stays wrong instead of being "fixed" into something that sounds right.
"""

from __future__ import annotations

import re

import requests

from ml.config import SummaryConfig
from ml.transcription.base import MissingApiKeyError, ProviderError, post_with_retry

# Groq's free tier allows few tokens per minute, so a 429 here is normal and worth waiting out.
BACKOFF_SEC = (5.0, 10.0, 20.0, 30.0, 30.0)
TIMEOUT_SEC = 120
BATCH_TEXTS = 25
BATCH_CHARS = 6000
ATTEMPTS = 2
# Words are rarely merged or split when transliterating, so 25 % either way already means something went wrong.
MIN_WORD_RATIO = 0.75
MAX_WORD_RATIO = 1.25

ARABIC_SCRIPT = re.compile("[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
NUMBERED_LINE = re.compile(r"^\s*(\d+)\s*[:.)]\s?(.*)$")

RULES = (
    "You transliterate Urdu into Roman Urdu: Urdu written in Latin letters, the way people text it. "
    "Every input line starts with a number and a colon. Reply with the same number of lines, each starting with the same number and a colon. "
    "Transliteration only: do not translate, correct, summarise, add or remove any word. "
    "Words already written in English letters stay exactly as they are. Keep the punctuation. "
    "Reply with the numbered lines and nothing else."
)


def needs_romanising(text: str) -> bool:
    return ARABIC_SCRIPT.search(text) is not None


def romanise_texts(texts: list[str], config: SummaryConfig) -> list[str]:
    """One output per input, in the same order. Text with no Urdu script is returned as it is."""
    if not config.groq_api_key:
        raise MissingApiKeyError("GROQ_API_KEY")

    results = list(texts)
    pending = [index for index, text in enumerate(texts) if needs_romanising(text)]

    for batch in _batches(pending, texts):
        for index, converted in zip(batch, _romanise_batch([texts[i] for i in batch], config)):
            results[index] = converted

    return results


def _batches(indexes: list[int], texts: list[str]) -> list[list[int]]:
    batches: list[list[int]] = []
    current: list[int] = []
    size = 0

    for index in indexes:
        if current and (len(current) >= BATCH_TEXTS or size + len(texts[index]) > BATCH_CHARS):
            batches.append(current)
            current, size = [], 0

        current.append(index)
        size += len(texts[index])

    if current:
        batches.append(current)

    return batches


def _romanise_batch(texts: list[str], config: SummaryConfig) -> list[str]:
    prompt = "\n".join(f"{number}: {' '.join(text.split())}" for number, text in enumerate(texts, start=1))

    for _ in range(ATTEMPTS):
        lines = _parse_numbered(_ask(config, prompt))

        if set(lines) == set(range(1, len(texts) + 1)):
            converted = [lines[number] for number in range(1, len(texts) + 1)]

            if _kept_every_word(texts, converted):
                return converted

    # The model dropped, merged or cut a line, so which output belongs to which input is unknown. One at a time is slower but safe.
    if len(texts) == 1:
        raise ProviderError("The transliteration reply was cut short or could not be matched to the text it was given.")

    return [_romanise_batch([text], config)[0] for text in texts]


def _parse_numbered(reply: str) -> dict[int, str]:
    return {int(match.group(1)): match.group(2).strip() for line in reply.splitlines() if (match := NUMBERED_LINE.match(line))}


def _kept_every_word(texts: list[str], converted: list[str]) -> bool:
    """Transliteration keeps the word count nearly the same, so a big change means text was lost or invented."""
    before = sum(len(text.split()) for text in texts)
    after = sum(len(text.split()) for text in converted)

    return before == 0 or MIN_WORD_RATIO <= after / before <= MAX_WORD_RATIO


def _ask(config: SummaryConfig, text: str) -> str:
    response = post_with_retry(
        lambda: requests.post(
            config.groq_chat_url,
            headers={"Authorization": f"Bearer {config.groq_api_key}"},
            json={
                "model": config.groq_romanise_model,
                "temperature": 0,
                "messages": [{"role": "system", "content": RULES}, {"role": "user", "content": text}],
            },
            timeout=TIMEOUT_SEC,
        ),
        "Groq",
        BACKOFF_SEC,
    )

    try:
        return response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ProviderError("Groq returned a transliteration reply in an unexpected shape.") from None
