"""Router do construtor de tabelas (`/v2/datasets`).

Contrato em `docs/construtor-de-tabelas.md`.
"""

import time

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from simcc.core.dependencies import AsyncSession, get_settings
from simcc.core.security import require_internal_api_key
from simcc.core.settings import Settings
from simcc.v2.dependencies import SearchCacheDep
from simcc.v2.schemas.dataset import (
    DatasetCatalog,
    DatasetExportRequest,
    DatasetExportResult,
    DatasetPreview,
    DatasetSpec,
)
from simcc.v2.schemas.envelope import ERROR_RESPONSES, DetailResponse
from simcc.v2.services import dataset_export_service, dataset_service
from simcc.v2.services.meta import build_meta

router = APIRouter(tags=['Dataset v2'])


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
async def download_dataset_export(
    token: str, settings: Settings = Depends(get_settings)
) -> FileResponse:
    path, file_name, ext = dataset_export_service.find_export(token, settings)
    return FileResponse(
        path,
        media_type=dataset_export_service.MEDIA_TYPES[ext],
        filename=file_name,
        content_disposition_type='attachment',
    )


@router.post(
    '/internal/datasets/exports',
    response_model=DatasetExportResult,
    include_in_schema=False,
    dependencies=[Depends(require_internal_api_key)],
)
async def create_dataset_export(
    session: AsyncSession,
    request: DatasetExportRequest,
    settings: Settings = Depends(get_settings),
) -> DatasetExportResult:
    return await dataset_export_service.export(session, request, settings)
