"""transcript_segments.text_roman

Revision ID: a3c9e5d71f20
Revises: f2b8d5e61a97
Create Date: 2026-12-10 23:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3c9e5d71f20'
down_revision: Union[str, Sequence[str], None] = 'f2b8d5e61a97'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('transcript_segments', sa.Column('text_roman', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('transcript_segments', 'text_roman')
