# ruff: noqa: PLR0913, PLR0917, PLR2004
from http import HTTPStatus

import pytest

from simcc.core.db.models.production import Foment, ResearchProject
from simcc.core.db.models.researcher import ResearcherAddress
from simcc.v1.queries.institution_query import (
    InstitutionFrequencyQuery,
    InstitutionQuery,
)
from simcc.v1.queries.powerBi_query import (
    ArticleQualisYearInstitutionQuery,
    ArticleQualisYearQuery,
    FatFomentQuery,
    FatSimccBibliographicProductionQuery,
    ProductionYearDistinctQuery,
    ProductionYearQuery,
)
from simcc.v1.repositories.production_repo import list_bibliographic_production
from simcc.v1.repositories.researcher_repo import (
    list_institution_data_by_researcher_ids,
)
from simcc.v1.schemas import DefaultFilters
from tests.factories.production import next_sequence_code


@pytest.mark.asyncio
async def test_v2_canonical_mvs_filter_and_facet_via_researcher_institution(
    client,
    session,
    institution_factory,
    researcher_factory,
    researcher_institution_factory,
    article_factory,
    production_factory,
    refresh_mvs,
):
    lattes_inst = await institution_factory(
        name='Lattes Antiga', acronym='LATTES'
    )
    fiocruz = await institution_factory(
        name='Instituto Goncalo Moniz', acronym='FIOCRUZ-IGM'
    )
    ufba = await institution_factory(
        name='Universidade Federal da Bahia', acronym='UFBA'
    )

    # Pesquisador com institution_id legado apontando para outra instituição,
    # mas vinculado oficialmente a FIOCRUZ-IGM e UFBA em
    # researcher_institution.
    researcher = await researcher_factory(
        name='Pesquisador Fiocruz',
        institution_id=None,
    )
    researcher.institution_id = lattes_inst.id
    session.add(researcher)
    await session.commit()

    await researcher_institution_factory(
        researcher_id=researcher.id, institution_id=fiocruz.id
    )
    await researcher_institution_factory(
        researcher_id=researcher.id, institution_id=ufba.id
    )

    await article_factory(researcher, 'Artigo Fiocruz 2020', year=2020)
    await production_factory(
        researcher, 'Software Fiocruz', type_='SOFTWARE', year=2021
    )
    session.add(
        ResearchProject(
            researcher_id=researcher.id,
            project_name='Projeto Fiocruz',
            start_year=2022,
            sequence_code=next_sequence_code(),
        )
    )
    await session.commit()
    await refresh_mvs()

    res_art = client.get(
        f'/v2/production/article?institution_id={fiocruz.id}'
        '&year_start=2016&facets=institution'
    )
    assert res_art.status_code == HTTPStatus.OK
    body = res_art.json()
    assert body['pagination']['total_items'] == 1
    assert body['data'][0]['title'] == 'Artigo Fiocruz 2020'
    facet_ids = {
        item['value'] for item in body['facets']['institution']['items']
    }
    assert str(fiocruz.id) in facet_ids
    assert str(ufba.id) in facet_ids
    assert str(lattes_inst.id) not in facet_ids

    # Coluna legada (Lattes) não deve contaminar institution_ids da MV.
    res_legacy = client.get(
        f'/v2/production/article?institution_id={lattes_inst.id}'
    )
    assert res_legacy.status_code == HTTPStatus.OK
    assert res_legacy.json()['pagination']['total_items'] == 0

    res_sw = client.get(f'/v2/production/software?institution_id={fiocruz.id}')
    assert res_sw.status_code == HTTPStatus.OK
    assert res_sw.json()['pagination']['total_items'] == 1

    res_proj = client.get(
        f'/v2/production/research-project?institution_id={fiocruz.id}'
    )
    assert res_proj.status_code == HTTPStatus.OK
    assert res_proj.json()['pagination']['total_items'] == 1


@pytest.mark.asyncio
async def test_v1_institution_common_and_repo_use_researcher_institution(
    session,
    institution_factory,
    researcher_factory,
    researcher_institution_factory,
    city_factory,
    article_factory,
):
    fiocruz = await institution_factory(
        name='Instituto Goncalo Moniz', acronym='FIOCRUZ'
    )
    ufba = await institution_factory(name='UFBA', acronym='UFBA')
    salvador = await city_factory(name='Salvador')

    researcher = await researcher_factory(name='Pesquisador v1')
    await researcher_institution_factory(
        researcher_id=researcher.id,
        institution_id=fiocruz.id,
        workload=40,
        identity_territory='Metropolitano de Salvador',
        city_id=salvador.id,
    )
    await researcher_institution_factory(
        researcher_id=researcher.id,
        institution_id=ufba.id,
        workload=20,
    )
    await article_factory(
        researcher, 'Estudo sobre dengue na Bahia', year=2022
    )
    session.add(
        Foment(
            researcher_id=researcher.id,
            modality_code='PQ',
            modality_name='Produtividade',
            sequence_code=next_sequence_code(),
        )
    )
    await session.commit()

    inst_rows = await InstitutionQuery(session, fiocruz.id).execute()
    assert len(inst_rows) == 1
    assert inst_rows[0]['count_r'] == 1
    assert inst_rows[0]['count_foment'] == 1
    assert researcher.lattes_id in inst_rows[0]['researchers']

    freq_rows = await InstitutionFrequencyQuery(
        session, 'dengue', None, 'ARTICLE'
    ).execute()
    assert {(r['institution'], r['qtd']) for r in freq_rows} == {
        ('Instituto Goncalo Moniz', 1),
        ('UFBA', 1),
    }

    filters = DefaultFilters(
        institution_id=str(fiocruz.id),
        institution='Instituto Goncalo Moniz;UFBA',
    )
    prods = await list_bibliographic_production(session, filters, qualis=None)
    assert len(prods) == 1
    assert prods[0]['title'] == 'Estudo sobre dengue na Bahia'

    link_rows = await list_institution_data_by_researcher_ids(
        session, [researcher.id]
    )
    assert len(link_rows) == 1
    assert link_rows[0]['workload'] is not None


@pytest.mark.asyncio
async def test_powerbi_queries_return_single_institution_from_ri(
    session,
    institution_factory,
    researcher_factory,
    researcher_institution_factory,
    article_factory,
):
    inst_a = await institution_factory(name='Inst A', acronym='INSTA')
    inst_b = await institution_factory(name='Inst B', acronym='INSTB')
    expected_first = min(inst_a, inst_b, key=lambda i: str(i.id))

    researcher = await researcher_factory(name='Pesquisador PBI')
    await researcher_institution_factory(
        researcher_id=researcher.id, institution_id=inst_a.id
    )
    await researcher_institution_factory(
        researcher_id=researcher.id, institution_id=inst_b.id
    )

    await article_factory(researcher, 'Artigo PBI', year=2023)
    session.add(
        ResearcherAddress(
            researcher_id=researcher.id,
            city='Salvador',
        )
    )
    session.add(
        Foment(
            researcher_id=researcher.id,
            modality_code='PQ',
            modality_name='Produtividade',
            sequence_code=next_sequence_code(),
        )
    )
    await session.commit()

    foment_rows = await FatFomentQuery(session).execute()
    assert len(foment_rows) == 1
    assert foment_rows[0]['institution_id'] == str(expected_first.id)

    bib_rows = await FatSimccBibliographicProductionQuery(session).execute()
    assert len(bib_rows) == 1
    assert bib_rows[0]['institution_id'] == str(expected_first.id)

    qualis_rows = await ArticleQualisYearQuery(session).execute()
    assert len(qualis_rows) == 1
    assert qualis_rows[0]['institution'] == expected_first.name

    distinct_rows = await ProductionYearDistinctQuery(session).execute()
    assert len(distinct_rows) == 1
    assert distinct_rows[0]['institution'] == expected_first.acronym

    year_rows = await ProductionYearQuery(session).execute()
    assert len(year_rows) == 1
    assert year_rows[0]['institution'] == expected_first.name

    qualis_inst_rows = await ArticleQualisYearInstitutionQuery(
        session
    ).execute()
    assert len(qualis_inst_rows) == 1
    assert qualis_inst_rows[0]['institution'] == expected_first.acronym
