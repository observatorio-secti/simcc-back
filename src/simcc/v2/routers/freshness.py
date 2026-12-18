"""Router de frescor dos dados v2."""

import time

from fastapi import APIRouter

from simcc.core.dependencies import AsyncSession
from simcc.v2.schemas.envelope import DetailResponse, FreshnessData
from simcc.v2.services import freshness_service
from simcc.v2.services.meta import build_meta

router = APIRouter(prefix='/freshness', tags=['Freshness'])


@router.get(
    '',
    response_model=DetailResponse[FreshnessData],
    summary='Frescor dos dados por plataforma',
)
async def get_freshness(
    session: AsyncSession,
) -> DetailResponse[FreshnessData]:
    """Retorna o frescor consolidado das plataformas e do banco."""
    start = time.perf_counter()
    snapshot = await freshness_service.get_freshness_snapshot()
    meta = await build_meta(session, start)
    data = (
        snapshot
        if snapshot is not None
        else FreshnessData(published_at=meta.data_as_of, sources={})
    )
    return DetailResponse(data=data, meta=meta)
