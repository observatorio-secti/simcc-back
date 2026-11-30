# ruff: noqa: PLR2004, PLR0913, PLR0914, PLR0917
"""Testes de `GET /v2/metrics/terms` (nuvem de palavras por escopo)."""

import uuid
from http import HTTPStatus

import pytest
from sqlalchemy import text

from simcc.core.db.models.graduate_program import GraduateProgramResearcher


@pytest.mark.asyncio
async def test_metrics_terms_by_scope_stopwords_and_cache(
    client,
    session,
    researcher_factory,
    institution_factory,
    graduate_program_factory,
    refresh_mvs,
):
    inst = await institution_factory(name='Inst Termos')
    other_inst = await institution_factory(name='Outra Inst Termos')
    gp = await graduate_program_factory(
        name='PPG Termos', institution_id=inst.id
    )

    r1 = await researcher_factory(
        name='Autor Termos 1', institution_id=inst.id
    )
    r2 = await researcher_factory(
        name='Autor Termos 2', institution_id=inst.id
    )
    r_out = await researcher_factory(
        name='Autor Externo', institution_id=other_inst.id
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

    # Marcas e artigos: testa source_type=article, label acentuado,
    # stopwords acadêmicas e agrupamento singular/plural.
    mag_id = uuid.uuid4()
    await session.execute(
        text(
            'INSERT INTO periodical_magazine (id, name, issn) '
            "VALUES (:id, 'Revista Termos', '9999-8888')"
        ),
        {'id': mag_id},
    )
    for seq, (rid, title, year) in enumerate((
        (r1.id, 'Educação em redes de aprendizado 2022', 2022),
        (r2.id, 'Educação em redes de aprendizado 2022', 2022),
        (r1.id, 'Análise de estudo sobre rede neural e educação', 2023),
        (r2.id, 'Relato de pesquisa e proposta em educacao', 2023),
    )):
        prod_id = uuid.uuid4()
        await session.execute(
            text(
                'INSERT INTO bibliographic_production '
                '(id, sequence_code, title, type, year, year_, '
                'researcher_id, doi) '
                "VALUES (:id, :s, :t, 'ARTICLE', :y, :yi, :r, :doi)"
            ),
            {
                'id': prod_id,
                's': seq,
                't': title,
                'y': str(year),
                'yi': year,
                'r': rid,
                'doi': f'10.2000/{title[:12]}-{year}',
            },
        )
        await session.execute(
            text(
                'INSERT INTO bibliographic_production_article '
                '(bibliographic_production_id, periodical_magazine_id, '
                "qualis) VALUES (:id, :mag, 'A1')"
            ),
            {'id': prod_id, 'mag': mag_id},
        )

    for seq, (rid, title, year) in enumerate((
        (r1.id, 'Aprendizado de máquina para saúde 2022', 2022),
        (r2.id, 'Aprendizado de máquina para saúde 2022', 2022),
        (r1.id, 'Aprendizado profundo em imagens médicas', 2023),
        (r2.id, 'Redes complexas and learning with data', 2020),
        (r_out.id, 'Externo isolado irrelevante', 2022),
    )):
        await session.execute(
            text(
                'INSERT INTO brand (researcher_id, sequence_code, title, '
                'year) VALUES (:r, :s, :t, :y)'
            ),
            {'r': rid, 's': seq, 't': title, 'y': year},
        )
    await session.commit()
    await refresh_mvs()

    # 1) source_type=article conta apenas artigos, com label acentuado,
    # sem stopwords acadêmicas e com singular/plural (rede + redes -> rede)
    res_art = client.get(
        f'/v2/metrics/terms?graduate_program_id={gp.graduate_program_id}'
        '&source_type=article&limit=10'
    )
    assert res_art.status_code == HTTPStatus.OK, res_art.text
    by_term_art = {t['term']: t for t in res_art.json()['data']}
    assert by_term_art['educacao'] == {
        'term': 'educacao',
        'label': 'educação',
        'frequency': 3,
    }
    assert by_term_art['rede']['frequency'] == 2
    assert 'redes' not in by_term_art
    assert 'maquina' not in by_term_art
    for stop in ('analise', 'estudo', 'relato', 'pesquisa', 'proposta'):
        assert stop not in by_term_art

    # 2) Sem source_type agrega artigos + marcas (todas as MVs)
    res_gp = client.get(
        f'/v2/metrics/terms?graduate_program_id={gp.graduate_program_id}'
        '&limit=10'
    )
    assert res_gp.status_code == HTTPStatus.OK, res_gp.text
    terms = {t['term']: t['frequency'] for t in res_gp.json()['data']}
    assert terms['aprendizado'] == 3
    assert 'para' not in terms
    assert 'with' not in terms
    assert '2022' not in terms
    assert 'externo' not in terms

    # 3) Filtro por instituição + janela temporal exclui 2020 ("complexas")
    res_inst = client.get(
        f'/v2/metrics/terms?institution_id={inst.id}'
        '&year_start=2022&year_end=2023&limit=10'
    )
    assert res_inst.status_code == HTTPStatus.OK
    body_inst = res_inst.json()
    assert body_inst['meta']['cached'] is False
    terms_inst = {t['term']: t['frequency'] for t in body_inst['data']}
    assert 'complexas' not in terms_inst
    assert terms_inst['aprendizado'] == 3

    # 4) Segunda chamada vem do cache Redis
    res_cached = client.get(
        f'/v2/metrics/terms?institution_id={inst.id}'
        '&year_start=2022&year_end=2023&limit=10'
    )
    assert res_cached.status_code == HTTPStatus.OK
    assert res_cached.json()['meta']['cached'] is True


@pytest.mark.asyncio
async def test_metrics_terms_validation_errors(client):
    no_scope = client.get('/v2/metrics/terms')
    assert no_scope.status_code == HTTPStatus.UNPROCESSABLE_CONTENT

    unknown = client.get(
        f'/v2/metrics/terms?institution_id={uuid.uuid4()}&foo=bar'
    )
    assert unknown.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert unknown.json()['error']['code'] == 'unknown_parameter'

    bad_years = client.get(
        f'/v2/metrics/terms?institution_id={uuid.uuid4()}'
        '&year_start=2025&year_end=2020'
    )
    assert bad_years.status_code == HTTPStatus.UNPROCESSABLE_CONTENT

    bad_limit = client.get(
        f'/v2/metrics/terms?institution_id={uuid.uuid4()}&limit=101'
    )
    assert bad_limit.status_code == HTTPStatus.UNPROCESSABLE_CONTENT

    bad_source = client.get(
        f'/v2/metrics/terms?institution_id={uuid.uuid4()}&source_type=poem'
    )
    assert bad_source.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
