# ruff: noqa: PLR2004, PLR0913, PLR0917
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

    # Marcas/artigos: "Aprendizado" aparece em 2022 e 2023; um título
    # duplicado entre r1 e r2 deve contar apenas uma vez na MV canônica.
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

    res_gp = client.get(
        f'/v2/metrics/terms?graduate_program_id={gp.graduate_program_id}'
        '&limit=10'
    )
    assert res_gp.status_code == HTTPStatus.OK, res_gp.text
    terms = {t['term']: t['frequency'] for t in res_gp.json()['data']}
    assert terms['aprendizado'] == 2
    assert 'para' not in terms
    assert 'with' not in terms
    assert '2022' not in terms
    assert 'externo' not in terms

    # Filtro por instituição + janela temporal exclui 2020 ("redes")
    res_inst = client.get(
        f'/v2/metrics/terms?institution_id={inst.id}'
        '&year_start=2022&year_end=2023&limit=5'
    )
    assert res_inst.status_code == HTTPStatus.OK
    body_inst = res_inst.json()
    assert body_inst['meta']['cached'] is False
    terms_inst = {t['term']: t['frequency'] for t in body_inst['data']}
    assert 'redes' not in terms_inst
    assert terms_inst['aprendizado'] == 2

    # Segunda chamada vem do cache Redis
    res_cached = client.get(
        f'/v2/metrics/terms?institution_id={inst.id}'
        '&year_start=2022&year_end=2023&limit=5'
    )
    assert res_cached.status_code == HTTPStatus.OK
    assert res_cached.json()['meta']['cached'] is True


@pytest.mark.asyncio
async def test_metrics_terms_validation_errors(client):
    unknown = client.get('/v2/metrics/terms?foo=bar')
    assert unknown.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert unknown.json()['error']['code'] == 'unknown_parameter'

    bad_years = client.get('/v2/metrics/terms?year_start=2025&year_end=2020')
    assert bad_years.status_code == HTTPStatus.UNPROCESSABLE_CONTENT

    bad_limit = client.get(
        f'/v2/metrics/terms?institution_id={uuid.uuid4()}&limit=101'
    )
    assert bad_limit.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
