"""drop year from graduate_program_researcher

A coluna `year` gerava uma linha por ano de importação do ETL (UNIQUE em
programa, pesquisador e ano) e duplicava vínculos nos JOINs. O vínculo passa
a ser único por (graduate_program_id, researcher_id). Os endpoints legados do
v1 que expunham o ano usam um período fixo (últimos 10 anos).

Pré-requisito de deploy: o ETL (capes_researchers) já não pode gravar `year`.

Revision ID: e3b7a1c5d9f2
Revises: d9b4f2c6a8e1
Create Date: 2026-11-28 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e3b7a1c5d9f2'
down_revision: Union[str, Sequence[str], None] = 'd9b4f2c6a8e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'graduate_program_researcher'
PKEY = 'graduate_program_researcher_pkey'
UQ_WITH_YEAR = 'uq_graduate_program_researcher_program_researcher_year'
# Variante criada fora das migrations em alguns bancos.
UQ_PAIR = 'uq_graduate_program_researcher_program_researcher'


def upgrade() -> None:
    """Upgrade schema."""
    # Mantém uma linha por vínculo: a da importação mais recente; em empate,
    # PERMANENTE vence COLABORADOR (mesma prioridade usada pelo ETL).
    op.execute(f"""
        DELETE FROM {TABLE}
        WHERE ctid NOT IN (
            SELECT DISTINCT ON (graduate_program_id, researcher_id) ctid
            FROM {TABLE}
            ORDER BY
                graduate_program_id,
                researcher_id,
                year DESC NULLS LAST,
                (type_ = 'PERMANENTE') DESC NULLS LAST
        );
    """)
    op.execute(
        f'ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {UQ_WITH_YEAR};'
    )
    op.execute(f'ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {UQ_PAIR};')
    op.execute(f'ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {PKEY};')
    op.execute(f'ALTER TABLE {TABLE} DROP COLUMN IF EXISTS year;')
    op.execute(
        f'ALTER TABLE {TABLE} ADD CONSTRAINT {PKEY} '
        'PRIMARY KEY (graduate_program_id, researcher_id);'
    )


def downgrade() -> None:
    """Downgrade schema.

    O histórico de anos removido no upgrade não é recuperado: todas as linhas
    recebem o ano corrente.
    """
    op.execute(f'ALTER TABLE {TABLE} ADD COLUMN year INT;')
    op.execute(
        f'UPDATE {TABLE} SET year = EXTRACT(YEAR FROM CURRENT_DATE)::INT;'
    )
    op.execute(f'ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {PKEY};')
    op.execute(
        f'ALTER TABLE {TABLE} ADD CONSTRAINT {UQ_WITH_YEAR} '
        'UNIQUE (graduate_program_id, researcher_id, year);'
    )
