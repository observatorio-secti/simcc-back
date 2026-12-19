"""Escritores de arquivo do construtor de tabelas (xlsx, csv e parquet).

Módulo puro e síncrono: sem banco, sem I/O além do arquivo de saída. O
serviço chama `write_dataset` em threadpool.
"""

import json
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import polars as pl
import xlsxwriter

from simcc.v2.schemas import dataset as dataset_schema
from simcc.v2.schemas.dataset import (
    CatalogColumn,
    CellValue,
    DatasetFormat,
    DatasetSpec,
)

LIST_SEPARATOR = '; '
_FORMULA_REGEX = r'^[=+\-@\t\r]'

_GRAIN_SLUGS = {
    'researcher': 'pesquisadores',
    'graduate_program': 'programas',
    'institution': 'instituicoes',
    'research_group': 'grupos',
    'production': 'producoes',
}

_DTYPES: dict[str, pl.DataType] = {
    'string': pl.Utf8(),
    'integer': pl.Int64(),
    'number': pl.Float64(),
    'list': pl.List(pl.Utf8()),
    'date': pl.Date(),
}

_FIXED_RULES = [
    'Deduplicação pela mesma regra do site: DOI ou título + ano.',
    'Somar linhas repete produções em coautoria.',
    'Listas vêm separadas por "; ".',
    (
        'Qualis: a classificação é a do quadriênio 2021–2025. '
        'O que não está nele usa 2017–2020.'
    ),
    (
        'Coleções: "simcc" são os pesquisadores das instituições parceiras. '
        '"fomento" são os bolsistas fornecidos pela Fapesb.'
    ),
    'O vínculo com programa vem do corpo docente oficial da CAPES.',
    (
        'Células que começam com =, +, - ou @ recebem um apóstrofo '
        'na frente, para não virarem fórmula.'
    ),
    (
        'CSV no Excel: importe a coluna lattes_id como texto. '
        'Aberto direto, o Excel corta os 16 dígitos.'
    ),
]


@dataclass(frozen=True)
class ExportAbout:
    spec: DatasetSpec
    columns: list[CatalogColumn]
    notices: list[str]
    generated_at: datetime
    data_as_of: datetime | None


class TooManyRowsForXlsx(Exception):
    """O conjunto passa do teto de linhas do XLSX."""


def _format_date(value: datetime | None) -> str:
    if value is None:
        return 'não informada'
    return value.strftime('%d/%m/%Y %H:%M')


def build_about_text(about: ExportAbout) -> str:
    """Texto do LEIA-ME e da aba "Sobre"."""
    spec = about.spec
    grain = spec.grain + (f' ({spec.kind})' if spec.kind else '')
    lines = [
        'SIMCC - Tabela exportada',
        '',
        f'Gerada em: {_format_date(about.generated_at)}',
        f'Data dos dados: {_format_date(about.data_as_of)}',
        f'Grão (o que é cada linha): {grain}',
        '',
        'Filtros aplicados:',
    ]
    filters = [
        f'- {key}: {"; ".join(str(v) for v in value)}'
        for key, value in spec.filters.model_dump(mode='json').items()
        if value
    ]
    lines += filters or ['- nenhum']
    start, end = spec.window.year_start, spec.window.year_end
    if start is None and end is None:
        lines.append('Janela de anos: sem janela.')
    else:
        lines.append(f'Janela de anos: {start or "início"} a {end or "hoje"}.')

    lines += ['', 'Colunas:']
    lines += [f'- {c.label}: {c.description}' for c in about.columns]

    if about.notices:
        lines += ['', 'Avisos:']
        lines += [f'- {n}' for n in about.notices]

    lines += ['', 'Regras:']
    lines += [f'- {r}' for r in _FIXED_RULES]
    lines += ['', 'Fonte: SIMCC (Observatório de CT&I da Bahia).']
    return '\n'.join(lines) + '\n'


def human_file_name(about: ExportAbout, fmt: DatasetFormat) -> str:
    """Ex.: `simcc-pesquisadores-2026-12-19.xlsx` (csv vira `.zip`)."""
    slug = _GRAIN_SLUGS[about.spec.grain]
    if about.spec.kind:
        slug += '-' + about.spec.kind.replace('_', '-')
    ext = 'zip' if fmt == 'csv' else fmt
    return f'simcc-{slug}-{about.generated_at:%Y-%m-%d}.{ext}'


def _to_date(value: object) -> date | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _build_frame(
    rows: list[dict[str, CellValue]], columns: list[CatalogColumn]
) -> pl.DataFrame:
    data = {}
    for col in columns:
        values = [row.get(col.key) for row in rows]
        if col.type == 'date':
            values = [_to_date(v) for v in values]
        data[col.key] = values
    schema = {col.key: _DTYPES[col.type] for col in columns}
    return pl.DataFrame(data, schema=schema)


def _flatten_for_sheet(
    df: pl.DataFrame, columns: list[CatalogColumn]
) -> pl.DataFrame:
    """Listas viram texto e textos que parecem fórmula recebem `'`."""
    exprs = []
    for col in columns:
        expr = pl.col(col.key)
        if col.type == 'list':
            expr = expr.list.join(LIST_SEPARATOR)
        if col.type in {'list', 'string'}:
            expr = (
                pl
                .when(expr.str.contains(_FORMULA_REGEX))
                .then(pl.lit("'") + expr)
                .otherwise(expr)
                .alias(col.key)
            )
        exprs.append(expr)
    return df.with_columns(exprs).rename({c.key: c.label for c in columns})


def _write_csv(df: pl.DataFrame, about: ExportAbout, path: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / 'dados.csv'
        df.write_csv(csv_path, separator=';', include_bom=True)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.write(csv_path, 'dados.csv')
            zf.writestr('LEIA-ME.txt', build_about_text(about))


def _write_xlsx(df: pl.DataFrame, about: ExportAbout, path: Path) -> None:
    workbook = xlsxwriter.Workbook(
        str(path),
        {
            'strings_to_numbers': False,
            'strings_to_formulas': False,
            'strings_to_urls': False,
        },
    )
    try:
        df.write_excel(workbook=workbook, worksheet='Dados')
        sheet = workbook.add_worksheet('Sobre')
        for i, line in enumerate(build_about_text(about).splitlines()):
            sheet.write_string(i, 0, line)
        sheet.set_column(0, 0, 100)
    finally:
        workbook.close()


def _write_parquet(df: pl.DataFrame, about: ExportAbout, path: Path) -> None:
    metadata = {
        'simcc.spec': about.spec.model_dump_json(),
        'simcc.generated_at': about.generated_at.isoformat(),
        'simcc.data_as_of': (
            about.data_as_of.isoformat() if about.data_as_of else ''
        ),
        'simcc.columns': json.dumps(
            [
                {
                    'key': c.key,
                    'label': c.label,
                    'description': c.description,
                    'type': c.type,
                }
                for c in about.columns
            ],
            ensure_ascii=False,
        ),
        'simcc.notices': json.dumps(about.notices, ensure_ascii=False),
        'simcc.about': build_about_text(about),
    }
    df.write_parquet(path, compression='zstd', metadata=metadata)


def write_dataset(
    rows: list[dict[str, CellValue]],
    about: ExportAbout,
    fmt: DatasetFormat,
    directory: Path,
    token: str,
) -> Path:
    """Grava `directory/<token>.<ext>` e devolve o caminho."""
    if fmt == 'xlsx' and len(rows) > dataset_schema.XLSX_MAX_ROWS:
        raise TooManyRowsForXlsx(
            f'{len(rows)} linhas passam do teto do XLSX '
            f'({dataset_schema.XLSX_MAX_ROWS}). Use CSV ou Parquet.'
        )
    df = _build_frame(rows, about.columns)
    directory.mkdir(parents=True, exist_ok=True)
    if fmt == 'parquet':
        path = directory / f'{token}.parquet'
        _write_parquet(df, about, path)
        return path
    sheet_df = _flatten_for_sheet(df, about.columns)
    if fmt == 'csv':
        path = directory / f'{token}.zip'
        _write_csv(sheet_df, about, path)
    else:
        path = directory / f'{token}.xlsx'
        _write_xlsx(sheet_df, about, path)
    return path
