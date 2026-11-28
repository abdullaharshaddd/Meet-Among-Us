import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from uuid6 import uuid7

from app.models import Base


class TrackStatus(str, enum.Enum):
    JOINED = "joined"
    RECORDING = "recording"
    UPLOADING = "uploading"
    UPLOADED = "uploaded"
    SKIPPED = "skipped"
    ALIGNED = "aligned"
    FAILED = "failed"


class BeaconKind(str, enum.Enum):
    START = "start"
    END = "end"
    MANUAL = "manual"


def _enum(enum_class: type[enum.Enum], name: str) -> Enum:
    return Enum(enum_class, name=name, values_callable=lambda e: [m.value for m in e])


class RecordingTrack(Base):
    __tablename__ = "recording_tracks"
    __table_args__ = (UniqueConstraint("meeting_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    meeting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    device_label: Mapped[str | None] = mapped_column(String, nullable=True)
    sample_rate: Mapped[int] = mapped_column(Integer, nullable=False, default=16000)
    is_beacon_device: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The phone's own clock, so only for diagnostics. Alignment uses the chirp, never these.
    chirp_start_played_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    chirp_end_played_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at_device_clock: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    chirp_start_offset_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    chirp_end_offset_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    clock_drift_ppm: Mapped[float | None] = mapped_column(Float, nullable=True)
    global_offset_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_reference: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[TrackStatus] = mapped_column(
        _enum(TrackStatus, "track_status"), nullable=False, default=TrackStatus.JOINED
    )
    total_chunks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunks_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AudioChunk(Base):
    __tablename__ = "audio_chunks"
    # One row per chunk number per track, which is what makes a repeated upload harmless.
    __table_args__ = (UniqueConstraint("track_id", "sequence"), Index("ix_audio_chunks_track_id", "track_id"))

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    track_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recording_tracks.id", ondelete="CASCADE"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    audio_key: Mapped[str] = mapped_column(String, nullable=False)
    duration_sec: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum: Mapped[str] = mapped_column(String, nullable=False)
    # Null until the app confirms the file is in storage.
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BeaconPlay(Base):
    __tablename__ = "beacon_plays"
    __table_args__ = (Index("ix_beacon_plays_meeting_id", "meeting_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    meeting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[BeaconKind] = mapped_column(_enum(BeaconKind, "beacon_kind"), nullable=False)
    played_at_device_clock: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
