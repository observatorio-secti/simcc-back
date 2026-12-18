# ruff: noqa: PLR2004, PLR0913, PLR0917
"""Exportação do construtor de tabelas (interna e download)."""

import json
import os
import time
from http import HTTPStatus
from urllib.parse import urlparse

import pytest
import pytest_asyncio

from simcc import app
from simcc.core.db.models.collection import (
    Collection,
    ResearcherCollection,
)
from simcc.core.settings import Settings, get_settings
from simcc.v2.schemas import dataset as dataset_schema
from simcc.v2.services import dataset_export_service

EXPORT = '/v2/internal/datasets/exports'
KEY = 'segredo'
HEADERS = {'X-Internal-API-Key': KEY}
SPEC = {
    'grain': 'researcher',
    'columns': ['name', 'articles'],
}
EXTENSIONS = {'xlsx': 'xlsx', 'csv': 'zip', 'parquet': 'parquet'}


def _settings(tmp_path, key=KEY) -> Settings:
    return Settings(
        DATABASE_URL='postgresql+asyncpg://x:x@localhost/x',
        INTERNAL_API_KEY=key,
        EXPORTS_DIR=str(tmp_path / 'exports'),
        EXPORTS_BASE_URL='http://exports.test/api/',
        EXPORTS_TTL_HOURS=24,
    )


@pytest.fixture
def exports_dir(tmp_path):
    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path)
    return tmp_path / 'exports'


@pytest_asyncio.fixture
async def world(session, refresh_mvs, researcher_factory, article_factory):
    ana = await researcher_factory(name='Ana')
    bia = await researcher_factory(name='Bia')
    simcc = Collection(slug='simcc', name='SimCC')
    session.add(simcc)
    await session.flush()
    session.add_all([
        ResearcherCollection(researcher_id=p.id, collection_id=simcc.id)
        for p in (ana, bia)
    ])
    await session.commit()
    await article_factory(ana, 'Um', year=2023, qualis='A1', doi='a')
    await article_factory(bia, 'Dois', year=2023, qualis='B2', doi='b')
    await refresh_mvs()


def _export(client, fmt='csv', spec=SPEC, headers=HEADERS):
    return client.post(
        EXPORT, json={'spec': spec, 'format': fmt}, headers=headers
    )


def _token(url: str) -> str:
    return urlparse(url).path.rsplit('/', 1)[-1]


def test_export_without_key_is_401(client, exports_dir):
    response = client.post(EXPORT, json={'spec': SPEC, 'format': 'csv'})
    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_export_with_wrong_key_is_401(client, exports_dir):
    response = _export(client, headers={'X-Internal-API-Key': 'outra'})
    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_export_key_not_configured_is_503(client, tmp_path):
    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path, None)
    response = _export(client)
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE


def test_export_is_not_in_openapi(client):
    paths = client.get('/v2/openapi.json').json()['paths']
    assert not any('internal' in p for p in paths)
    assert '/datasets/exports/{token}' in paths


@pytest.mark.asyncio
@pytest.mark.parametrize('fmt', ['xlsx', 'csv', 'parquet'])
async def test_export_ok(client, exports_dir, world, fmt):
    response = _export(client, fmt)

    assert response.status_code == HTTPStatus.OK, response.text
    data = response.json()
    token = _token(data['url'])
    path = exports_dir / f'{token}.{EXTENSIONS[fmt]}'
    assert path.is_file()
    assert (
        data['url'] == f'http://exports.test/api/v2/datasets/exports/{token}'
    )
    assert data['format'] == fmt
    assert data['rows'] == 2
    assert data['size_bytes'] == path.stat().st_size
    assert data['file_name'].startswith('simcc-pesquisadores-')
    assert data['file_name'].endswith(f'.{EXTENSIONS[fmt]}')
    assert data['expires_at']


@pytest.mark.asyncio
async def test_export_xlsx_above_cap_is_422(
    client, exports_dir, world, monkeypatch
):
    monkeypatch.setattr(dataset_schema, 'XLSX_MAX_ROWS', 1)

    response = _export(client, 'xlsx')

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    error = response.json()['error']
    assert error['code'] == 'too_many_rows_for_xlsx'
    assert 'CSV' in error['message']
    assert not list(exports_dir.glob('*')) if exports_dir.exists() else True


@pytest.mark.asyncio
async def test_export_invalid_spec_is_422(client, exports_dir, world):
    spec = {'grain': 'researcher', 'columns': ['nao_existe']}

    response = _export(client, 'csv', spec)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()['error']['code'] == 'invalid_column'


@pytest.mark.asyncio
async def test_download_ok(client, exports_dir, world):
    result = _export(client, 'parquet').json()
    token = _token(result['url'])

    response = client.get(f'/v2/datasets/exports/{token}')

    assert response.status_code == HTTPStatus.OK
    disposition = response.headers['content-disposition']
    assert disposition.startswith('attachment')
    assert result['file_name'] in disposition
    assert response.content == (exports_dir / f'{token}.parquet').read_bytes()


@pytest.mark.asyncio
async def test_download_expired_is_404(client, exports_dir, world):
    token = _token(_export(client, 'csv').json()['url'])
    path = exports_dir / f'{token}.zip'
    old = time.time() - 25 * 3600
    os.utime(path, (old, old))

    response = client.get(f'/v2/datasets/exports/{token}')

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json()['error']['code'] == 'not_found'


@pytest.mark.parametrize(
    'token',
    ['curto', '..%2F..%2Fetc%2Fpasswd', 'a' * 16 + '.zip', 'a' * 65, 'x' * 24],
)
def test_download_invalid_or_unknown_token_is_404(client, exports_dir, token):
    response = client.get(f'/v2/datasets/exports/{token}')
    assert response.status_code == HTTPStatus.NOT_FOUND


def test_purge_removes_expired_files_and_sidecars(tmp_path):
    old = time.time() - 25 * 3600
    for name in ('velho.zip', 'velho.json'):
        path = tmp_path / name
        path.write_text('x')
        os.utime(path, (old, old))
    (tmp_path / 'novo.zip').write_text('x')
    (tmp_path / 'novo.json').write_text(json.dumps({}))

    dataset_export_service.purge_expired(tmp_path, 24)

    assert sorted(p.name for p in tmp_path.iterdir()) == [
        'novo.json',
        'novo.zip',
    ]


@pytest.mark.asyncio
async def test_export_purges_expired_before_writing(
    client, exports_dir, world
):
    exports_dir.mkdir(parents=True)
    stale = exports_dir / 'velho.zip'
    stale.write_text('x')
    old = time.time() - 25 * 3600
    os.utime(stale, (old, old))

    assert _export(client, 'csv').status_code == HTTPStatus.OK
    assert not stale.exists()
