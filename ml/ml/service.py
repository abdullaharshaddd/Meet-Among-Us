"""Local HTTP service wrapping the embedding + quality-gate pipeline — see
docs/adr/0014-ml-as-local-service.md for why this is a separate process instead of an
import into /backend.

Run with: uv run --project ml uvicorn ml.service:app --port $ML_SERVICE_PORT
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Literal

import numpy as np
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ml import audio, chirp, config, embedding, offset, quality, romanise, segments, summarizer, vad
from ml.transcription import base as transcription_base
from ml.transcription import engines, pipeline


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Loading is slow (seconds); doing it here means the first real request is fast,
    # not the health check — see embedding.py. VAD lazy-loads on first use in
    # quality.run_quality_gate() instead, since it's cheap enough not to matter.
    audio.check_ffmpeg_installed()
    embedding.load_model()
    config.warn_about_missing_keys(config.load_config(), config.load_summary_config())
    yield


logger = logging.getLogger(__name__)
app = FastAPI(title="Voice Enrollment ML Service", lifespan=lifespan)


class EmbedResponse(BaseModel):
    accepted: bool
    reason_code: str | None
    reason_message: str | None
    duration_sec: float  # total clip length, pre-VAD — enrollment_samples.duration_sec
    speech_duration_sec: float
    snr_db: float
    clipping_fraction: float
    rms_dbfs: float
    embedding: list[float] | None
    model_version: str


class SegmentResponse(BaseModel):
    start: float
    end: float
    embedding: list[float]


class SegmentsResponse(BaseModel):
    model_version: str
    duration_sec: float
    segments: list[SegmentResponse]


# Bump when the backend starts to rely on something new. The backend compares this at startup and warns
# when the ML service it talks to is older than it needs.
API_VERSION = 4
CAPABILITIES = ["transcribe_language_auto", "summarize_unnamed_label", "duration", "track_analysis", "track_frames", "track_offset", "romanise"]


@app.get("/version")
def version() -> dict:
    return {"api_version": API_VERSION, "capabilities": CAPABILITIES}


class DurationResponse(BaseModel):
    duration_sec: float


@app.post("/duration", response_model=DurationResponse)
async def duration(request: Request) -> DurationResponse:
    """Only decodes the audio. Lets the backend refuse a too-long recording before paying for transcription."""
    samples, sample_rate = audio.decode(await request.body())

    return DurationResponse(duration_sec=samples.shape[0] / sample_rate)


class ChirpResponse(BaseModel):
    time_sec: float
    strength: float


FRAME_SEC = 0.5
SILENT_DBFS = -80.0


class TrackAnalysisResponse(BaseModel):
    duration_sec: float
    chirps: list[ChirpResponse]  # earliest first
    speech_sec: float
    # Null when no speech was found. Higher (closer to 0) means the phone heard the room better.
    speech_rms_dbfs: float | None
    # One entry per half second of the recording: how loud it was, and whether anyone was talking. The align step
    # compares these between phones to see which phone heard everybody.
    frame_dbfs: list[float]
    speech_frames: list[bool]


def _frame_levels(samples: np.ndarray, sample_rate: int) -> list[float]:
    hop = int(FRAME_SEC * sample_rate)
    frames = samples[: len(samples) // hop * hop].reshape(-1, hop)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))

    return [round(float(max(level, SILENT_DBFS)), 1) for level in 20 * np.log10(np.maximum(rms, 1e-6))]


@app.post("/track-analysis", response_model=TrackAnalysisResponse)
async def track_analysis(request: Request) -> TrackAnalysisResponse:
    """What the align step needs from one phone's recording: where the sync chirp was heard, and how loud the speech is."""
    samples, sample_rate = audio.decode(await request.body())
    chirps = chirp.find_chirps(samples)
    # The chirp is loud and would count as speech, so it is silenced. The length stays the same so frame times stay true.
    quiet_of_chirps = chirp.silence_chirps(samples, chirps)
    speech = vad.detect_speech_intervals(quiet_of_chirps, sample_rate)
    speech_samples = [quiet_of_chirps[int(start * sample_rate) : int(end * sample_rate)] for start, end in speech]
    heard = np.concatenate(speech_samples) if speech_samples else np.array([], dtype=np.float32)
    levels = _frame_levels(quiet_of_chirps, sample_rate)
    centres = (np.arange(len(levels)) + 0.5) * FRAME_SEC

    return TrackAnalysisResponse(
        duration_sec=samples.shape[0] / sample_rate,
        chirps=[ChirpResponse(time_sec=item.time_sec, strength=item.strength) for item in chirps],
        speech_sec=sum(end - start for start, end in speech),
        speech_rms_dbfs=quality.rms_dbfs(heard) if heard.size else None,
        frame_dbfs=levels,
        speech_frames=[any(start <= centre <= end for start, end in speech) for centre in centres],
    )


class OffsetResponse(BaseModel):
    offset_sec: float | None  # null when the two recordings do not clearly share sound
    confidence: float


@app.post("/track-offset", response_model=OffsetResponse)
async def track_offset(request: Request, reference_bytes: int = Query(gt=0)) -> OffsetResponse:
    """The body is the reference recording followed by the other recording, and `reference_bytes` says where the
    first one ends. Two files in one body avoids a multipart upload for an internal call."""
    body = await request.body()
    reference, sample_rate = audio.decode(body[:reference_bytes])
    other, _ = audio.decode(body[reference_bytes:])
    found = offset.find_offset(reference, other, sample_rate)

    return OffsetResponse(offset_sec=found.offset_sec if found else None, confidence=found.confidence if found else 0.0)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/embed", response_model=EmbedResponse)
async def embed_sample(request: Request, min_speech_sec: float = Query(gt=0)) -> EmbedResponse:
    """Body is the raw audio file bytes (WAV/FLAC/m4a) — an internal service call, not a
    browser upload, so a plain octet-stream body is simpler than multipart."""
    audio_bytes = await request.body()
    samples, sample_rate = audio.decode(audio_bytes)
    result = quality.run_quality_gate(samples, sample_rate, min_speech_sec)

    vector = None
    if result.accepted:
        vector = embedding.embed(audio.normalise_amplitude(samples))

    return EmbedResponse(
        accepted=result.accepted,
        reason_code=result.reason_code,
        reason_message=result.reason_message,
        duration_sec=samples.shape[0] / sample_rate,
        speech_duration_sec=result.metrics.speech_duration_sec,
        snr_db=result.metrics.snr_db,
        clipping_fraction=result.metrics.clipping_fraction,
        rms_dbfs=result.metrics.rms_dbfs,
        embedding=vector,
        model_version=embedding.MODEL_VERSION,
    )


@app.post("/segments", response_model=SegmentsResponse)
async def find_segments(
    request: Request,
    merge_gap_sec: float = Query(gt=0),
    min_segment_sec: float = Query(gt=0),
    split_over_sec: float = Query(gt=0),
    window_sec: float = Query(gt=0),
    absorb_under_sec: float = Query(gt=0),
) -> SegmentsResponse:
    settings = segments.SegmentSettings(
        merge_gap_sec=merge_gap_sec,
        min_segment_sec=min_segment_sec,
        split_over_sec=split_over_sec,
        window_sec=window_sec,
        absorb_under_sec=absorb_under_sec,
    )
    audio_bytes = await request.body()
    samples, sample_rate = audio.decode(audio_bytes)
    found = segments.find_segments(audio.normalise_amplitude(samples), sample_rate, settings)

    return SegmentsResponse(
        model_version=embedding.MODEL_VERSION,
        duration_sec=samples.shape[0] / sample_rate,
        segments=[
            SegmentResponse(start=item.start, end=item.end, embedding=item.embedding) for item in found
        ],
    )


class WordResponse(BaseModel):
    text: str
    start: float
    end: float


class TranscribeResponse(BaseModel):
    engine: str
    language: str | None  # the language the engine reported for the whole file
    words: list[WordResponse]
    script_warning: str | None  # set when Urdu speech came back in Devanagari
    requests_made: int  # more than 1 when the file was split at silence
    duration_sec: float


@app.exception_handler(transcription_base.TranscriptionError)
def transcription_error_handler(request: Request, exc: transcription_base.TranscriptionError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.post("/transcribe", response_model=TranscribeResponse)
async def transcribe(
    request: Request,
    engine: Literal["groq", "elevenlabs"] | None = Query(default=None),
    language: Literal["ur", "en", "auto"] = Query(default="auto"),
) -> TranscribeResponse:
    settings = config.load_config()
    audio_bytes = await request.body()
    samples, sample_rate = audio.decode(audio_bytes)
    # The sync chirp makes Whisper write "music", so it is silenced. The length stays the same, so word times still match the clock.
    samples = chirp.silence_chirps(samples, chirp.find_chirps(samples))

    # An engine named in the request is used alone. Otherwise the default goes first and Groq catches its failures.
    chosen_engine = engine or settings.default_engine
    order = [chosen_engine] if engine or chosen_engine == "groq" else [chosen_engine, "groq"]
    failure: transcription_base.TranscriptionError | None = None

    for name in order:
        max_bytes = settings.groq_max_bytes if name == "groq" else None
        transcriber = engines.build_transcriber(name, settings)

        try:
            if language == "auto":
                result, requests_made = pipeline.transcribe_auto(samples, sample_rate, transcriber, max_bytes)
            else:
                result, requests_made = pipeline.transcribe_samples(samples, sample_rate, transcriber, language, max_bytes)
        except transcription_base.TranscriptionError as error:
            logger.warning("%s transcription failed (%s), trying the next engine if there is one", name, type(error).__name__)
            failure = failure or error

            continue

        return TranscribeResponse(
            engine=name,
            language=result.language,
            words=[WordResponse(text=word.text, start=word.start, end=word.end) for word in result.words],
            script_warning=transcription_base.script_warning(result.words),
            requests_made=requests_made,
            duration_sec=samples.shape[0] / sample_rate,
        )

    raise failure


class RomaniseRequest(BaseModel):
    texts: list[str] = Field(min_length=1)


class RomaniseResponse(BaseModel):
    texts: list[str]  # same length and order as the request


# A plain def, not async: the call to the provider blocks, so FastAPI runs it in a worker thread.
@app.post("/romanise", response_model=RomaniseResponse)
def romanise_texts(body: RomaniseRequest) -> RomaniseResponse:
    return RomaniseResponse(texts=romanise.romanise_texts(body.texts, config.load_summary_config()))


class SummarizeRequest(BaseModel):
    turns: list[summarizer.Turn] = Field(min_length=1)


class SummarizeResponse(summarizer.SummaryOutput):
    engine: str
    model: str
    attempts: int  # 2 means the first reply failed the checks and the retry passed
    dropped_decisions: int  # decisions removed because the transcript did not back them
    dropped_action_items: int


# A plain def, not async: the call to the provider blocks, so FastAPI runs it in a worker thread.
@app.post("/summarize", response_model=SummarizeResponse)
def summarize(
    body: SummarizeRequest, engine: Literal["groq", "gemini"] | None = Query(default=None)
) -> SummarizeResponse:
    settings = config.load_summary_config()
    chosen = engine or settings.default_engine
    chat_summarizer = summarizer.build_summarizer(chosen, settings)
    result = summarizer.summarize_with_retry(chat_summarizer, body.turns)

    return SummarizeResponse(
        **result.output.model_dump(),
        engine=chosen,
        model=chat_summarizer.model,
        attempts=result.attempts,
        dropped_decisions=result.dropped_decisions,
        dropped_action_items=result.dropped_action_items,
    )
