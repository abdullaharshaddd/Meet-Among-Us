"""projects, project_members and meetings.project_id (ADR-0035)

Revision ID: d7f3b2a91c54
Revises: c4e1a7d92b30
Create Date: 2026-11-21 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from uuid6 import uuid7

# revision identifiers, used by Alembic.
revision: str = 'd7f3b2a91c54'
down_revision: Union[str, Sequence[str], None] = 'c4e1a7d92b30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GENERAL = "General"


def backfill_general_projects(bind) -> None:
    """Every workspace that already has meetings gets a "General" project holding those meetings, and every
    current workspace member joins it (the owner as lead), so nobody loses access to an existing meeting.
    A function, so the migration test can run exactly this code against seeded data."""
    workspaces = bind.execute(
        sa.text(
            "select distinct m.workspace_id, w.owner_user_id from meetings m "
            "join workspaces w on w.id = m.workspace_id where m.project_id is null"
        )
    ).all()

    for workspace_id, owner_user_id in workspaces:
        project_id = uuid7()
        bind.execute(
            sa.text(
                "insert into projects (id, workspace_id, name, created_by) "
                "values (:id, :workspace_id, :name, :created_by)"
            ),
            {"id": project_id, "workspace_id": workspace_id, "name": GENERAL, "created_by": owner_user_id},
        )
        bind.execute(
            sa.text("update meetings set project_id = :project_id where workspace_id = :workspace_id and project_id is null"),
            {"project_id": project_id, "workspace_id": workspace_id},
        )
        members = bind.execute(
            sa.text("select user_id from workspace_members where workspace_id = :workspace_id"),
            {"workspace_id": workspace_id},
        ).all()

        for (user_id,) in members:
            bind.execute(
                sa.text(
                    "insert into project_members (id, project_id, workspace_id, user_id, role, added_by) "
                    "values (:id, :project_id, :workspace_id, :user_id, :role, :added_by)"
                ),
                {
                    "id": uuid7(),
                    "project_id": project_id,
                    "workspace_id": workspace_id,
                    "user_id": user_id,
                    "role": "lead" if user_id == owner_user_id else "member",
                    "added_by": owner_user_id,
                },
            )


def upgrade() -> None:
    op.create_table('projects',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('workspace_id', sa.UUID(), nullable=False),
    sa.Column('name', postgresql.CITEXT(), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('workspace_id', 'name', name='uq_projects_workspace_id_name'),
    sa.UniqueConstraint('id', 'workspace_id', name='uq_projects_id_workspace_id'),
    )
    op.create_index('ix_projects_workspace_id', 'projects', ['workspace_id'])

    op.create_table('project_members',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('project_id', sa.UUID(), nullable=False),
    sa.Column('workspace_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('role', sa.Enum('lead', 'member', name='project_role'), nullable=False),
    sa.Column('added_by', sa.UUID(), nullable=True),
    sa.Column('added_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id', 'workspace_id'], ['projects.id', 'projects.workspace_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id', 'user_id'], ['workspace_members.workspace_id', 'workspace_members.user_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['added_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'user_id', name='uq_project_members_project_id_user_id'),
    )
    op.create_index('ix_project_members_user_id', 'project_members', ['user_id'])
    op.create_index('ix_project_members_project_id', 'project_members', ['project_id'])

    # meetings.project_id: add it empty, fill it, then make it required.
    op.add_column('meetings', sa.Column('project_id', sa.UUID(), nullable=True))
    # Offline SQL generation (alembic --sql, and the migration tests) has no database to read from.
    if not op.get_context().as_sql:
        backfill_general_projects(op.get_bind())
    op.alter_column('meetings', 'project_id', nullable=False)
    op.create_foreign_key(
        'fk_meetings_project_id_workspace_id', 'meetings', 'projects',
        ['project_id', 'workspace_id'], ['id', 'workspace_id'], ondelete='CASCADE',
    )
    op.create_index('ix_meetings_project_id_created_at', 'meetings', ['project_id', 'created_at'])

    # invites.project_id existed without a foreign key. No invite uses it yet, so this cannot fail.
    op.create_foreign_key('fk_invites_project_id', 'invites', 'projects', ['project_id'], ['id'], ondelete='CASCADE')


def downgrade() -> None:
    op.drop_constraint('fk_invites_project_id', 'invites', type_='foreignkey')
    op.drop_index('ix_meetings_project_id_created_at', table_name='meetings')
    op.drop_constraint('fk_meetings_project_id_workspace_id', 'meetings', type_='foreignkey')
    op.drop_column('meetings', 'project_id')
    op.drop_index('ix_project_members_project_id', table_name='project_members')
    op.drop_index('ix_project_members_user_id', table_name='project_members')
    op.drop_table('project_members')
    op.drop_index('ix_projects_workspace_id', table_name='projects')
    op.drop_table('projects')
    op.execute("DROP TYPE project_role")
