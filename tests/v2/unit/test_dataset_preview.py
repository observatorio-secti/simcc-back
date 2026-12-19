# ruff: noqa: PLR2004, PLR0913, PLR0917
"""Prévia do construtor de tabelas (`POST /v2/datasets/preview`)."""

from http import HTTPStatus
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.exc import DBAPIError

from simcc.core.db.models.collection import Collection, ResearcherCollection
from simcc.core.db.models.graduate_program import GraduateProgramMember
from simcc.core.db.models.research_group import (
    ResearchGroup,
    ResearchGroupResearcher,
)
from simcc.v2.repositories import dataset_repo
from simcc.v2.schemas.dataset import PREVIEW_ROWS

PREVIEW = '/v2/datasets/preview'
DOI = '10.1000/coautoria'


@pytest_asyncio.fixture
async def world(
    session,
    refresh_mvs,
    researcher_factory,
    institution_factory,
    graduate_program_factory,
    article_factory,
):
    """Programa com dois docentes coautores, um docente sem currículo e
    um terceiro pesquisador fora da coleção `simcc`."""
    inst = await institution_factory(acronym='UNI')
    ana = await researcher_factory(name='Ana', institution_id=inst.id)
    bia = await researcher_factory(name='Bia', institution_id=inst.id)
    out = await researcher_factory(name='Fora')
    program = await graduate_program_factory(
        name='Programa Alfa', institution_id=inst.id, acronym='PA'
    )
    session.add_all([
        GraduateProgramMember(
            graduate_program_id=program.graduate_program_id,
            name=name,
            normalized_name=name.lower(),
            researcher_id=researcher_id,
        )
        for name, researcher_id in (
            ('Ana', ana.id),
            ('Bia', bia.id),
            ('Docente Sem Lattes', None),
        )
    ])
    simcc = Collection(slug='simcc', name='SimCC')
    session.add(simcc)
    await session.flush()
    session.add_all([
        ResearcherCollection(researcher_id=p.id, collection_id=simcc.id)
        for p in (ana, bia)
    ])
    group = ResearchGroup(
        name='Grupo Beta', institution='UNI', first_leader='Ana'
    )
    session.add(group)
    await session.flush()
    session.add(
        ResearchGroupResearcher(
            research_group_id=group.id, researcher_id=ana.id
        )
    )
    await session.commit()

    # Coautoria (mesmo DOI): Ana e Bia; um artigo só da Ana; um só da Bia
    await article_factory(ana, 'Coautoria', year=2023, qualis='A1', doi=DOI)
    await article_factory(bia, 'Coautoria', year=2023, qualis='A1', doi=DOI)
    await article_factory(ana, 'Solo Ana', year=2020, qualis='SQ', doi='a')
    await article_factory(bia, 'Solo Bia', year=2023, qualis='B2', doi='b')
    await article_factory(out, 'Solo Fora', year=2023, qualis='A1', doi='c')
    await refresh_mvs()
    return SimpleNamespace(
        inst=inst, ana=ana, bia=bia, out=out, program=program, group=group
    )


def _post(client, **spec):
    return client.post(PREVIEW, json=spec)


def _rows(response):
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()['data']['rows']


@pytest.mark.asyncio
async def test_researcher_grain_counts_and_window(client, world):
    response = _post(
        client,
        grain='researcher',
        columns=['name', 'articles', 'articles_a1', 'articles_not_rated'],
        window={'year_start': 2021, 'year_end': 2024},
    )

    rows = _rows(response)
    assert rows == [
        {
            'name': 'Ana',
            'articles': 1,
            'articles_a1': 1,
            'articles_not_rated': 0,
        },
        {
            'name': 'Bia',
            'articles': 2,
            'articles_a1': 1,
            'articles_not_rated': 0,
        },
    ]
    data = response.json()['data']
    assert data['total_rows'] == 2
    assert [c['key'] for c in data['columns']] == [
        'name',
        'articles',
        'articles_a1',
        'articles_not_rated',
    ]
    assert data['notices']


@pytest.mark.asyncio
async def test_researcher_grain_without_window_and_sort(client, world):
    response = _post(
        client,
        grain='researcher',
        columns=['name', 'articles', 'articles_not_rated', 'institutions'],
        sort={'key': 'articles_not_rated', 'order': 'desc'},
    )

    rows = _rows(response)
    assert [r['name'] for r in rows] == ['Ana', 'Bia']
    assert rows[0]['articles'] == 2
    assert rows[0]['articles_not_rated'] == 1
    assert rows[0]['institutions'] == ['UNI']


@pytest.mark.asyncio
async def test_researcher_grain_default_sort_is_name(client, world):
    response = _post(
        client,
        grain='researcher',
        columns=['name'],
        sort={'key': 'name', 'order': 'desc'},
    )
    assert [r['name'] for r in _rows(response)] == ['Bia', 'Ana']

    response = _post(client, grain='researcher', columns=['name'])
    assert [r['name'] for r in _rows(response)] == ['Ana', 'Bia']


@pytest.mark.asyncio
async def test_researcher_grain_program_filter_uses_member_table(
    client, world
):
    response = _post(
        client,
        grain='researcher',
        columns=['name', 'graduate_programs'],
        filters={
            'collection': ['simcc', 'fomento'],
            'graduate_program_id': [str(world.program.graduate_program_id)],
        },
    )

    rows = _rows(response)
    assert [r['name'] for r in rows] == ['Ana', 'Bia']
    assert rows[0]['graduate_programs'] == ['Programa Alfa']


@pytest.mark.asyncio
async def test_program_grain_dedups_coauthorship(client, world):
    response = _post(
        client,
        grain='graduate_program',
        columns=['name', 'institution', 'articles', 'articles_a1'],
    )

    rows = _rows(response)
    assert rows == [
        {
            'name': 'Programa Alfa',
            'institution': 'UNI',
            'articles': 3,  # coautoria conta uma vez; Ana + Bia somam 4
            'articles_a1': 1,
        }
    ]


@pytest.mark.asyncio
async def test_program_grain_member_without_resume(client, world):
    response = _post(
        client,
        grain='graduate_program',
        columns=['name', 'members_total', 'members_linked', 'articles'],
        window={'year_start': 2023, 'year_end': 2023},
    )

    rows = _rows(response)
    assert rows[0]['members_total'] == 3
    assert rows[0]['members_linked'] == 2
    assert rows[0]['articles'] == 2


@pytest.mark.asyncio
async def test_program_grain_researcher_filter_drops_unlinked(client, world):
    response = _post(
        client,
        grain='graduate_program',
        columns=['members_total', 'members_linked'],
        filters={'institution_id': [str(world.inst.id)]},
    )

    assert _rows(response) == [{'members_total': 2, 'members_linked': 2}]


@pytest.mark.asyncio
async def test_program_without_production_has_zero_metrics(
    client, world, graduate_program_factory
):
    await graduate_program_factory(name='Programa Vazio')

    response = _post(
        client,
        grain='graduate_program',
        columns=['name', 'members_total', 'articles', 'books'],
        filters={'collection': ['simcc']},
    )

    empty = next(r for r in _rows(response) if r['name'] == 'Programa Vazio')
    assert empty == {
        'name': 'Programa Vazio',
        'members_total': 0,
        'articles': 0,
        'books': 0,
    }


@pytest.mark.asyncio
async def test_institution_and_group_grains(client, world):
    response = _post(
        client,
        grain='institution',
        columns=['acronym', 'members_total', 'articles'],
        filters={'institution_id': [str(world.inst.id)]},
    )
    assert _rows(response) == [
        {'acronym': 'UNI', 'members_total': 2, 'articles': 3}
    ]

    response = _post(
        client,
        grain='research_group',
        columns=['name', 'leaders', 'members_total', 'articles'],
        filters={'research_group_id': [str(world.group.id)]},
    )
    assert _rows(response) == [
        {
            'name': 'Grupo Beta',
            'leaders': ['Ana'],
            'members_total': 1,
            'articles': 2,
        }
    ]


@pytest.mark.asyncio
async def test_production_article_qualis_filter(client, world):
    columns = ['title', 'year', 'qualis', 'authors', 'institutions']
    response = _post(
        client,
        grain='production',
        kind='article',
        columns=columns,
        filters={'qualis': ['A1']},
    )

    rows = _rows(response)
    assert len(rows) == 1
    assert rows[0]['title'] == 'Coautoria'
    assert rows[0]['qualis'] == 'A1'
    assert rows[0]['authors'] == ['Ana', 'Bia']
    assert rows[0]['institutions'] == ['UNI']

    response = _post(
        client,
        grain='production',
        kind='article',
        columns=['title', 'qualis'],
        filters={'qualis': ['SQ']},
    )
    assert [r['title'] for r in _rows(response)] == ['Solo Ana']


@pytest.mark.asyncio
async def test_production_window_sort_and_researcher_filter(client, world):
    response = _post(
        client,
        grain='production',
        kind='article',
        columns=['title', 'year'],
        window={'year_start': 2023},
    )
    rows = _rows(response)
    assert {r['title'] for r in rows} == {'Coautoria', 'Solo Bia'}
    assert response.json()['data']['total_rows'] == 2

    response = _post(
        client,
        grain='production',
        kind='article',
        columns=['title', 'year'],
        filters={'institution_id': [str(world.inst.id)]},
        sort={'key': 'title', 'order': 'desc'},
    )
    assert [r['title'] for r in _rows(response)] == [
        'Solo Bia',
        'Solo Ana',
        'Coautoria',
    ]


@pytest.mark.asyncio
async def test_production_default_order_is_year_desc(client, world):
    response = _post(
        client,
        grain='production',
        kind='article',
        columns=['title', 'year'],
        filters={'institution_id': [str(world.inst.id)]},
    )

    rows = _rows(response)
    assert [r['year'] for r in rows] == [2023, 2023, 2020]
    assert [r['title'] for r in rows[:2]] == ['Coautoria', 'Solo Bia']


@pytest.mark.asyncio
async def test_invalid_column_returns_envelope(client, world):
    response = _post(
        client,
        grain='production',
        kind='book',
        columns=['title', 'qualis', 'xpto'],
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    error = response.json()['error']
    assert error['code'] == 'invalid_column'
    assert [d['input'] for d in error['details']] == ['qualis', 'xpto']
    assert 'isbn' in error['message']


@pytest.mark.asyncio
async def test_invalid_filter_returns_envelope(client, world):
    response = _post(
        client,
        grain='researcher',
        columns=['name'],
        filters={'qualis': ['A1']},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()['error']['code'] == 'invalid_filter'


@pytest.mark.asyncio
async def test_unknown_qualis_stratum_returns_invalid_filter(client, world):
    response = _post(
        client,
        grain='production',
        kind='article',
        columns=['title'],
        filters={'qualis': ['A1', 'Z9']},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    error = response.json()['error']
    assert error['code'] == 'invalid_filter'
    assert error['details'][0]['input'] == ['Z9']


@pytest.mark.asyncio
async def test_malformed_spec_is_validation_error(client):
    response = _post(client, grain='production', columns=['title'])

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()['error']['code'] == 'validation_error'


@pytest.mark.asyncio
async def test_preview_limits_rows_and_is_cached(client, world):
    spec = {'grain': 'researcher', 'columns': ['name']}

    first = client.post(PREVIEW, json=spec).json()
    second = client.post(PREVIEW, json=spec).json()

    assert first['meta']['cached'] is False
    assert second['meta']['cached'] is True
    assert second['data'] == first['data']
    assert len(first['data']['rows']) <= PREVIEW_ROWS


@pytest.mark.asyncio
async def test_statement_timeout_becomes_gateway_timeout(
    client, world, monkeypatch
):
    class Canceled(Exception):
        sqlstate = '57014'

    async def slow(*args, **kwargs):
        raise DBAPIError('SELECT 1', {}, Canceled())

    monkeypatch.setattr(dataset_repo, 'fetch', slow)

    response = _post(client, grain='researcher', columns=['name'])

    assert response.status_code == HTTPStatus.GATEWAY_TIMEOUT
    assert response.json()['error']['code'] == 'query_timeout'
