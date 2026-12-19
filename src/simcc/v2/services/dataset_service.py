"""Serviço do construtor de tabelas: validação, catálogo, prévia e leitura.

`fetch_dataset` também alimenta a exportação (etapa seguinte).
Contrato em `docs/construtor-de-tabelas.md`.
"""

from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Optional

from sqlalchemy import distinct, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from simcc.core.db.models.expertise import GreatAreaExpertise
from simcc.core.db.models.production import Foment
from simcc.v2.errors import ApiError
from simcc.v2.repositories import dataset_repo
from simcc.v2.repositories.search_tables import mv_researcher_search
from simcc.v2.schemas.dataset import (
    PREVIEW_ROWS,
    CatalogColumn,
    CatalogOption,
    CellValue,
    DatasetCatalog,
    DatasetColumnRef,
    DatasetPreview,
    DatasetSpec,
)
from simcc.v2.schemas.envelope import ErrorDetail
from simcc.v2.services import dataset_catalog as catalog
from simcc.v2.services.search_cache import SearchCache

PREVIEW_TIMEOUT_MS = 10_000
_QUERY_CANCELED = '57014'


@dataclass
class DatasetRows:
    columns: list[CatalogColumn]
    rows: list[dict[str, CellValue]]
    total_rows: int
    notices: list[str] = field(default_factory=list)


def validate_spec(spec: DatasetSpec) -> list[CatalogColumn]:
    """Valida colunas e filtros contra o catálogo e devolve as colunas
    selecionadas, na ordem. Erros: 422 `invalid_column`/`invalid_filter`."""
    if spec.filters.qualis and not (
        spec.grain == 'production' and spec.kind == 'article'
    ):
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_CONTENT,
            "O filtro 'qualis' só vale no grão 'production' com "
            "kind 'article'.",
            code='invalid_filter',
            details=[
                ErrorDetail(
                    field='filters.qualis',
                    message='Filtro não vale neste grão',
                    type='invalid_filter',
                    input=list(spec.filters.qualis),
                )
            ],
        )
    unknown = sorted(set(spec.filters.qualis) - set(catalog.QUALIS_STRATA))
    if unknown:
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_CONTENT,
            f'Estratos Qualis inválidos: {", ".join(unknown)}. '
            f'Válidos: {", ".join(catalog.QUALIS_STRATA)}.',
            code='invalid_filter',
            details=[
                ErrorDetail(
                    field='filters.qualis',
                    message='Estrato desconhecido',
                    type='invalid_filter',
                    input=unknown,
                )
            ],
        )
    refused = [
        key
        for key in spec.columns
        if key not in catalog.COLUMNS_BY_KEY
        or not catalog.column_allowed(
            catalog.COLUMNS_BY_KEY[key], spec.grain, spec.kind
        )
    ]
    if refused:
        valid = ', '.join(catalog.valid_keys(spec.grain, spec.kind))
        target = spec.grain + (f' ({spec.kind})' if spec.kind else '')
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_CONTENT,
            f"Colunas inválidas para o grão '{target}': "
            f'{", ".join(refused)}. Colunas válidas: {valid}.',
            code='invalid_column',
            details=[
                ErrorDetail(
                    field='columns',
                    message=f"Coluna '{key}' não vale para o grão '{target}'",
                    type='invalid_column',
                    input=key,
                )
                for key in refused
            ],
        )
    return [catalog.COLUMNS_BY_KEY[key] for key in spec.columns]


def _notices(spec: DatasetSpec, columns: list[CatalogColumn]) -> list[str]:
    notices = list(catalog.GRAIN_NOTICES[spec.grain])
    for column in columns:
        if column.notice and column.notice not in notices:
            notices.append(column.notice)
    return notices


async def _options(
    session: AsyncSession,
) -> dict[str, list[CatalogOption]]:
    """Listas fechadas vindas do banco: titulação, grande área, bolsa."""
    r = mv_researcher_search
    great_area = GreatAreaExpertise.__table__
    foment = Foment.__table__
    queries = {
        'graduation': select(distinct(r.c.graduation)).where(
            r.c.graduation.is_not(None)
        ),
        'area': select(great_area.c.name),
        'modality': select(distinct(foment.c.modality_name)).where(
            foment.c.modality_name.is_not(None)
        ),
    }
    options = {}
    for key, query in queries.items():
        values = (await session.execute(query)).scalars().all()
        options[key] = [
            CatalogOption(value=v, label=v) for v in sorted(values)
        ]
    return options


async def get_catalog(session: AsyncSession) -> DatasetCatalog:
    return catalog.build_catalog(await _options(session))


async def fetch_dataset(
    session: AsyncSession,
    spec: DatasetSpec,
    limit: Optional[int],
    timeout_ms: int,
) -> DatasetRows:
    """Executa a spec com `statement_timeout` local. `limit=None` lê tudo."""
    columns = validate_spec(spec)
    await session.execute(
        text(f'SET LOCAL statement_timeout = {int(timeout_ms)}')
    )
    try:
        rows, total = await dataset_repo.fetch(session, spec, columns, limit)
    except DBAPIError as exc:
        if getattr(exc.orig, 'sqlstate', None) != _QUERY_CANCELED:
            raise
        await session.rollback()
        raise ApiError(
            HTTPStatus.GATEWAY_TIMEOUT,
            'A consulta demorou demais. Reduza colunas ou janela de anos, '
            'ou aplique filtros.',
            code='query_timeout',
        ) from exc
    return DatasetRows(
        columns=columns,
        rows=rows,
        total_rows=total,
        notices=_notices(spec, columns),
    )


async def preview(
    session: AsyncSession, cache: SearchCache, spec: DatasetSpec
) -> tuple[DatasetPreview, bool]:
    """Prévia (até `PREVIEW_ROWS` linhas e o total). Devolve também se veio
    do cache."""
    validate_spec(spec)
    key = await cache.build_key(
        'dataset_preview', spec.model_dump(mode='json')
    )
    if key is not None:
        cached = await cache.get(key)
        if cached is not None:
            return DatasetPreview.model_validate(cached), True

    data = await fetch_dataset(session, spec, PREVIEW_ROWS, PREVIEW_TIMEOUT_MS)
    result = DatasetPreview(
        spec=spec,
        columns=[
            DatasetColumnRef(key=c.key, label=c.label, type=c.type)
            for c in data.columns
        ],
        rows=data.rows,
        total_rows=data.total_rows,
        notices=data.notices,
    )
    if key is not None:
        await cache.set(key, result.model_dump(mode='json'))
    return result, False
