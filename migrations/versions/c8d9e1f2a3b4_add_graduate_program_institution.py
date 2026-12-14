"""add graduate_program_institution table and associative flag

Revision ID: c8d9e1f2a3b4
Revises: f7c2a9e4b1d0
Create Date: 2026-12-14 05:30:00.000000

"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c8d9e1f2a3b4'
down_revision: Union[str, Sequence[str], None] = 'f7c2a9e4b1d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'graduate_program',
        'institution_id',
        existing_type=postgresql.UUID(),
        nullable=True,
    )
    op.execute(
        'ALTER TABLE graduate_program '
        'ADD COLUMN IF NOT EXISTS is_associative BOOLEAN NOT NULL DEFAULT false;'
    )
    op.create_table(
        'graduate_program_institution',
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
        sa.Column(
            'institution_id',
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column('ies_code', sa.String(), nullable=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('acronym', sa.String(), nullable=True),
        sa.Column(
            'is_headquarters',
            sa.Boolean(),
            server_default=sa.text('false'),
            nullable=False,
        ),
        sa.Column('email', sa.String(), nullable=True),
        sa.Column('phone', sa.String(), nullable=True),
        sa.Column('site', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ['graduate_program_id'],
            ['graduate_program.graduate_program_id'],
            onupdate='CASCADE',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['institution_id'],
            ['institution.id'],
            onupdate='CASCADE',
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'graduate_program_id',
            'name',
            name='uq_gp_institution_program_name',
        ),
    )
    op.create_index(
        'idx_gp_institution_program_id',
        'graduate_program_institution',
        ['graduate_program_id'],
    )
    op.create_index(
        'idx_gp_institution_institution_id',
        'graduate_program_institution',
        ['institution_id'],
    )
    op.execute("""
        INSERT INTO graduate_program_institution (
            graduate_program_id,
            institution_id,
            name,
            acronym,
            is_headquarters,
            email,
            phone,
            site
        )
        SELECT
            gp.graduate_program_id,
            i.id,
            i.name,
            i.acronym,
            true,
            gp.email,
            gp.phone,
            gp.site
        FROM graduate_program gp
        JOIN institution i ON i.id = gp.institution_id
        ON CONFLICT (graduate_program_id, name) DO NOTHING;
    """)


def downgrade() -> None:
    op.drop_index(
        'idx_gp_institution_institution_id',
        table_name='graduate_program_institution',
    )
    op.drop_index(
        'idx_gp_institution_program_id',
        table_name='graduate_program_institution',
    )
    op.drop_table('graduate_program_institution')
    op.drop_column('graduate_program', 'is_associative')
