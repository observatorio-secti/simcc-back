# ruff: noqa: PLR2004, PLR0913, PLR0917
"""Testes de `include=qualis_counts` em `GET /v2/researcher`."""

import uuid
from http import HTTPStatus

import pytest
from sqlalchemy import text

from simcc.core.db.models.graduate_program import GraduateProgramResearcher


async def _insert_article(
    session,
    *,
    researcher_id: uuid.UUID,
    seq: int,
    title: str,
    year: int,
    doi: str,
    qualis: str | None,
    citations: int = 0,
    mag_id: uuid.UUID,
) -> None:
    prod_id = uuid.uuid4()
    await session.execute(
        text(
            'INSERT INTO bibliographic_production '
            '(id, sequence_code, title, type, year, year_, '
            'researcher_id, doi) '
            "VALUES (:id, :seq, :title, 'ARTICLE', :y, :y_int, :r, :doi)"
        ),
        {
            'id': prod_id,
            'seq': seq,
            'title': title,
            'y': str(year),
            'y_int': year,
            'r': researcher_id,
            'doi': doi,
        },
    )
    await session.execute(
        text(
            'INSERT INTO bibliographic_production_article '
            '(bibliographic_production_id, periodical_magazine_id, qualis) '
            'VALUES (:id, :mag_id, :qualis)'
        ),
        {'id': prod_id, 'mag_id': mag_id, 'qualis': qualis},
    )
    if citations > 0:
        await session.execute(
            text(
                'INSERT INTO openalex_article (article_id, citations_count) '
                'VALUES (:id, :c)'
            ),
            {'id': prod_id, 'c': citations},
        )


@pytest.mark.asyncio
async def test_qualis_counts_omitted_by_default(client, researcher_factory):
    await researcher_factory(name='Sem Include')

    res = client.get('/v2/researcher')

    assert res.status_code == HTTPStatus.OK
    item = res.json()['data'][0]
    assert 'qualis_counts' not in item


@pytest.mark.asyncio
async def test_qualis_counts_by_program_institution_and_year(
    client,
    session,
    researcher_factory,
    institution_factory,
    graduate_program_factory,
    refresh_mvs,
):
    inst = await institution_factory(name='Inst Qualis')
    other_inst = await institution_factory(name='Outra Inst')
    gp = await graduate_program_factory(
        name='PPG Qualis', institution_id=inst.id
    )

    r1 = await researcher_factory(
        name='Docente Alfa', institution_id=inst.id
    )
    r2 = await researcher_factory(
        name='Docente Beta', institution_id=inst.id
    )
    r_out = await researcher_factory(
        name='Docente Fora', institution_id=other_inst.id
    )

    session.add_all([
        GraduateProgramResearcher(
            graduate_program_id=gp.graduate_program_id,
            researcher_id=r1.id,
        ),
        GraduateProgramResearcher(
            graduate_program_id=gp.graduate_program_id,
            researcher_id=r2.id,
        ),
    ])
    mag_id = uuid.uuid4()
    await session.execute(
        text(
            'INSERT INTO periodical_magazine (id, name, issn) '
            "VALUES (:id, 'Revista Teste', '1111-2222')"
        ),
        {'id': mag_id},
    )

    # Artigo em coautoria (r1 + r2) em 2022 com 10 citações -> conta 1x cada
    await _insert_article(
        session,
        researcher_id=r1.id,
        seq=1,
        title='Artigo Coautoria',
        year=2022,
        doi='10.1000/co',
        qualis='A1',
        citations=10,
        mag_id=mag_id,
    )
    await _insert_article(
        session,
        researcher_id=r2.id,
        seq=1,
        title='Artigo Coautoria',
        year=2022,
        doi='10.1000/co',
        qualis='A1',
        citations=10,
        mag_id=mag_id,
    )
    # Artigo de r1 com Qualis SQ e outro com NP e None
    await _insert_article(
        session,
        researcher_id=r1.id,
        seq=2,
        title='Artigo SQ 2021',
        year=2021,
        doi='10.1000/sq',
        qualis='SQ',
        citations=3,
        mag_id=mag_id,
    )
    await _insert_article(
        session,
        researcher_id=r1.id,
        seq=3,
        title='Artigo Null 2023',
        year=2023,
        doi='10.1000/null',
        qualis=None,
        citations=2,
        mag_id=mag_id,
    )
    await _insert_article(
        session,
        researcher_id=r1.id,
        seq=4,
        title='Artigo NP 2018',
        year=2018,
        doi='10.1000/np',
        qualis='NP',
        citations=5,
        mag_id=mag_id,
    )
    # Artigo de r_out não deve entrar no recorte de inst/gp
    await _insert_article(
        session,
        researcher_id=r_out.id,
        seq=1,
        title='Artigo Externo',
        year=2022,
        doi='10.1000/ext',
        qualis='A2',
        citations=99,
        mag_id=mag_id,
    )
    await session.commit()
    await refresh_mvs()

    # 1) Por PPG, sem filtro de ano
    res_gp = client.get(
        f'/v2/researcher?graduate_program_id={gp.graduate_program_id}'
        '&include=qualis_counts'
    )
    assert res_gp.status_code == HTTPStatus.OK, res_gp.text
    by_name = {item['name']: item for item in res_gp.json()['data']}
    assert set(by_name) == {'Docente Alfa', 'Docente Beta'}
    assert by_name['Docente Alfa']['qualis_counts'] == {
        'by_qualis': {'A1': 1, 'not_rated': 2, 'not_applicable': 1},
        'total': 4,
        'citations': 20,
    }
    assert by_name['Docente Beta']['qualis_counts'] == {
        'by_qualis': {'A1': 1},
        'total': 1,
        'citations': 10,
    }

    # 2) Por instituição + janela year_start/year_end (exclui NP de 2018)
    res_inst = client.get(
        f'/v2/researcher?institution_id={inst.id}'
        '&year_start=2021&year_end=2023&include=qualis_counts&per_page=100'
    )
    assert res_inst.status_code == HTTPStatus.OK, res_inst.text
    body_inst = res_inst.json()
    assert body_inst['meta']['cached'] is False
    by_name_inst = {item['name']: item for item in body_inst['data']}
    assert by_name_inst['Docente Alfa']['qualis_counts'] == {
        'by_qualis': {'A1': 1, 'not_rated': 2},
        'total': 3,
        'citations': 15,
    }

    # 3) Segunda chamada vem do cache Redis
    res_cached = client.get(
        f'/v2/researcher?institution_id={inst.id}'
        '&year_start=2021&year_end=2023&include=qualis_counts&per_page=100'
    )
    assert res_cached.status_code == HTTPStatus.OK
    assert res_cached.json()['meta']['cached'] is True
