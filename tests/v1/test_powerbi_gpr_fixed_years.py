"""Endpoints legados que expunham graduate_program_researcher.year.

A coluna foi removida; os endpoints passam a usar um período fixo (últimos 10
anos, incluindo o corrente) mantendo nomes e colunas dos CSVs do Power BI.
"""

from datetime import date
from unittest.mock import MagicMock

import pytest
import pytest_asyncio

from simcc.core.db.models import GraduateProgramResearcher
from simcc.v1.queries.graduate_program_query import (
    GraduateProgramResearcherQuery,
)
from simcc.v1.queries.powerBi_query import (
    ArticleDistinctNovoCsvDbQuery,
    GraduateProgramResearcherYearUnnestQuery,
    ProductionCoauthorsCsvDbQuery,
    ProductionDistinctNovoCsvDbQuery,
)

QUERIES = [
    GraduateProgramResearcherQuery,
    GraduateProgramResearcherYearUnnestQuery,
    ProductionCoauthorsCsvDbQuery,
    ArticleDistinctNovoCsvDbQuery,
    ProductionDistinctNovoCsvDbQuery,
]

CURRENT_YEAR = date.today().year


@pytest.mark.parametrize('query_cls', QUERIES)
def test_queries_do_not_read_gpr_year(query_cls):
    sql = query_cls(MagicMock()).build_sql()
    assert 'gpr.year' not in sql
    assert 'MAX(year)' not in sql


def test_model_has_no_year_column():
    assert 'year' not in GraduateProgramResearcher.__table__.columns


@pytest_asyncio.fixture
async def linked_researcher(
    session, researcher_factory, graduate_program_factory
):
    researcher = await researcher_factory()
    program = await graduate_program_factory()
    session.add(
        GraduateProgramResearcher(
            graduate_program_id=program.graduate_program_id,
            researcher_id=researcher.id,
            type_='PERMANENTE',
        )
    )
    await session.commit()
    return researcher, program


@pytest.mark.asyncio
async def test_year_unnest_returns_last_10_years(session, linked_researcher):
    researcher, program = linked_researcher
    rows = await GraduateProgramResearcherYearUnnestQuery(session).execute()
    mine = [
        r
        for r in rows
        if r['researcher_id'] == str(researcher.id)
        and r['graduate_program_id'] == str(program.graduate_program_id)
    ]
    assert sorted(r['year'] for r in mine) == [
        str(y) for y in range(CURRENT_YEAR - 9, CURRENT_YEAR + 1)
    ]


@pytest.mark.asyncio
async def test_distinct_novo_keeps_only_last_10_years(
    session, linked_researcher, production_factory
):
    researcher, program = linked_researcher
    await production_factory(researcher, 'Artigo recente', year=CURRENT_YEAR)
    await production_factory(
        researcher, 'Artigo limite', year=CURRENT_YEAR - 9
    )
    await production_factory(
        researcher, 'Artigo antigo', year=CURRENT_YEAR - 10
    )

    for query_cls in (
        ArticleDistinctNovoCsvDbQuery,
        ProductionDistinctNovoCsvDbQuery,
    ):
        rows = await query_cls(session).execute()
        titles = {
            r['title']
            for r in rows
            if r['graduate_program_id'] == str(program.graduate_program_id)
        }
        assert titles == {'Artigo recente', 'Artigo limite'}, query_cls


@pytest.mark.asyncio
async def test_graduate_program_researcher_json_year_is_current(
    session, linked_researcher
):
    _, program = linked_researcher
    query = GraduateProgramResearcherQuery(session)
    query.params['graduate_program_id'] = program.graduate_program_id
    query.filters_sql.append(
        'AND gpr.graduate_program_id = :graduate_program_id'
    )
    rows = await query.execute()
    assert [r['year'] for r in rows] == [CURRENT_YEAR]
