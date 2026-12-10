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
# Must match FRAME_SEC in ml/ml/service.py: the length of one entry in a track's frame levels.
FRAME_SEC = 0.5
# What a phone counts as when it recorded nothing at all of a moment someone spoke.
SILENT_DBFS = -80.0


@dataclass(frozen=True)
class Placement:
    track_id: UUID
    is_reference: bool
    start_offset_ms: float | None
    end_offset_ms: float | None
    drift_ppm: float | None
    # True when the offset came from lining the sound up, not from the chirp.
    measured_by_sound: bool = False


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


def base_track(analyses: dict[UUID, ml_client.TrackAnalysis]) -> UUID:
    """The track every other track is first measured against: the one that heard the most chirps, then the loudest.
    It is only a starting point. The reference is chosen afterwards and the offsets are re-based onto it."""
    return max(analyses, key=lambda track_id: (len(analyses[track_id].chirp_times_sec), _loudness(analyses[track_id])))


def _loudness(analysis: ml_client.TrackAnalysis) -> float:
    return analysis.speech_rms_dbfs if analysis.speech_rms_dbfs is not None else float("-inf")


def speech_shortfall_db(analyses: dict[UUID, ml_client.TrackAnalysis], base: UUID, start_offsets_ms: dict[UUID, float]) -> dict[UUID, float]:
    """For each phone: on average, how many dB quieter it was than the best phone, over every moment anyone spoke.

    A phone beside one speaker hears the others only faintly, so it falls far behind the best phone whenever they talk.
    A phone that hears everyone reasonably well stays close behind. Lower is better. Empty when it cannot be measured."""
    measured = [track_id for track_id in start_offsets_ms if analyses[track_id].frame_dbfs]

    if base not in measured or len(measured) < 2:
        return {}

    shifts = {track_id: round(start_offsets_ms[track_id] / 1000 / FRAME_SEC) for track_id in measured}
    behind = {track_id: 0.0 for track_id in measured}
    moments = 0

    for frame in range(len(analyses[base].frame_dbfs)):
        levels: dict[UUID, float] = {}
        someone_spoke = False

        for track_id in measured:
            index = frame + shifts[track_id]
            track = analyses[track_id]
            inside = 0 <= index < len(track.frame_dbfs)
            levels[track_id] = track.frame_dbfs[index] if inside else SILENT_DBFS
            someone_spoke = someone_spoke or (inside and index < len(track.speech_frames) and track.speech_frames[index])

        if not someone_spoke:
            continue

        best = max(levels.values())
        moments += 1

        for track_id, level in levels.items():
            behind[track_id] += best - level

    return {track_id: total / moments for track_id, total in behind.items()} if moments else {}


def choose_reference(analyses: dict[UUID, ml_client.TrackAnalysis], base: UUID, start_offsets_ms: dict[UUID, float]) -> UUID:
    """The phone that heard everybody best. See docs/adr/0040-alignment-fallback-and-reference-choice.md.

    When the phones cannot be compared (no frame levels, or only one has a known offset) it falls back to the phone
    with the loudest speech, which is what the choice was before. A phone with no speech never wins."""
    shortfall = speech_shortfall_db(analyses, base, start_offsets_ms)

    if shortfall:
        return min(shortfall, key=lambda track_id: (shortfall[track_id], -_loudness(analyses[track_id])))

    return max(analyses, key=lambda track_id: _loudness(analyses[track_id]))


def place_tracks(analyses: dict[UUID, ml_client.TrackAnalysis], measured_offsets_ms: dict[UUID, float | None] | None = None) -> list[Placement]:
    """Pure maths on what the ML service heard. `measured_offsets_ms` holds offsets (against the base track) found by
    lining the sound up, for tracks whose chirp was not heard."""
    measured_offsets_ms = measured_offsets_ms or {}
    base = base_track(analyses)
    base_heard = analyses[base].chirp_times_sec
    base_has_span = _span(base_heard) >= MIN_DRIFT_GAP_SEC

    # Each track against the base: (start offset, end offset, drift, found by sound). None means unknown.
    against_base: dict[UUID, tuple[float | None, float | None, float | None, bool]] = {}

    for track_id, analysis in analyses.items():
        heard = analysis.chirp_times_sec

        if track_id == base:
            against_base[track_id] = (0.0, 0.0 if base_has_span else None, 0.0 if base_has_span else None, False)
        elif heard and base_heard:
            end_offset = drift = None

            if base_has_span and _span(heard) >= MIN_DRIFT_GAP_SEC:
                end_offset = (heard[-1] - base_heard[-1]) * 1000
                drift = (_span(heard) - _span(base_heard)) / _span(base_heard) * 1_000_000

            against_base[track_id] = ((heard[0] - base_heard[0]) * 1000, end_offset, drift, False)
        elif measured_offsets_ms.get(track_id) is not None:
            against_base[track_id] = (measured_offsets_ms[track_id], None, None, True)
        else:
            against_base[track_id] = (None, None, None, False)

    nobody_placed = all(values[0] is None for track_id, values in against_base.items() if track_id != base)

    if nobody_placed and not base_heard:
        # Nothing could be compared with the base, so it has no offset to claim either.
        against_base[base] = (None, None, None, False)

    known_starts = {track_id: values[0] for track_id, values in against_base.items() if values[0] is not None}
    reference = choose_reference(analyses, base, known_starts)
    ref_start, ref_end, ref_drift, ref_by_sound = against_base[reference]

    def minus(value: float | None, reference_value: float | None) -> float | None:
        return None if value is None or reference_value is None else value - reference_value

    placements = []

    for track_id in analyses:
        start, end, drift, by_sound = against_base[track_id]

        if track_id == reference:
            placements.append(Placement(track_id, True, 0.0 if ref_start is not None else None, 0.0 if ref_end is not None else None, 0.0 if ref_drift is not None else None, by_sound))
            continue

        # Re-based onto the reference. Anything that depended on a missing number stays unknown.
        placements.append(Placement(track_id, False, minus(start, ref_start), minus(end, ref_end), minus(drift, ref_drift), by_sound or ref_by_sound))

    return placements


def _measure_missing_offsets(analyses: dict[UUID, ml_client.TrackAnalysis], keys_by_track: dict[UUID, list[str]]) -> dict[UUID, float | None]:
    """The backup for a missed chirp: line the track up with the base track by sound. Nothing is downloaded when every chirp was heard."""
    base = base_track(analyses)
    missing = [track_id for track_id, analysis in analyses.items() if track_id != base and not (analysis.chirp_times_sec and analyses[base].chirp_times_sec)]

    if not missing:
        return {}

    base_audio = stitch(keys_by_track[base])
    found: dict[UUID, float | None] = {}

    for track_id in missing:
        seconds = ml_client.find_track_offset(base_audio, stitch(keys_by_track[track_id]))
        found[track_id] = None if seconds is None else seconds * 1000

    return found


def align(db: Session, meeting_id: UUID) -> None:
    tracks = [track for track in recording_repository.list_tracks(db, meeting_id) if track.status != TrackStatus.SKIPPED]

    if len(tracks) == 1:
        tracks[0].is_reference = True
        tracks[0].status = TrackStatus.ALIGNED
        db.commit()

        return

    jobs = [(track.id, track_chunk_keys(db, track.id), sum(c.duration_sec for c in recording_repository.list_uploaded_chunks(db, track.id))) for track in tracks]
    keys_by_track = {track_id: keys for track_id, keys, _ in jobs}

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

    for placement in place_tracks(analyses, _measure_missing_offsets(analyses, keys_by_track)):
        track = by_id[placement.track_id]
        track.is_reference = placement.is_reference
        # Only an offset the chirp gave is called a chirp offset. One found from the sound lives in global_offset_ms alone.
        track.chirp_start_offset_ms = None if placement.measured_by_sound else placement.start_offset_ms
        track.chirp_end_offset_ms = placement.end_offset_ms
        track.clock_drift_ppm = placement.drift_ppm
        track.global_offset_ms = placement.start_offset_ms
        track.status = TrackStatus.ALIGNED

    db.commit()
