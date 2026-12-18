"""Exportação do construtor de tabelas: grava o arquivo e serve o download.

Arquivos ficam em `EXPORTS_DIR/<token>.<ext>` com um `<token>.json` ao lado
(nome legível, formato e data). Vencem após `EXPORTS_TTL_HOURS`.
Contrato em `docs/construtor-de-tabelas.md`.
"""

import json
import re
import secrets
import time
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from simcc.core.settings import Settings
from simcc.v2.errors import ApiError
from simcc.v2.schemas import dataset as dataset_schema
from simcc.v2.schemas.dataset import (
    DatasetExportRequest,
    DatasetExportResult,
    DatasetFormat,
)
from simcc.v2.services import dataset_service, dataset_writers
from simcc.v2.services.dataset_writers import ExportAbout
from simcc.v2.services.mv_refresh_service import get_last_refresh_timestamp

EXPORT_TIMEOUT_MS = 120_000
TOKEN_REGEX = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
EXTENSIONS = ('xlsx', 'zip', 'parquet')
MEDIA_TYPES = {
    'xlsx': (
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    ),
    'zip': 'application/zip',
    'parquet': 'application/vnd.apache.parquet',
}


def purge_expired(directory: Path, ttl_hours: int) -> None:
    """Apaga arquivos (e `.json`) mais velhos que o TTL."""
    if not directory.is_dir():
        return
    limit = time.time() - ttl_hours * 3600
    for path in directory.iterdir():
        try:
            if path.is_file() and path.stat().st_mtime < limit:
                path.unlink()
        except OSError:
            continue


def _too_many_rows() -> ApiError:
    return ApiError(
        HTTPStatus.UNPROCESSABLE_CONTENT,
        f'O XLSX aceita até {dataset_schema.XLSX_MAX_ROWS:,}'.replace(',', '.')
        + ' linhas. Exporte em CSV ou Parquet, ou reduza o conjunto com '
        'filtros e janela de anos.',
        code='too_many_rows_for_xlsx',
    )


async def export(
    session: AsyncSession, request: DatasetExportRequest, settings: Settings
) -> DatasetExportResult:
    fmt = request.format
    dataset_service.validate_spec(request.spec)
    # No XLSX, ler 1 linha além do teto basta para recusar.
    limit = dataset_schema.XLSX_MAX_ROWS + 1 if fmt == 'xlsx' else None
    data = await dataset_service.fetch_dataset(
        session, request.spec, limit, EXPORT_TIMEOUT_MS
    )
    if fmt == 'xlsx' and data.total_rows > dataset_schema.XLSX_MAX_ROWS:
        raise _too_many_rows()

    now = datetime.now().astimezone()
    about = ExportAbout(
        spec=request.spec,
        columns=data.columns,
        notices=data.notices,
        generated_at=now,
        data_as_of=await get_last_refresh_timestamp(session),
    )
    directory = Path(settings.EXPORTS_DIR)
    token = secrets.token_urlsafe(24)
    file_name = dataset_writers.human_file_name(about, fmt)

    def _write() -> Path:
        purge_expired(directory, settings.EXPORTS_TTL_HOURS)
        try:
            path = dataset_writers.write_dataset(
                data.rows, about, fmt, directory, token
            )
        except dataset_writers.TooManyRowsForXlsx as exc:
            raise _too_many_rows() from exc
        (directory / f'{token}.json').write_text(
            json.dumps({
                'file_name': file_name,
                'format': fmt,
                'created_at': now.isoformat(),
            }),
            encoding='utf-8',
        )
        return path

    path = await run_in_threadpool(_write)
    return DatasetExportResult(
        url=f'{settings.exports_base_url}/v2/datasets/exports/{token}',
        file_name=file_name,
        format=fmt,
        rows=len(data.rows),
        size_bytes=path.stat().st_size,
        expires_at=now + timedelta(hours=settings.EXPORTS_TTL_HOURS),
        data_as_of=about.data_as_of,
    )


def _not_found() -> ApiError:
    return ApiError(
        HTTPStatus.NOT_FOUND, 'Exportação não encontrada ou expirada.'
    )


def find_export(
    token: str, settings: Settings
) -> tuple[Path, str, DatasetFormat]:
    """Devolve (arquivo, nome legível, extensão) ou 404."""
    if not TOKEN_REGEX.fullmatch(token):
        raise _not_found()
    directory = Path(settings.EXPORTS_DIR)
    limit = time.time() - settings.EXPORTS_TTL_HOURS * 3600
    for ext in EXTENSIONS:
        path = directory / f'{token}.{ext}'
        try:
            if path.is_file() and path.stat().st_mtime >= limit:
                return path, _read_name(directory, token, ext), ext
        except OSError:
            continue
    raise _not_found()


def _read_name(directory: Path, token: str, ext: str) -> str:
    fallback = f'simcc-tabela.{ext}'
    try:
        meta = json.loads(
            (directory / f'{token}.json').read_text(encoding='utf-8')
        )
        name: Optional[str] = meta.get('file_name')
    except (OSError, ValueError):
        return fallback
    return name or fallback
