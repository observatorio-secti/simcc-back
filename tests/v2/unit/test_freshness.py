# ruff: noqa: PLR2004
"""Testes unitários para o frescor de dados v2."""

import time
from datetime import datetime, timezone
from http import HTTPStatus
from unittest.mock import AsyncMock

import pytest
from redis.exceptions import RedisError
from sqlalchemy import text

from simcc.core.settings import Settings
from simcc.v2.schemas.envelope import FreshnessData, SourceFreshness
from simcc.v2.services import freshness_service, mv_refresh_service
from simcc.v2.services.meta import build_meta

SAMPLE_PAYLOAD = FreshnessData(
    published_at=datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc),
    sources={
        'lattes': SourceFreshness(
            label='Lattes (CNPq)',
            cadence='daily',
            collected_at=datetime(2026, 11, 20, 1, 30, tzinfo=timezone.utc),
            updated_at=datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc),
        ),
        'openalex': SourceFreshness(
            label='OpenAlex',
            cadence='daily',
            collected_at=datetime(2026, 11, 20, 2, 15, tzinfo=timezone.utc),
            updated_at=datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc),
        ),
    },
).model_dump_json()


@pytest.fixture(autouse=True)
def _reset_caches():
    freshness_service.reset_freshness_cache()
    mv_refresh_service.reset_data_as_of_cache()
    yield
    freshness_service.reset_freshness_cache()
    mv_refresh_service.reset_data_as_of_cache()


@pytest.mark.asyncio
async def test_get_freshness_snapshot_uses_memory_cache():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = SAMPLE_PAYLOAD

    first = await freshness_service.get_freshness_snapshot(
        redis_client=mock_redis
    )
    second = await freshness_service.get_freshness_snapshot(
        redis_client=mock_redis
    )

    assert first is not None
    assert first == second
    assert first.published_at == datetime(
        2026, 11, 20, 3, 0, tzinfo=timezone.utc
    )
    assert 'lattes' in first.sources
    mock_redis.get.assert_awaited_once_with(
        freshness_service.FRESHNESS_REDIS_KEY
    )


@pytest.mark.asyncio
async def test_get_freshness_snapshot_redis_error_backoff():
    mock_redis = AsyncMock()
    mock_redis.get.side_effect = RedisError('connection refused')

    first = await freshness_service.get_freshness_snapshot(
        redis_client=mock_redis
    )
    second = await freshness_service.get_freshness_snapshot(
        redis_client=mock_redis
    )

    assert first is None
    assert second is None
    assert mock_redis.get.await_count == 1


@pytest.mark.asyncio
async def test_get_freshness_snapshot_malformed_json_degrades_gracefully():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = '{not-valid-json'

    snapshot = await freshness_service.get_freshness_snapshot(
        redis_client=mock_redis
    )

    assert snapshot is None
    mock_redis.get.assert_awaited_once()


@pytest.mark.asyncio
async def test_build_meta_uses_redis_snapshot_without_sql(
    session, monkeypatch
):
    mock_redis = AsyncMock()
    mock_redis.get.return_value = SAMPLE_PAYLOAD
    monkeypatch.setattr(
        freshness_service,
        'get_settings',
        lambda: Settings(REDIS_ENABLED=True, REDIS_URL='redis://localhost/0'),
    )
    monkeypatch.setattr(
        freshness_service, 'get_redis_client', lambda _url: mock_redis
    )

    get_ts_mock = AsyncMock(side_effect=AssertionError('SQL não esperado'))
    monkeypatch.setattr(
        mv_refresh_service, 'get_last_refresh_timestamp', get_ts_mock
    )

    meta = await build_meta(session, time.perf_counter())

    assert meta.data_as_of == datetime(
        2026, 11, 20, 3, 0, tzinfo=timezone.utc
    )
    assert meta.sources is not None
    assert set(meta.sources) == {'lattes', 'openalex'}
    get_ts_mock.assert_not_called()


@pytest.mark.asyncio
async def test_build_meta_falls_back_to_mv_refresh_metadata(
    session, monkeypatch
):
    await session.execute(
        text(
            'INSERT INTO mv_refresh_metadata (view_name, refreshed_at) '
            "VALUES ('mv_freshness_fallback', '2026-11-19T08:00:00Z') "
            'ON CONFLICT (view_name) DO UPDATE '
            'SET refreshed_at = EXCLUDED.refreshed_at'
        )
    )
    await session.commit()

    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    monkeypatch.setattr(
        freshness_service,
        'get_settings',
        lambda: Settings(REDIS_ENABLED=True, REDIS_URL='redis://localhost/0'),
    )
    monkeypatch.setattr(
        freshness_service, 'get_redis_client', lambda _url: mock_redis
    )

    meta = await build_meta(session, time.perf_counter())

    assert meta.data_as_of is not None
    assert meta.data_as_of.year >= 2026
    assert meta.sources is None


@pytest.mark.asyncio
async def test_get_freshness_endpoint_returns_detail_envelope(
    client, monkeypatch
):
    mock_redis = AsyncMock()
    mock_redis.get.return_value = SAMPLE_PAYLOAD
    monkeypatch.setattr(
        freshness_service,
        'get_settings',
        lambda: Settings(REDIS_ENABLED=True, REDIS_URL='redis://localhost/0'),
    )
    monkeypatch.setattr(
        freshness_service, 'get_redis_client', lambda _url: mock_redis
    )

    response = client.get('/v2/freshness')

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert set(body) == {'data', 'meta'}
    assert body['data']['published_at'] == '2026-11-20T03:00:00Z'
    assert set(body['data']['sources']) == {'lattes', 'openalex'}
    assert body['meta']['data_as_of'] == '2026-11-20T03:00:00Z'
    assert set(body['meta']['sources']) == {'lattes', 'openalex'}


@pytest.mark.asyncio
async def test_existing_v2_endpoint_includes_meta_sources(client, monkeypatch):
    mock_redis = AsyncMock()
    mock_redis.get.return_value = SAMPLE_PAYLOAD
    monkeypatch.setattr(
        freshness_service,
        'get_settings',
        lambda: Settings(REDIS_ENABLED=True, REDIS_URL='redis://localhost/0'),
    )
    monkeypatch.setattr(
        freshness_service, 'get_redis_client', lambda _url: mock_redis
    )

    response = client.get('/v2/institution')

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert set(body['meta']['sources']) == {'lattes', 'openalex'}
