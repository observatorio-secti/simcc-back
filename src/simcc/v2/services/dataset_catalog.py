"""Catálogo fechado do construtor de tabelas (`/v2/datasets`).

Registro de grãos, colunas, filtros, formatos e coleções. Toda chave aceita
numa `DatasetSpec` vem daqui. Contrato em `docs/construtor-de-tabelas.md`.
"""

from typing import Optional, get_args

from simcc.v2.schemas.dataset import (
    XLSX_MAX_ROWS,
    CatalogColumn,
    CatalogFilter,
    CatalogFormat,
    CatalogGrain,
    CatalogOption,
    ColumnRole,
    ColumnType,
    DatasetCatalog,
    DatasetGrain,
)
from simcc.v2.schemas.kinds import ProductionKind

KINDS: list[ProductionKind] = list(get_args(ProductionKind))
COLLECTIVE: list[DatasetGrain] = [
    'graduate_program',
    'institution',
    'research_group',
]
ALL_GRAINS: list[DatasetGrain] = [
    'researcher',
    *COLLECTIVE,
    'production',
]
QUALIS_STRATA = ['A1', 'A2', 'A3', 'A4', 'B1', 'B2', 'B3', 'B4', 'C', 'SQ']

QUALIS_NOTICE = (
    'Qualis do quadriênio 2021–2025; o que não está nele usa 2017–2020.'
)
COAUTHORSHIP_COLLECTIVE = (
    'Cada produção conta uma vez por linha, pela mesma regra do site '
    '(DOI ou título + ano). Somar linhas repete produções em coautoria '
    'entre programas, instituições ou grupos.'
)
LIST_NOTICE = 'Listas na célula vêm separadas por `; `.'

GRAIN_NOTICES: dict[str, list[str]] = {
    'researcher': [
        'Somar a coluna de vários pesquisadores repete produções em '
        'coautoria.',
        LIST_NOTICE,
    ],
    'graduate_program': [
        COAUTHORSHIP_COLLECTIVE,
        'Corpo docente oficial CAPES. Docentes sem currículo no SimCC '
        'contam em `members_total`, não nas métricas.',
        LIST_NOTICE,
    ],
    'institution': [COAUTHORSHIP_COLLECTIVE, LIST_NOTICE],
    'research_group': [COAUTHORSHIP_COLLECTIVE, LIST_NOTICE],
    'production': [
        'Só aparecem autores com currículo na plataforma.',
        LIST_NOTICE,
    ],
}


def _col(  # noqa: PLR0913, PLR0917
    key: str,
    label: str,
    description: str,
    group: str,
    type_: ColumnType,
    grains: list[DatasetGrain],
    *,
    kinds: Optional[list[ProductionKind]] = None,
    notice: Optional[str] = None,
    role: ColumnRole = 'attribute',
) -> CatalogColumn:
    return CatalogColumn(
        key=key,
        label=label,
        description=description,
        group=group,
        role=role,
        type=type_,
        grains=grains,
        kinds=kinds or [],
        notice=notice,
    )


R: list[DatasetGrain] = ['researcher']
P: list[DatasetGrain] = ['graduate_program']
I: list[DatasetGrain] = ['institution']  # noqa: E741
G: list[DatasetGrain] = ['research_group']
X: list[DatasetGrain] = ['production']

_ATTRIBUTES = [
    _col(
        'name',
        'Nome',
        'Nome da linha',
        'Identificação',
        'string',
        [*R, *P, *I, *G],
    ),
    _col('acronym', 'Sigla', 'Sigla', 'Identificação', 'string', [*P, *I]),
    _col(
        'lattes_id',
        'ID Lattes',
        'Identificador do currículo Lattes',
        'Identificação',
        'string',
        R,
        notice='Sempre texto (16 dígitos).',
    ),
    _col(
        'orcid', 'ORCID', 'Identificador ORCID', 'Identificação', 'string', R
    ),
    _col(
        'graduation',
        'Maior titulação',
        'Maior titulação do pesquisador',
        'Perfil',
        'string',
        R,
    ),
    _col(
        'classification',
        'Classificação',
        'Classificação do pesquisador',
        'Perfil',
        'string',
        R,
    ),
    _col(
        'institutions',
        'Instituições',
        'Siglas das instituições',
        'Vínculos',
        'list',
        [*R, *X],
    ),
    _col(
        'graduate_programs',
        'Programas de pós-graduação',
        'Programas de pós-graduação (corpo docente CAPES no grão pesquisador)',
        'Vínculos',
        'list',
        [*R, *X],
    ),
    _col(
        'research_groups',
        'Grupos de pesquisa',
        'Grupos de pesquisa de que participa',
        'Vínculos',
        'list',
        R,
    ),
    _col(
        'city',
        'Cidade',
        'Cidades dos vínculos institucionais',
        'Território',
        'string',
        R,
    ),
    _col(
        'identity_territories',
        'Territórios de identidade',
        'Territórios de identidade dos vínculos',
        'Território',
        'list',
        R,
    ),
    _col(
        'collections',
        'Coleções',
        'Coleções do pesquisador (`simcc`, `fomento`)',
        'Vínculos',
        'list',
        R,
    ),
    _col(
        'lattes_updated_at',
        'Atualização do Lattes',
        'Data da última atualização do currículo Lattes',
        'Perfil',
        'date',
        R,
    ),
    _col(
        'institution',
        'Instituição (sede)',
        'Instituição sede',
        'Vínculos',
        'string',
        [*P, *G],
    ),
    _col('area', 'Área', 'Área de conhecimento', 'Perfil', 'string', [*P, *G]),
    _col(
        'modality',
        'Modalidade',
        'Modalidade do programa',
        'Perfil',
        'string',
        P,
    ),
    _col(
        'rating',
        'Conceito CAPES',
        'Conceito do programa na CAPES',
        'Perfil',
        'string',
        P,
    ),
    _col(
        'code',
        'Código CAPES',
        'Código do programa na CAPES',
        'Perfil',
        'string',
        P,
    ),
    _col(
        'members_total',
        'Membros',
        'Quantidade de membros (no programa, o corpo docente CAPES)',
        'Membros',
        'integer',
        [*P, *I, *G],
        role='metric',
    ),
    _col(
        'members_linked',
        'Membros com currículo no SimCC',
        'Membros do corpo docente com currículo na plataforma',
        'Membros',
        'integer',
        P,
        role='metric',
    ),
    _col('leaders', 'Líderes', 'Líderes do grupo', 'Perfil', 'list', G),
    _col('title', 'Título', 'Título da produção', 'Produção', 'string', X),
    _col('year', 'Ano', 'Ano da produção', 'Produção', 'integer', X),
    _col(
        'doi',
        'DOI',
        'DOI da produção',
        'Produção',
        'string',
        X,
        kinds=['article', 'book', 'book_chapter'],
    ),
    _col(
        'authors',
        'Autores no SimCC',
        'Autores com currículo na plataforma',
        'Produção',
        'list',
        X,
        notice='Só autores com currículo na plataforma.',
    ),
    _col(
        'qualis',
        'Qualis',
        'Estrato Qualis do periódico',
        'Produção',
        'string',
        X,
        kinds=['article'],
        notice=QUALIS_NOTICE,
    ),
    _col(
        'magazine',
        'Periódico',
        'Nome do periódico',
        'Produção',
        'string',
        X,
        kinds=['article'],
    ),
    _col(
        'issn',
        'ISSN',
        'ISSN do periódico',
        'Produção',
        'string',
        X,
        kinds=['article'],
    ),
    _col(
        'jcr',
        'JCR',
        'Fator de impacto JCR',
        'Produção',
        'string',
        X,
        kinds=['article'],
    ),
    _col(
        'isbn',
        'ISBN',
        'ISBN',
        'Produção',
        'string',
        X,
        kinds=['book', 'book_chapter', 'event_work'],
    ),
    _col(
        'publisher',
        'Editora',
        'Editora',
        'Produção',
        'string',
        X,
        kinds=['book', 'book_chapter'],
    ),
    _col(
        'book_title',
        'Livro',
        'Título do livro do capítulo',
        'Produção',
        'string',
        X,
        kinds=['book_chapter'],
    ),
    _col(
        'patent_code',
        'Código da patente',
        'Código da patente',
        'Produção',
        'string',
        X,
        kinds=['patent'],
    ),
    _col(
        'category',
        'Categoria',
        'Categoria da patente',
        'Produção',
        'string',
        X,
        kinds=['patent'],
    ),
    _col(
        'deposit_date',
        'Depósito',
        'Data de depósito',
        'Produção',
        'date',
        X,
        kinds=['patent'],
    ),
    _col(
        'grant_date',
        'Concessão',
        'Data de concessão',
        'Produção',
        'date',
        X,
        kinds=['patent'],
    ),
    _col(
        'platform',
        'Plataforma',
        'Plataforma do software',
        'Produção',
        'string',
        X,
        kinds=['software'],
    ),
    _col(
        'event_name',
        'Evento',
        'Nome do evento',
        'Produção',
        'string',
        X,
        kinds=['event', 'event_work'],
    ),
    _col(
        'participation',
        'Forma de participação',
        'Forma de participação no evento',
        'Produção',
        'string',
        X,
        kinds=['event'],
    ),
    _col(
        'nature',
        'Natureza',
        'Natureza da produção',
        'Produção',
        'string',
        X,
        kinds=[
            'event',
            'guidance',
            'brand',
            'magazine_text',
            'event_work',
            'research_project',
        ],
    ),
    _col(
        'status',
        'Situação',
        'Situação',
        'Produção',
        'string',
        X,
        kinds=['research_project', 'guidance'],
    ),
    _col(
        'start_year',
        'Ano de início',
        'Ano de início do projeto',
        'Produção',
        'integer',
        X,
        kinds=['research_project'],
    ),
    _col(
        'end_year',
        'Ano de término',
        'Ano de término do projeto',
        'Produção',
        'integer',
        X,
        kinds=['research_project'],
    ),
    _col(
        'agency',
        'Financiador',
        'Agência financiadora',
        'Produção',
        'string',
        X,
        kinds=['research_project'],
    ),
]

# chave da métrica -> (rótulo, descrição, MV canônica de origem)
METRICS: dict[str, tuple[str, str, str]] = {
    'articles': ('Artigos', 'Artigos', 'articles'),
    **{
        f'articles_{s.lower()}': (
            f'Artigos {s}',
            f'Artigos com Qualis {s}',
            'articles',
        )
        for s in QUALIS_STRATA[:-1]
    },
    'articles_not_rated': (
        'Artigos sem Qualis',
        'Artigos com Qualis `SQ`, `NP` ou nulo',
        'articles',
    ),
    'citations': ('Citações (soma)', 'Soma das citações', 'articles'),
    'books': ('Livros', 'Livros', 'books'),
    'book_chapters': ('Capítulos', 'Capítulos de livro', 'book_chapters'),
    'patents': ('Patentes', 'Patentes', 'patents'),
    'software': ('Softwares', 'Softwares', 'software'),
    'brands': ('Marcas', 'Marcas', 'brands'),
    'events': (
        'Participações em eventos',
        'Participações em eventos',
        'events',
    ),
    'event_works': (
        'Trabalhos em eventos',
        'Trabalhos em eventos',
        'event_works',
    ),
    'research_projects': (
        'Projetos de pesquisa',
        'Projetos de pesquisa',
        'research_projects',
    ),
    'guidance': ('Orientações', 'Orientações', 'guidance'),
    'reports': ('Relatórios técnicos', 'Relatórios técnicos', 'reports'),
    'magazine_texts': (
        'Textos em jornais e revistas',
        'Textos em jornais e revistas',
        'magazine_texts',
    ),
}

_METRIC_GRAINS: list[DatasetGrain] = ['researcher', *COLLECTIVE]


def _metric_columns() -> list[CatalogColumn]:
    columns = []
    for key, (label, description, source) in METRICS.items():
        grains = list(_METRIC_GRAINS)
        kinds: list[ProductionKind] = []
        notice = (
            'Soma de `citations_count` (OpenAlex) das canônicas do período.'
            if key == 'citations'
            else f'Contagem em `mv_canonical_{source}`, na janela de anos.'
        )
        if key == 'citations':
            # No grão production é a contagem da própria obra
            grains.append('production')
            kinds = ['article']
        columns.append(
            _col(
                key,
                label,
                description,
                'Métricas',
                'integer',
                grains,
                kinds=kinds,
                notice=notice,
                role='metric',
            )
        )
    return columns


COLUMNS: list[CatalogColumn] = [*_ATTRIBUTES, *_metric_columns()]
COLUMNS_BY_KEY: dict[str, CatalogColumn] = {c.key: c for c in COLUMNS}


def column_allowed(
    column: CatalogColumn, grain: str, kind: Optional[str]
) -> bool:
    """A coluna vale para o grão (e, em `production`, para o tipo)?"""
    if grain not in column.grains:
        return False
    return not (
        grain == 'production' and column.kinds and kind not in column.kinds
    )


def valid_keys(grain: str, kind: Optional[str]) -> list[str]:
    return [c.key for c in COLUMNS if column_allowed(c, grain, kind)]


_GRAINS = [
    CatalogGrain(
        key='researcher',
        label='Pesquisador',
        description='Uma linha por pesquisador',
        notices=GRAIN_NOTICES['researcher'],
    ),
    CatalogGrain(
        key='graduate_program',
        label='Programa de pós-graduação',
        description='Uma linha por programa, com o corpo docente CAPES',
        notices=GRAIN_NOTICES['graduate_program'],
    ),
    CatalogGrain(
        key='institution',
        label='Instituição',
        description=(
            'Uma linha por instituição, com os pesquisadores vinculados'
        ),
        notices=GRAIN_NOTICES['institution'],
    ),
    CatalogGrain(
        key='research_group',
        label='Grupo de pesquisa',
        description='Uma linha por grupo, com seus membros',
        notices=GRAIN_NOTICES['research_group'],
    ),
    CatalogGrain(
        key='production',
        label='Produção',
        description='Uma linha por produção do tipo escolhido (`kind`)',
        notices=GRAIN_NOTICES['production'],
        kinds=KINDS,
    ),
]

COLLECTIONS = [
    CatalogOption(
        value='simcc',
        label='SimCC',
        description='Pesquisadores das instituições parceiras',
    ),
    CatalogOption(
        value='fomento',
        label='Fomento',
        description='Bolsistas fornecidos pela Fapesb',
    ),
]

FORMATS = [
    CatalogFormat(
        key='xlsx',
        label='Excel (XLSX)',
        description=(
            'Planilha para abrir no Excel. Tem limite de linhas: acima '
            'dele, use CSV ou Parquet'
        ),
        max_rows=XLSX_MAX_ROWS,
    ),
    CatalogFormat(
        key='csv',
        label='CSV (ZIP)',
        description='Texto separado por `;`, com LEIA-ME, em arquivo ZIP',
    ),
    CatalogFormat(
        key='parquet',
        label='Parquet',
        description=('Formato leve e tipado, ideal para programação e IA'),
    ),
]


def _filter(
    key: str,
    label: str,
    description: str,
    type_: str,
    options: Optional[list[CatalogOption]] = None,
) -> CatalogFilter:
    return CatalogFilter(
        key=key,
        label=label,
        description=description,
        type=type_,  # ty: ignore[invalid-argument-type]
        options=options or [],
    )


def build_filters(
    options: Optional[dict[str, list[CatalogOption]]] = None,
) -> list[CatalogFilter]:
    """Filtros de `DatasetFilters`. `options` traz listas vindas do banco
    (`graduation`, `area`, `modality`)."""
    options = options or {}
    return [
        _filter(
            'collection',
            'Coleção',
            'Origem dos pesquisadores',
            'enum_list',
            COLLECTIONS,
        ),
        _filter(
            'institution_id',
            'Instituição',
            'Instituições de vínculo',
            'uuid_list',
        ),
        _filter(
            'graduate_program_id',
            'Programa de pós-graduação',
            'Corpo docente oficial CAPES',
            'uuid_list',
        ),
        _filter(
            'research_group_id',
            'Grupo de pesquisa',
            'Membros do grupo',
            'uuid_list',
        ),
        _filter(
            'city_code',
            'Município',
            'Códigos IBGE dos municípios',
            'string_list',
        ),
        _filter(
            'identity_territory',
            'Território de identidade',
            'Código SEI ou nome',
            'string_list',
        ),
        _filter(
            'graduation',
            'Maior titulação',
            'Maior titulação',
            'string_list',
            options.get('graduation'),
        ),
        _filter(
            'area',
            'Grande área',
            'Grandes áreas do conhecimento',
            'string_list',
            options.get('area'),
        ),
        _filter(
            'modality',
            'Modalidade de bolsa',
            'Modalidades de bolsa de fomento',
            'string_list',
            options.get('modality'),
        ),
        _filter(
            'qualis',
            'Qualis',
            'Só no grão Produção com tipo artigo. `SQ` = sem Qualis',
            'enum_list',
            [CatalogOption(value=s, label=s) for s in QUALIS_STRATA],
        ),
    ]


def build_catalog(
    options: Optional[dict[str, list[CatalogOption]]] = None,
) -> DatasetCatalog:
    return DatasetCatalog(
        grains=_GRAINS,
        columns=COLUMNS,
        filters=build_filters(options),
        formats=FORMATS,
        collections=COLLECTIONS,
    )
