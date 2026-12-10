"""The align step: finds the host's chirp in each phone's recording, picks the reference track and saves how far
every other track is shifted from it. See docs/adr/0038-alignment-and-best-track.md.

A meeting with one phone has nothing to line up against, so it only marks that track as the reference.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.core import ml_client, storage
from app.core.exceptions import TrackAnalysisFailedError
from app.models.recording import RecordingTrack, TrackStatus
from app.repositories import recording_repository

# Closer together than this and a phone's clock speed cannot be told apart from chirp-timing noise.
MIN_DRIFT_GAP_SEC = 30.0


@dataclass(frozen=True)
class Placement:
    track_id: UUID
    is_reference: bool
    start_offset_ms: float | None
    end_offset_ms: float | None
    drift_ppm: float | None


def track_chunk_keys(db: Session, track_id: UUID) -> list[str]:
    return [chunk.audio_key for chunk in recording_repository.list_uploaded_chunks(db, track_id)]


def stitch(chunk_keys: list[str]) -> bytes:
    """Each chunk was cut between AAC frames and carries its own headers, so joining the bytes gives one valid file."""
    return b"".join(storage.get_object_bytes(key) for key in chunk_keys)


def reference_chunk_keys(db: Session, meeting_id: UUID) -> list[str]:
    for track in recording_repository.list_tracks(db, meeting_id):
        if track.is_reference:
            return track_chunk_keys(db, track.id)

    return []


def _span(chirp_times: list[float]) -> float:
    return chirp_times[-1] - chirp_times[0] if chirp_times else 0.0


def place_tracks(analyses: dict[UUID, ml_client.TrackAnalysis]) -> list[Placement]:
    """Pure maths on what the ML service heard. The reference is the track with the loudest speech."""
    loudest = max(analyses, key=lambda track_id: analyses[track_id].speech_rms_dbfs if analyses[track_id].speech_rms_dbfs is not None else float("-inf"))
    reference = analyses[loudest]
    reference_has_span = _span(reference.chirp_times_sec) >= MIN_DRIFT_GAP_SEC
    placements = []

    for track_id, analysis in analyses.items():
        heard = analysis.chirp_times_sec

        if not heard or not reference.chirp_times_sec:
            placements.append(Placement(track_id, track_id == loudest, None, None, None))
            continue

        if track_id == loudest:
            placements.append(Placement(track_id, True, 0.0, 0.0 if reference_has_span else None, 0.0 if reference_has_span else None))
            continue

        start_offset = (heard[0] - reference.chirp_times_sec[0]) * 1000
        end_offset = None
        drift = None

        if reference_has_span and _span(heard) >= MIN_DRIFT_GAP_SEC:
            end_offset = (heard[-1] - reference.chirp_times_sec[-1]) * 1000
            drift = (_span(heard) - _span(reference.chirp_times_sec)) / _span(reference.chirp_times_sec) * 1_000_000

        placements.append(Placement(track_id, False, start_offset, end_offset, drift))

    return placements


def align(db: Session, meeting_id: UUID) -> None:
    tracks = [track for track in recording_repository.list_tracks(db, meeting_id) if track.status != TrackStatus.SKIPPED]

    if len(tracks) == 1:
        tracks[0].is_reference = True
        tracks[0].status = TrackStatus.ALIGNED
        db.commit()

        return

    jobs = [(track.id, track_chunk_keys(db, track.id), sum(c.duration_sec for c in recording_repository.list_uploaded_chunks(db, track.id))) for track in tracks]

    # End the transaction before the slow calls, so the connection is not held open while the ML service works.
    db.commit()

    analyses = {}

    for track_id, keys, expected_sec in jobs:
        analysis = ml_client.analyze_track(stitch(keys))
        # If the joined chunks did not decode cleanly the length comes out short, and every offset after that would be wrong.
        if abs(analysis.duration_sec - expected_sec) > max(2.0, expected_sec * 0.02):
            raise TrackAnalysisFailedError(
                f"One phone's recording did not join up cleanly: expected {expected_sec:.0f} s of audio but read {analysis.duration_sec:.0f} s."
            )

        analyses[track_id] = analysis

    by_id: dict[UUID, RecordingTrack] = {track.id: track for track in recording_repository.list_tracks(db, meeting_id)}

    for placement in place_tracks(analyses):
        track = by_id[placement.track_id]
        track.is_reference = placement.is_reference
        track.chirp_start_offset_ms = placement.start_offset_ms
        track.chirp_end_offset_ms = placement.end_offset_ms
        track.clock_drift_ppm = placement.drift_ppm
        track.global_offset_ms = placement.start_offset_ms
        track.status = TrackStatus.ALIGNED

    db.commit()
