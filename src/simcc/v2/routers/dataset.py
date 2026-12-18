"""Router do construtor de tabelas (`/v2/datasets`).

Contrato em `docs/construtor-de-tabelas.md`. O download é STUB: entra na
etapa de exportação.
"""

import time
from http import HTTPStatus

from fastapi import APIRouter
from fastapi.responses import FileResponse

from simcc.core.dependencies import AsyncSession
from simcc.v2.dependencies import SearchCacheDep
from simcc.v2.errors import ApiError
from simcc.v2.schemas.dataset import (
    DatasetCatalog,
    DatasetPreview,
    DatasetSpec,
)
from simcc.v2.schemas.envelope import ERROR_RESPONSES, DetailResponse
from simcc.v2.services import dataset_service
from simcc.v2.services.meta import build_meta

router = APIRouter(tags=['Dataset v2'])

_NOT_READY = 'Construtor de tabelas ainda não implementado'


@router.get(
    '/datasets/catalog',
    response_model=DetailResponse[DatasetCatalog],
    responses=ERROR_RESPONSES,
    summary='Catálogo de grãos, colunas, filtros e formatos',
)
async def get_dataset_catalog(
    session: AsyncSession,
) -> DetailResponse[DatasetCatalog]:
    """Grãos, colunas, filtros, formatos e coleções aceitos."""
    start = time.perf_counter()
    return DetailResponse[DatasetCatalog](
        data=await dataset_service.get_catalog(session),
        meta=await build_meta(session, start),
    )


@router.post(
    '/datasets/preview',
    response_model=DetailResponse[DatasetPreview],
    responses=ERROR_RESPONSES,
    summary='Prévia da tabela (até 50 linhas e o total)',
)
async def preview_dataset(
    session: AsyncSession, cache: SearchCacheDep, spec: DatasetSpec
) -> DetailResponse[DatasetPreview]:
    """Prévia com até 50 linhas e o total. Timeout de 10 s."""
    start = time.perf_counter()
    data, cached = await dataset_service.preview(session, cache, spec)
    return DetailResponse[DatasetPreview](
        data=data, meta=await build_meta(session, start, cached=cached)
    )


@router.get(
    '/datasets/exports/{token}',
    response_class=FileResponse,
    responses={
        200: {'description': 'Arquivo exportado (attachment)'},
        **ERROR_RESPONSES,
    },
    summary='Download de uma exportação (válido por 24 h)',
)
async def download_dataset_export(token: str) -> FileResponse:
    raise ApiError(HTTPStatus.NOT_IMPLEMENTED, _NOT_READY)
