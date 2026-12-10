"""failed_step gains align

Revision ID: f2b8d5e61a97
Revises: e9a4c6b13d78
Create Date: 2026-12-10 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f2b8d5e61a97'
down_revision: Union[str, Sequence[str], None] = 'e9a4c6b13d78'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres refuses ALTER TYPE ... ADD VALUE inside a transaction, so this step commits on its own.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE failed_step ADD VALUE IF NOT EXISTS 'align'")


def downgrade() -> None:
    # Postgres cannot drop a value from an enum. Leaving 'align' in the type is harmless.
    pass
