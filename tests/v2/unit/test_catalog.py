# ruff: noqa: PLR2004
from http import HTTPStatus

import pytest

from simcc.core import utils
from simcc.core.db.models.graduate_program import (
    GraduateProgramInstitution,
    GraduateProgramMember,
)
from simcc.core.db.models.miscellaneous import Labs
from simcc.core.db.models.production import Foment
from simcc.core.db.models.research_group import ResearchGroup
from simcc.core.settings import Settings, get_settings


@pytest.mark.asyncio
async def test_list_institutions_pagination(client, institution_factory):
    inst1 = await institution_factory(
        name='Universidade Federal da Bahia', acronym='UFBA'
    )
    inst2 = await institution_factory(
        name='Universidade Estadual de Feira de Santana', acronym='UEFS'
    )

    response = client.get('/v2/institution?page=1&per_page=10')
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert 'data' in body
    assert 'pagination' in body
    assert body['pagination']['total_items'] >= 2

    ids = [item['id'] for item in body['data']]
    assert str(inst1.id) in ids
    assert str(inst2.id) in ids


@pytest.mark.asyncio
async def test_search_institutions_by_query(client, institution_factory):
    await institution_factory(
        name='Instituto Tecnológico de Aeronáutica', acronym='ITA'
    )
    await institution_factory(
        name='Universidade Estadual de Campinas', acronym='UNICAMP'
    )

    # Busca por sigla
    res_acronym = client.get('/v2/institution?q=ITA')
    assert res_acronym.status_code == HTTPStatus.OK
    body = res_acronym.json()
    assert len(body['data']) == 1
    assert body['data'][0]['acronym'] == 'ITA'

    # Busca por nome
    res_name = client.get('/v2/institution?q=Campinas')
    assert res_name.status_code == HTTPStatus.OK
    body_name = res_name.json()
    assert len(body_name['data']) == 1
    assert body_name['data'][0]['acronym'] == 'UNICAMP'


@pytest.mark.asyncio
async def test_list_graduate_programs_pagination(
    client, graduate_program_factory
):
    gp1 = await graduate_program_factory(
        name='Programa de Pós-Graduação em Ciência da Computação',
        acronym='PGCOMP',
    )
    gp2 = await graduate_program_factory(
        name='Programa de Pós-Graduação em Mecatrônica',
        acronym='PPMEC',
    )

    response = client.get('/v2/graduate-program?page=1&per_page=10')
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert 'data' in body
    assert 'pagination' in body
    assert body['pagination']['total_items'] >= 2

    ids = [item['id'] for item in body['data']]
    assert str(gp1.graduate_program_id) in ids
    assert str(gp2.graduate_program_id) in ids


@pytest.mark.asyncio
async def test_search_graduate_programs_by_query(
    client, graduate_program_factory
):
    await graduate_program_factory(
        name='Mestrado em Engenharia Elétrica', acronym='MEEL'
    )
    await graduate_program_factory(
        name='Doutorado em Biotecnologia', acronym='DBIOT'
    )

    res_acronym = client.get('/v2/graduate-program?q=MEEL')
    assert res_acronym.status_code == HTTPStatus.OK
    body = res_acronym.json()
    assert len(body['data']) == 1
    assert body['data'][0]['acronym'] == 'MEEL'

    res_name = client.get('/v2/graduate-program?q=Biotecnologia')
    assert res_name.status_code == HTTPStatus.OK
    body_name = res_name.json()
    assert len(body_name['data']) == 1
    assert body_name['data'][0]['acronym'] == 'DBIOT'


@pytest.mark.asyncio
async def test_list_institutions_returns_institution_ref(
    client, institution_factory, institution_storage
):
    institution_storage('CIMG')
    with_images = await institution_factory(
        name='Catalogo Com Imagem', acronym='CIMG'
    )
    await institution_factory(
        name='Catalogo Sem Imagem',
        acronym='ISI',
        image='https://example.com/isi.png',
    )

    body = client.get('/v2/institution?q=Catalogo').json()
    items = {item['acronym']: item for item in body['data']}

    base_url = get_settings().storage_base_url
    assert items['CIMG'] == {
        'id': str(with_images.id),
        'name': 'Catalogo Com Imagem',
        'acronym': 'CIMG',
        'image': f'{base_url}/storage/institutions/picture/CIMG.png',
        'cover': f'{base_url}/storage/institutions/covers/CIMG.jpg',
    }
    # Sem arquivo em disco, o logo cai para a coluna `institution.image`
    assert items['ISI']['image'] == 'https://example.com/isi.png'
    assert items['ISI']['cover'] is None


@pytest.mark.asyncio
async def test_list_institutions_excludes_without_acronym(
    client, institution_factory
):
    with_acronym = await institution_factory(
        name='Filtro Acronimo Com Sigla', acronym='FACS'
    )
    await institution_factory(name='Filtro Acronimo Sem Sigla', acronym=None)
    await institution_factory(name='Filtro Acronimo Vazio', acronym='   ')

    response = client.get(
        '/v2/institution?q=Filtro%20Acronimo&page=1&per_page=20'
        '&sort_by=name&sort_order=asc'
    )
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body['pagination']['total_items'] == 1
    assert [item['id'] for item in body['data']] == [str(with_acronym.id)]


@pytest.mark.asyncio
async def test_institution_urls_use_configured_public_base(
    client, institution_factory, institution_storage, monkeypatch
):
    institution_storage('UFRB')
    inst = await institution_factory(name='UFRB', acronym='UFRB')

    # Fallback para URL quando STORAGE_URL não está definida
    dev_settings = Settings(
        DATABASE_URL='postgresql+psycopg://u:p@localhost/db',
        URL='http://localhost:8088/',
        STORAGE_URL=None,
    )
    monkeypatch.setattr(utils, 'get_settings', lambda: dev_settings)
    utils.get_institution_logo_url.cache_clear()
    utils.get_institution_cover_url.cache_clear()

    detail_dev = client.get(f'/v2/institution/{inst.id}').json()['data']
    assert detail_dev['image'] == (
        'http://localhost:8088/storage/institutions/picture/UFRB.png'
    )
    assert detail_dev['cover'] == (
        'http://localhost:8088/storage/institutions/covers/UFRB.jpg'
    )

    # Sobrescrita via STORAGE_URL (CDN/S3 em produção)
    prod_settings = Settings(
        DATABASE_URL='postgresql+psycopg://u:p@localhost/db',
        URL='https://api.observatorio.example/',
        STORAGE_URL='https://cdn.observatorio.example/',
    )
    monkeypatch.setattr(utils, 'get_settings', lambda: prod_settings)
    utils.get_institution_logo_url.cache_clear()
    utils.get_institution_cover_url.cache_clear()

    list_prod = client.get('/v2/institution?q=UFRB').json()['data']
    assert list_prod[0]['image'] == (
        'https://cdn.observatorio.example/storage/institutions/picture/UFRB.png'
    )
    assert list_prod[0]['cover'] == (
        'https://cdn.observatorio.example/storage/institutions/covers/UFRB.jpg'
    )


@pytest.mark.asyncio
async def test_graduate_program_facets_including_city(
    client, graduate_program_factory
):
    await graduate_program_factory(
        name='Programa A',
        acronym='PPA',
        area='Ciência da Computação',
        modality='Acadêmico',
        type='Mestrado/Doutorado',
        rating='5',
        state='BA',
        city='Salvador',
    )
    await graduate_program_factory(
        name='Programa B',
        acronym='PPB',
        area='Engenharia Elétrica',
        modality='Profissional',
        type='Mestrado Profissional',
        rating='4',
        state='BA',
        city='Feira de Santana',
    )
    await graduate_program_factory(
        name='Programa Sem Tipo',
        acronym='PPST',
        area='Física',
        modality='Acadêmico',
        type='',
        rating='3',
        state='BA',
        city='Ilhéus',
    )

    response = client.get(
        '/v2/graduate-program'
        '?page=1&per_page=20&sort_by=name&sort_order=asc'
        '&facets=institution&facets=area&facets=modality&facets=type'
        '&facets=rating&facets=state&facets=city'
    )
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    by_acronym = {item['acronym']: item for item in body['data']}
    assert by_acronym['PPA']['type'] == 'Mestrado/Doutorado'
    assert by_acronym['PPB']['type'] == 'Mestrado Profissional'

    facets = body['facets']
    assert set(facets) == {
        'institution',
        'area',
        'modality',
        'type',
        'rating',
        'state',
        'city',
    }
    assert facets['institution']['param'] == 'institution_id'
    assert facets['type']['param'] == 'type'
    type_values = {item['value'] for item in facets['type']['items']}
    assert {'Mestrado/Doutorado', 'Mestrado Profissional'} <= type_values
    assert '' not in type_values
    assert facets['city']['param'] == 'city'
    city_values = {item['value'] for item in facets['city']['items']}
    assert {'Salvador', 'Feira de Santana'} <= city_values

    # Filtro por type + faceta disjuntiva de type
    filtered_type = client.get(
        '/v2/graduate-program?type=Mestrado%20Profissional&facets=type'
    )
    assert filtered_type.status_code == HTTPStatus.OK
    filtered_type_body = filtered_type.json()
    assert filtered_type_body['filters_applied']['type'] == [
        'Mestrado Profissional'
    ]
    assert [item['acronym'] for item in filtered_type_body['data']] == ['PPB']
    assert {
        item['value'] for item in filtered_type_body['facets']['type']['items']
    } >= {'Mestrado/Doutorado', 'Mestrado Profissional'}

    # Faceta disjuntiva: filtrar por city ainda retorna todas as cidades
    filtered = client.get('/v2/graduate-program?city=Salvador&facets=city')
    assert filtered.status_code == HTTPStatus.OK
    filtered_body = filtered.json()
    assert len(filtered_body['data']) == 1
    assert filtered_body['data'][0]['city'] == 'Salvador'
    filtered_cities = {
        item['value'] for item in filtered_body['facets']['city']['items']
    }
    assert {'Salvador', 'Feira de Santana'} <= filtered_cities


@pytest.mark.asyncio
async def test_institution_detail_scholarships_groups_and_labs(
    client,
    session,
    institution_factory,
    researcher_factory,
    researcher_institution_factory,
):
    inst = await institution_factory(
        name='Universidade Completa', acronym='UCOM'
    )
    other_inst = await institution_factory(
        name='Outra Universidade', acronym='OUTR'
    )

    r1 = await researcher_factory(name='Pesquisadora PQ1A')
    r2 = await researcher_factory(name='Pesquisador PQ2')
    r3 = await researcher_factory(name='Pesquisador Sem Bolsa')
    r_other = await researcher_factory(name='Pesquisador Externo')

    await researcher_institution_factory(
        researcher_id=r1.id, institution_id=inst.id
    )
    await researcher_institution_factory(
        researcher_id=r2.id, institution_id=inst.id
    )
    await researcher_institution_factory(
        researcher_id=r3.id, institution_id=inst.id
    )
    await researcher_institution_factory(
        researcher_id=r_other.id, institution_id=other_inst.id
    )

    session.add_all([
        # r1 tem duas bolsas em modalidades diferentes -> 1 bolsista único
        Foment(
            researcher_id=r1.id,
            sequence_code=1,
            modality_name='Produtividade em Pesquisa',
            category_level_code='1A',
        ),
        Foment(
            researcher_id=r1.id,
            sequence_code=2,
            modality_name='Desenvolvimento Tecnológico',
            category_level_code='2',
        ),
        Foment(
            researcher_id=r2.id,
            sequence_code=1,
            modality_name='Produtividade em Pesquisa',
            category_level_code='2',
        ),
        # Bolsa de outra instituição não deve entrar
        Foment(
            researcher_id=r_other.id,
            sequence_code=1,
            modality_name='Produtividade em Pesquisa',
            category_level_code='1A',
        ),
        # Grupos: 1º líder, 2º líder, ambos na inst (dedup), e outro fora
        ResearchGroup(
            name='Grupo A',
            institution='UCOM',
            first_leader_id=r1.id,
        ),
        ResearchGroup(
            name='Grupo B',
            institution='UCOM',
            first_leader_id=r_other.id,
            second_leader_id=r2.id,
        ),
        ResearchGroup(
            name='Grupo C',
            institution='UCOM',
            first_leader_id=r1.id,
            second_leader_id=r3.id,
        ),
        ResearchGroup(
            name='Grupo Externo',
            institution='OUTR',
            first_leader_id=r_other.id,
        ),
        # Laboratórios (com pesquisador, sem pesquisador, e via pesquisador)
        Labs(
            hashed_id='lab-1',
            type='Pesquisa',
            name='Lab 1',
            researcher_id=r1.id,
            institution_id=inst.id,
        ),
        Labs(
            hashed_id='lab-2',
            type='Ensino',
            name='Lab 2',
            researcher_id=None,
            institution_id=inst.id,
        ),
        Labs(
            hashed_id='lab-3',
            type='Extensão',
            name='Lab 3',
            researcher_id=r2.id,
            institution_id=None,
        ),
        Labs(
            hashed_id='lab-other',
            type='Pesquisa',
            name='Lab Externo',
            researcher_id=r_other.id,
            institution_id=other_inst.id,
        ),
    ])
    await session.commit()

    response = client.get(f'/v2/institution/{inst.id}')
    assert response.status_code == HTTPStatus.OK
    data = response.json()['data']

    assert data['counts'] == {
        'researchers': 3,
        'graduate_programs': 0,
        'scholarship_holders': 2,
        'research_groups': 3,
        'labs': 3,
    }
    assert data['scholarships'] == [
        {
            'modality': 'Desenvolvimento Tecnológico',
            'category_level': '2',
            'researchers': 1,
        },
        {
            'modality': 'Produtividade em Pesquisa',
            'category_level': '1A',
            'researchers': 1,
        },
        {
            'modality': 'Produtividade em Pesquisa',
            'category_level': '2',
            'researchers': 1,
        },
    ]


@pytest.mark.asyncio
async def test_list_graduate_programs_includes_institution_ref(
    client, institution_factory, graduate_program_factory
):
    inst = await institution_factory(
        name='Universidade Federal da Bahia',
        acronym='UFBA',
        image='https://example.com/ufba.png',
    )
    gp = await graduate_program_factory(
        name='Programa Com Instituição',
        acronym='PCI',
        institution_id=inst.id,
    )

    response = client.get('/v2/graduate-program?page=1&per_page=20')
    assert response.status_code == HTTPStatus.OK
    by_id = {item['id']: item for item in response.json()['data']}

    item = by_id[str(gp.graduate_program_id)]
    assert item['institution_id'] == str(inst.id)
    assert item['institution'] == {
        'id': str(inst.id),
        'name': 'Universidade Federal da Bahia',
        'acronym': 'UFBA',
        'image': item['institution']['image'],
        'cover': item['institution']['cover'],
    }
    assert item['institution']['image'] is not None


@pytest.mark.asyncio
async def test_graduate_program_associative_institutions_and_filters(
    client, session, institution_factory, graduate_program_factory
):
    ufba = await institution_factory(
        name='Universidade Federal da Bahia', acronym='UFBA'
    )
    uneb = await institution_factory(
        name='Universidade do Estado da Bahia', acronym='UNEB'
    )
    other = await institution_factory(
        name='Universidade Estadual de Santa Cruz', acronym='UESC'
    )
    gp = await graduate_program_factory(
        name='Difusão do Conhecimento',
        acronym='DMMDC',
        institution_id=ufba.id,
        is_associative=True,
    )
    session.add_all([
        GraduateProgramInstitution(
            graduate_program_id=gp.graduate_program_id,
            institution_id=ufba.id,
            ies_code='4354',
            name='UNIVERSIDADE FEDERAL DA BAHIA',
            acronym='UFBA',
            is_headquarters=True,
            email='dmmdc@ufba.br',
            phone='(71) 32837287',
            site='http://ufba.br',
        ),
        GraduateProgramInstitution(
            graduate_program_id=gp.graduate_program_id,
            institution_id=uneb.id,
            ies_code='3870',
            name='UNIVERSIDADE DO ESTADO DA BAHIA',
            acronym='UNEB',
            is_headquarters=False,
            email='dmmdc@ufba.br',
            phone='(71) 36345370',
            site='http://uneb.br',
        ),
        GraduateProgramInstitution(
            graduate_program_id=gp.graduate_program_id,
            institution_id=None,
            ies_code='5227',
            name='LABORATÓRIO NACIONAL DE COMPUTAÇÃO CIENTÍFICA',
            acronym='LNCC',
            is_headquarters=False,
            email='dmmdc@ufba.br',
            phone='(24) 22336024',
            site='http://lncc.br',
        ),
    ])
    await session.commit()

    # Filtro por associada (UNEB) retorna o programa cuja sede é UFBA
    res_uneb = client.get(
        f'/v2/graduate-program?institution_id={uneb.id}&facets=institution'
    )
    assert res_uneb.status_code == HTTPStatus.OK
    body_uneb = res_uneb.json()
    assert len(body_uneb['data']) == 1
    item = body_uneb['data'][0]
    assert item['is_associative'] is True
    assert item['headquarters']['acronym'] == 'UFBA'
    assert item['headquarters']['is_partner'] is True
    assert item['headquarters']['email'] is None  # omitido na listagem
    assert [p['acronym'] for p in item['partner_institutions']] == [
        'LNCC',
        'UNEB',
    ]
    assert item['partner_institutions'][0]['is_partner'] is False
    assert item['partner_institutions'][0]['id'] is None

    # Faceta de instituição inclui UFBA e UNEB (e não UESC)
    facet_ids = {
        f['value'] for f in body_uneb['facets']['institution']['items']
    }
    assert {str(ufba.id), str(uneb.id)} <= facet_ids
    assert str(other.id) not in facet_ids

    # Contagem de programas na página da instituição inclui associada
    uneb_detail = client.get(f'/v2/institution/{uneb.id}').json()['data']
    assert uneb_detail['counts']['graduate_programs'] == 1

    # Detalhe do programa inclui contatos por instituição associada
    detail_resp = client.get(
        f'/v2/graduate-program/{gp.graduate_program_id}'
    )
    detail = detail_resp.json()['data']
    assert detail['headquarters']['phone'] == '(71) 32837287'
    partners_by_acronym = {
        p['acronym']: p for p in detail['partner_institutions']
    }
    assert partners_by_acronym['UNEB']['site'] == 'http://uneb.br'
    assert partners_by_acronym['LNCC']['phone'] == '(24) 22336024'


@pytest.mark.asyncio
async def test_graduate_program_researchers_includes_unlinked_and_counts(
    client,
    session,
    graduate_program_factory,
    researcher_factory,
):
    gp = await graduate_program_factory(
        name='Programa Híbrido', acronym='PHIB'
    )
    r_linked = await researcher_factory(
        name='Docente Indexado', graduation='Doutorado'
    )
    session.add_all([
        GraduateProgramMember(
            graduate_program_id=gp.graduate_program_id,
            name='Docente Indexado',
            normalized_name='DOCENTEINDEXADO',
            researcher_id=r_linked.id,
            category='PERMANENTE',
            ies_acronym='UFBA',
        ),
        GraduateProgramMember(
            graduate_program_id=gp.graduate_program_id,
            name='Docente Externo LNCC',
            normalized_name='DOCENTEEXTERNOLNCC',
            researcher_id=None,
            category='COLABORADOR',
            ies_acronym='LNCC',
        ),
    ])
    await session.commit()

    # Contagem no detalhe e na listagem reflete o total CAPES e os indexados
    detail_resp = client.get(
        f'/v2/graduate-program/{gp.graduate_program_id}'
    )
    detail = detail_resp.json()['data']
    assert detail['counts']['researchers'] == 2
    assert detail['counts']['researchers_linked'] == 1

    # Endpoint dedicado lista ambos por padrão (indexados primeiro)
    res_all = client.get(
        f'/v2/graduate-program/{gp.graduate_program_id}/researchers'
    )
    assert res_all.status_code == HTTPStatus.OK
    body_all = res_all.json()
    assert body_all['counts'] == {'total': 2, 'linked': 1, 'unlinked': 1}
    assert len(body_all['data']) == 2
    assert body_all['data'][0]['is_linked'] is True
    assert body_all['data'][0]['researcher']['id'] == str(r_linked.id)
    assert body_all['data'][1]['is_linked'] is False
    assert body_all['data'][1]['researcher'] is None
    assert body_all['data'][1]['ies_acronym'] == 'LNCC'

    # Switch only_linked=true filtra apenas indexados
    res_linked = client.get(
        f'/v2/graduate-program/{gp.graduate_program_id}/researchers'
        '?only_linked=true'
    )
    assert res_linked.status_code == HTTPStatus.OK
    body_linked = res_linked.json()
    assert body_linked['counts'] == {'total': 2, 'linked': 1, 'unlinked': 1}
    assert [d['name'] for d in body_linked['data']] == ['Docente Indexado']

    # Busca textual q
    res_q = client.get(
        f'/v2/graduate-program/{gp.graduate_program_id}/researchers?q=LNCC'
    )
    assert [d['name'] for d in res_q.json()['data']] == [
        'Docente Externo LNCC'
    ]
