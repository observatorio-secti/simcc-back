"""add graduate_program_member table for full CAPES faculty listing

Revision ID: d9e0f1a2b3c4
Revises: c8d9e1f2a3b4
Create Date: 2026-12-14 06:00:00.000000

"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd9e0f1a2b3c4'
down_revision: Union[str, Sequence[str], None] = 'c8d9e1f2a3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'graduate_program_member',
        sa.Column(
            'id',
            postgresql.UUID(as_uuid=True),
            server_default=sa.text('gen_random_uuid()'),
            nullable=False,
        ),
        sa.Column(
            'graduate_program_id',
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('normalized_name', sa.String(), nullable=False),
        sa.Column(
            'researcher_id',
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('ies_acronym', sa.String(), nullable=True),
        sa.Column('lattes_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ['graduate_program_id'],
            ['graduate_program.graduate_program_id'],
            onupdate='CASCADE',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['researcher_id'],
            ['researcher.id'],
            onupdate='CASCADE',
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'graduate_program_id',
            'normalized_name',
            name='uq_gp_member_program_name',
        ),
    )
    op.create_index(
        'idx_gp_member_program_id',
        'graduate_program_member',
        ['graduate_program_id'],
    )
    op.create_index(
        'idx_gp_member_researcher_id',
        'graduate_program_member',
        ['researcher_id'],
    )
    op.execute("""
        INSERT INTO graduate_program_member (
            graduate_program_id,
            researcher_id,
            name,
            normalized_name,
            category,
            lattes_id
        )
        SELECT
            gpr.graduate_program_id,
            r.id,
            r.name,
            COALESCE(
                NULLIF(
                    regexp_replace(upper(r.name), '[^A-Z0-9]', '', 'g'),
                    ''
                ),
                r.id::text
            ),
            gpr.type_,
            r.lattes_id
        FROM graduate_program_researcher gpr
        JOIN researcher r ON r.id = gpr.researcher_id
        ON CONFLICT (graduate_program_id, normalized_name) DO NOTHING;
    """)


def downgrade() -> None:
    op.drop_index(
        'idx_gp_member_researcher_id', table_name='graduate_program_member'
    )
    op.drop_index(
        'idx_gp_member_program_id', table_name='graduate_program_member'
    )
    op.drop_table('graduate_program_member')
