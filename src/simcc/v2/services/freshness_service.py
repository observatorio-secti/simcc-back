"""Leitura do snapshot de frescor de dados no Redis com cache em memória."""

import logging
import time
from typing import Optional

import redis.asyncio as aioredis
from pydantic import ValidationError
from redis.exceptions import RedisError

from simcc.core.cache import get_redis_client
from simcc.core.dependencies import get_settings
from simcc.v2.schemas.envelope import FreshnessData

logger = logging.getLogger(__name__)

FRESHNESS_REDIS_KEY = 'simcc:v2:freshness'
FRESHNESS_CACHE_TTL_SECONDS = 60.0
UNAVAILABLE_BACKOFF_SECONDS = 30.0


class _FreshnessCache:
    """Cache em memória por processo para o snapshot de frescor."""

    value: Optional[FreshnessData] = None
    expires_at: float = 0.0
    unavailable_until: float = 0.0


def reset_freshness_cache() -> None:
    """Reseta o cache em memória do snapshot de frescor."""
    _FreshnessCache.value = None
    _FreshnessCache.expires_at = 0.0
    _FreshnessCache.unavailable_until = 0.0


def _cache_value(
    value: Optional[FreshnessData], ttl: float, now: float
) -> Optional[FreshnessData]:
    _FreshnessCache.value = value
    _FreshnessCache.expires_at = now + ttl
    return value


def _parse_snapshot(raw: str | bytes) -> Optional[FreshnessData]:
    try:
        return FreshnessData.model_validate_json(raw)
    except (ValidationError, ValueError) as exc:
        logger.warning(
            'Payload inválido em %s: %s', FRESHNESS_REDIS_KEY, exc
        )
        return None


async def get_freshness_snapshot(
    redis_client: Optional[aioredis.Redis] = None,
) -> Optional[FreshnessData]:
    """Retorna o snapshot de frescor do Redis com cache em memória de 60s."""
    now = time.monotonic()
    if now < _FreshnessCache.expires_at:
        return _FreshnessCache.value

    if now < _FreshnessCache.unavailable_until:
        return _FreshnessCache.value

    if redis_client is None:
        settings = get_settings()
        if not settings.REDIS_ENABLED:
            return _cache_value(None, FRESHNESS_CACHE_TTL_SECONDS, now)
        redis_client = get_redis_client(settings.REDIS_URL)

    try:
        raw = await redis_client.get(FRESHNESS_REDIS_KEY)
    except (RedisError, OSError) as exc:
        logger.warning(
            'Falha ao ler %s do Redis: %s', FRESHNESS_REDIS_KEY, exc
        )
        _FreshnessCache.unavailable_until = now + UNAVAILABLE_BACKOFF_SECONDS
        _FreshnessCache.expires_at = now + UNAVAILABLE_BACKOFF_SECONDS
        return _FreshnessCache.value

    snapshot = _parse_snapshot(raw) if raw is not None else None
    if snapshot is not None:
        _FreshnessCache.unavailable_until = 0.0
    return _cache_value(snapshot, FRESHNESS_CACHE_TTL_SECONDS, now)
