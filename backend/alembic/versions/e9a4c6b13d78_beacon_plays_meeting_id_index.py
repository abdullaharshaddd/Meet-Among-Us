"""index on beacon_plays.meeting_id

Revision ID: e9a4c6b13d78
Revises: d7f3b2a91c54
Create Date: 2026-11-27 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e9a4c6b13d78'
down_revision: Union[str, Sequence[str], None] = 'd7f3b2a91c54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_beacon_plays_meeting_id', 'beacon_plays', ['meeting_id'])


def downgrade() -> None:
    op.drop_index('ix_beacon_plays_meeting_id', table_name='beacon_plays')
