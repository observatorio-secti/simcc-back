"""Router do construtor de tabelas (`/v2/datasets`).

Contrato em `docs/construtor-de-tabelas.md`. STUB: as implementações
entram na etapa seguinte; as assinaturas e os modelos são o contrato.
"""

from http import HTTPStatus

from fastapi import APIRouter
from fastapi.responses import FileResponse

from simcc.v2.errors import ApiError
from simcc.v2.schemas.dataset import (
    DatasetCatalog,
    DatasetPreview,
    DatasetSpec,
)
from simcc.v2.schemas.envelope import ERROR_RESPONSES, DetailResponse

router = APIRouter(tags=['Dataset v2'])

_NOT_READY = 'Construtor de tabelas ainda não implementado'


@router.get(
    '/datasets/catalog',
    response_model=DetailResponse[DatasetCatalog],
    responses=ERROR_RESPONSES,
    summary='Catálogo de grãos, colunas, filtros e formatos',
)
async def get_dataset_catalog() -> DetailResponse[DatasetCatalog]:
    raise ApiError(HTTPStatus.NOT_IMPLEMENTED, _NOT_READY)


@router.post(
    '/datasets/preview',
    response_model=DetailResponse[DatasetPreview],
    responses=ERROR_RESPONSES,
    summary='Prévia da tabela (até 50 linhas e o total)',
)
async def preview_dataset(
    spec: DatasetSpec,
) -> DetailResponse[DatasetPreview]:
    raise ApiError(HTTPStatus.NOT_IMPLEMENTED, _NOT_READY)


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
