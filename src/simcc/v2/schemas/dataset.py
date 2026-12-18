"""Contrato do construtor de tabelas (`/v2/datasets`).

A pessoa escolhe um grão (o que é cada linha), colunas de um catálogo
fechado, filtros e uma janela de anos. A API devolve a prévia e, para
admins (via simcc-admin), gera o arquivo. Não há fórmulas nem SQL livre:
toda chave vem de `services/dataset_catalog.py`.
"""

from datetime import datetime
from typing import Literal, Optional, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from simcc.v2.schemas.base import V2Model
from simcc.v2.schemas.kinds import ProductionKind

DatasetGrain = Literal[
    'researcher',
    'graduate_program',
    'institution',
    'research_group',
    'production',
]
DatasetFormat = Literal['xlsx', 'csv', 'parquet']
DatasetCollection = Literal['simcc', 'fomento']
ColumnRole = Literal['attribute', 'metric']
ColumnType = Literal['string', 'integer', 'number', 'list', 'date']
FilterType = Literal['uuid_list', 'string_list', 'enum_list']

# Valor de uma célula na prévia
CellValue = Union[str, int, float, bool, list[str], None]

MAX_COLUMNS = 60
PREVIEW_ROWS = 50
XLSX_MAX_ROWS = 100_000


# =========================================================================
# Entrada
# =========================================================================


class DatasetWindow(BaseModel):
    """Janela de anos das métricas (e das linhas no grão `production`)."""

    model_config = ConfigDict(extra='forbid')

    year_start: Optional[int] = Field(
        None, ge=1900, le=2100, description='Ano inicial (inclusive)'
    )
    year_end: Optional[int] = Field(
        None, ge=1900, le=2100, description='Ano final (inclusive)'
    )

    @model_validator(mode='after')
    def _check_range(self) -> 'DatasetWindow':
        if (
            self.year_start is not None
            and self.year_end is not None
            and self.year_start > self.year_end
        ):
            raise ValueError('year_start deve ser menor ou igual a year_end')
        return self


class DatasetSort(BaseModel):
    model_config = ConfigDict(extra='forbid')

    key: str = Field(description='Chave de uma coluna selecionada')
    order: Literal['asc', 'desc'] = Field('desc', description='Direção')


class DatasetFilters(BaseModel):
    """Filtros do conjunto. Listas combinam com OU; filtros diferentes, com E.

    Filtros de pesquisador definem quem entra: no grão `researcher`, as
    linhas; nos grãos coletivos, os membros considerados nas métricas; no
    grão `production`, os autores exigidos.
    """

    model_config = ConfigDict(extra='forbid')

    collection: list[DatasetCollection] = Field(
        default_factory=lambda: ['simcc'],
        min_length=1,
        description=(
            '`simcc`: pesquisadores das instituições parceiras. '
            '`fomento`: bolsistas fornecidos pela Fapesb'
        ),
    )
    institution_id: list[UUID] = Field(
        default_factory=list, description='Instituições de vínculo'
    )
    graduate_program_id: list[UUID] = Field(
        default_factory=list,
        description=(
            'Programas de pós-graduação (corpo docente oficial CAPES, '
            '`graduate_program_member`)'
        ),
    )
    research_group_id: list[UUID] = Field(
        default_factory=list, description='Grupos de pesquisa'
    )
    city_code: list[str] = Field(
        default_factory=list, description='Códigos IBGE dos municípios'
    )
    identity_territory: list[str] = Field(
        default_factory=list,
        description='Territórios de identidade (código SEI ou nome)',
    )
    graduation: list[str] = Field(
        default_factory=list, description='Maior titulação'
    )
    area: list[str] = Field(
        default_factory=list, description='Grandes áreas do conhecimento'
    )
    modality: list[str] = Field(
        default_factory=list, description='Modalidades de bolsa de fomento'
    )
    qualis: list[str] = Field(
        default_factory=list,
        description=(
            'Estratos Qualis (só no grão `production` com `kind=article`; '
            "'SQ' = sem Qualis)"
        ),
    )


class DatasetSpec(BaseModel):
    """O que exportar. Serializável na URL do front e no bloco da Maria."""

    model_config = ConfigDict(extra='forbid')

    grain: DatasetGrain = Field(description='O que é cada linha')
    kind: Optional[ProductionKind] = Field(
        None,
        description='Tipo de produção (obrigatório no grão `production`)',
    )
    columns: list[str] = Field(
        min_length=1,
        max_length=MAX_COLUMNS,
        description='Chaves de colunas do catálogo, na ordem do arquivo',
    )
    filters: DatasetFilters = Field(default_factory=DatasetFilters)
    window: DatasetWindow = Field(default_factory=DatasetWindow)
    sort: Optional[DatasetSort] = None

    @model_validator(mode='after')
    def _check(self) -> 'DatasetSpec':
        if self.grain == 'production' and self.kind is None:
            raise ValueError('kind é obrigatório no grão production')
        if self.grain != 'production' and self.kind is not None:
            raise ValueError('kind só vale no grão production')
        if len(set(self.columns)) != len(self.columns):
            raise ValueError('columns tem chaves repetidas')
        if self.sort is not None and self.sort.key not in self.columns:
            raise ValueError('sort.key precisa estar em columns')
        return self


class DatasetExportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    spec: DatasetSpec
    format: DatasetFormat


# =========================================================================
# Catálogo
# =========================================================================


class CatalogOption(V2Model):
    value: str = Field(description='Valor aceito')
    label: str = Field(description='Rótulo')
    description: Optional[str] = Field(None, description='Explicação')


class CatalogGrain(V2Model):
    key: DatasetGrain = Field(description='Chave do grão')
    label: str = Field(description='Rótulo')
    description: str = Field(description='O que é cada linha')
    notices: list[str] = Field(
        default_factory=list,
        description='Avisos (deduplicação, coautoria, listas)',
    )
    kinds: list[ProductionKind] = Field(
        default_factory=list,
        description='Tipos aceitos (só no grão `production`)',
    )


class CatalogColumn(V2Model):
    key: str = Field(description='Chave estável da coluna')
    label: str = Field(description='Rótulo (cabeçalho do arquivo)')
    description: str = Field(description='Definição da coluna')
    group: str = Field(description='Grupo para exibição')
    role: ColumnRole = Field(description='Atributo ou métrica')
    type: ColumnType = Field(description='Tipo do valor')
    grains: list[DatasetGrain] = Field(description='Grãos que aceitam')
    kinds: list[ProductionKind] = Field(
        default_factory=list,
        description='No grão `production`, tipos que aceitam (vazio = todos)',
    )
    notice: Optional[str] = Field(None, description='Aviso específico')


class CatalogFilter(V2Model):
    key: str = Field(description='Campo em `DatasetFilters`')
    label: str = Field(description='Rótulo')
    description: str = Field(description='Explicação')
    type: FilterType = Field(description='Formato do valor')
    options: list[CatalogOption] = Field(
        default_factory=list,
        description='Valores aceitos, quando a lista é fechada',
    )


class CatalogFormat(V2Model):
    key: DatasetFormat = Field(description='Formato')
    label: str = Field(description='Rótulo')
    description: str = Field(description='Quando usar')
    max_rows: Optional[int] = Field(None, description='Teto de linhas')


class DatasetCatalog(V2Model):
    grains: list[CatalogGrain]
    columns: list[CatalogColumn]
    filters: list[CatalogFilter]
    formats: list[CatalogFormat]
    collections: list[CatalogOption]
    max_columns: int = Field(MAX_COLUMNS, description='Máximo de colunas')
    preview_rows: int = Field(PREVIEW_ROWS, description='Linhas da prévia')


# =========================================================================
# Prévia e exportação
# =========================================================================


class DatasetColumnRef(V2Model):
    key: str
    label: str
    type: ColumnType


class DatasetPreview(V2Model):
    spec: DatasetSpec
    columns: list[DatasetColumnRef]
    rows: list[dict[str, CellValue]] = Field(
        description=f'Até {PREVIEW_ROWS} linhas, com as chaves de `columns`'
    )
    total_rows: int = Field(description='Total de linhas do arquivo')
    notices: list[str] = Field(
        default_factory=list, description='Avisos do grão e das colunas'
    )


class DatasetExportResult(V2Model):
    url: str = Field(description='Link público de download (válido por 24 h)')
    file_name: str = Field(description='Nome do arquivo')
    format: DatasetFormat
    rows: int = Field(description='Linhas exportadas')
    size_bytes: int = Field(description='Tamanho do arquivo')
    expires_at: datetime = Field(description='Fim da validade do link')
    data_as_of: Optional[datetime] = Field(
        None, description='Último refresh das visões materializadas'
    )
