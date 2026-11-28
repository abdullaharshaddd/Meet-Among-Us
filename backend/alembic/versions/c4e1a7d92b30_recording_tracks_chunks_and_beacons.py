"""recording tracks, audio chunks, beacon plays and the recorder meeting statuses

Revision ID: c4e1a7d92b30
Revises: 5b9ad24f5c5e
Create Date: 2026-11-14 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c4e1a7d92b30'
down_revision: Union[str, Sequence[str], None] = '5b9ad24f5c5e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_MEETING_STATUSES = ('lobby', 'recording', 'uploading', 'ready_for_alignment')


def upgrade() -> None:
    # Postgres refuses ALTER TYPE ... ADD VALUE inside a transaction, so this step commits on its own.
    with op.get_context().autocommit_block():
        for value in NEW_MEETING_STATUSES:
            op.execute(f"ALTER TYPE meeting_status ADD VALUE IF NOT EXISTS '{value}'")

    op.create_table('recording_tracks',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('meeting_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('device_label', sa.String(), nullable=True),
    sa.Column('sample_rate', sa.Integer(), nullable=False),
    sa.Column('is_beacon_device', sa.Boolean(), nullable=False),
    sa.Column('chirp_start_played_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('chirp_end_played_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('started_at_device_clock', sa.DateTime(timezone=True), nullable=True),
    sa.Column('chirp_start_offset_ms', sa.Float(), nullable=True),
    sa.Column('chirp_end_offset_ms', sa.Float(), nullable=True),
    sa.Column('clock_drift_ppm', sa.Float(), nullable=True),
    sa.Column('global_offset_ms', sa.Float(), nullable=True),
    sa.Column('is_reference', sa.Boolean(), nullable=False),
    sa.Column('status', sa.Enum('joined', 'recording', 'uploading', 'uploaded', 'skipped', 'aligned', 'failed', name='track_status'), nullable=False),
    sa.Column('total_chunks', sa.Integer(), nullable=True),
    sa.Column('chunks_received', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['meeting_id'], ['meetings.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('meeting_id', 'user_id')
    )
    op.create_table('audio_chunks',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('track_id', sa.UUID(), nullable=False),
    sa.Column('sequence', sa.Integer(), nullable=False),
    sa.Column('audio_key', sa.String(), nullable=False),
    sa.Column('duration_sec', sa.Float(), nullable=False),
    sa.Column('recorded_started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('checksum', sa.String(), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['track_id'], ['recording_tracks.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('track_id', 'sequence')
    )
    op.create_index('ix_audio_chunks_track_id', 'audio_chunks', ['track_id'], unique=False)
    op.create_table('beacon_plays',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('meeting_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Enum('start', 'end', 'manual', name='beacon_kind'), nullable=False),
    sa.Column('played_at_device_clock', sa.DateTime(timezone=True), nullable=False),
    sa.Column('recorded_by_user_id', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['meeting_id'], ['meetings.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recorded_by_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    op.drop_table('beacon_plays')
    op.drop_index('ix_audio_chunks_track_id', table_name='audio_chunks')
    op.drop_table('audio_chunks')
    op.drop_table('recording_tracks')
    op.execute('DROP TYPE beacon_kind')
    op.execute('DROP TYPE track_status')
    # Postgres cannot remove a value from an enum, so the four new meeting statuses stay after a downgrade.
    # They are harmless: nothing sets them until the recorder runs.
