"""Schemas da Fase 2: revistas, bolsistas, termos e indicadores."""

from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import (
    BaseModel,
    Field,
    SerializeAsAny,
    field_validator,
    model_validator,
)

from simcc.v2.schemas.base import V2Model
from simcc.v2.schemas.envelope import Meta
from simcc.v2.schemas.kinds import (
    ProductionKind,
    ProductionKindParam,
    normalize_kind_list,
)
from simcc.v2.schemas.params import Pagination
from simcc.v2.schemas.production import (
    MAX_VALID_YEAR,
    MIN_VALID_YEAR,
    ProductionBaseFilter,
)
from simcc.v2.schemas.qualis import (
    QualisFilterValue,
    QualisRank,
    QualisStatus,
    parse_jcr,
    parse_qualis,
)
from simcc.v2.schemas.researcher import FacetResult, Sort


def _split_facets(allowed: tuple[str, ...]):
    def validator(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, (list, tuple, set)):
            return []
        values = [
            part.strip()
            for item in v
            if isinstance(item, str)
            for part in item.split(',')
            if part.strip()
        ]
        invalid = [f for f in values if f not in allowed]
        if invalid:
            raise ValueError(
                f'Facets desconhecidos: {invalid}. Permitidos: {list(allowed)}'
            )
        return values

    return field_validator('facets', mode='before')(classmethod(validator))


# =========================================================================
# Revistas
# =========================================================================

MAGAZINE_FACETS = ('qualis',)


class MagazineFilter(BaseModel):
    q: Optional[str] = Field(None, description='Busca pelo nome da revista')
    issn: list[str] = Field(default_factory=list, description='ISSN')
    qualis: list[QualisFilterValue] = Field(
        default_factory=list,
        description='Estrato Qualis ou ausência (not_rated, not_applicable)',
    )


class MagazineSort(BaseModel):
    sort_by: Literal['name', 'jcr'] = Field(
        'name', description='Campo para ordenação'
    )
    sort_order: Optional[Literal['asc', 'desc']] = Field(
        None,
        description='Direção (padrão: asc para name, desc para jcr)',
    )

    @model_validator(mode='after')
    def _default_order(self) -> 'MagazineSort':
        if self.sort_order is None:
            self.sort_order = 'desc' if self.sort_by == 'jcr' else 'asc'
        return self


class MagazineOptions(BaseModel):
    facets: list[str] = Field(
        default=[], description='Facets opt-in (qualis)'
    )
    facet_limit: int = Field(20, ge=1, le=100)

    split_facets = _split_facets(MAGAZINE_FACETS)


class Magazine(V2Model):
    id: UUID = Field(description='Identificador da revista')
    name: Optional[str] = Field(None, description='Nome da revista')
    issn: Optional[str] = Field(None, description='ISSN')
    qualis: Optional[QualisRank] = Field(None, description='Estrato Qualis')
    qualis_status: Optional[QualisStatus] = Field(
        None, description='Motivo da ausência de estrato'
    )
    jcr: Optional[float] = Field(None, description='Fator de impacto JCR')
    jcr_link: Optional[str] = Field(None, description='Link do JCR')
    reference_period: Optional[str] = Field(
        None, description='Período de referência do Qualis'
    )

    @model_validator(mode='before')
    @classmethod
    def _type_values(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        rank, status = parse_qualis(data.get('qualis'))
        data['qualis'] = rank
        data.setdefault('qualis_status', status or ('not_rated' if rank is None else None))
        data['jcr'] = parse_jcr(data.get('jcr'))
        return data


class MagazineListResponse(BaseModel):
    data: list[Magazine]
    pagination: Pagination
    filters_applied: MagazineFilter
    sort: Sort
    meta: Meta
    facets: Optional[dict[str, FacetResult]] = None


# =========================================================================
# Bolsistas
# =========================================================================

SCHOLARSHIP_FACETS = (
    'institution',
    'graduate_program',
    'modality',
    'category_level',
)


class ScholarshipFilter(BaseModel):
    researcher_id: list[UUID] = Field(
        default_factory=list, description='IDs dos pesquisadores'
    )
    institution_id: list[UUID] = Field(
        default_factory=list, description='IDs das instituições de vínculo'
    )
    graduate_program_id: list[UUID] = Field(
        default_factory=list, description='IDs dos programas de pós'
    )
    modality: list[str] = Field(
        default_factory=list,
        description='Modalidade (ex.: Produtividade em Pesquisa)',
    )
    category_level: list[str] = Field(
        default_factory=list, description='Categoria/nível (ex.: 1A, 2)'
    )


class ScholarshipSort(BaseModel):
    sort_by: Literal['researcher_name', 'modality', 'category_level'] = Field(
        'researcher_name', description='Campo para ordenação'
    )
    sort_order: Literal['asc', 'desc'] = Field(
        'asc', description='Direção da ordenação'
    )


class ScholarshipOptions(BaseModel):
    facets: list[str] = Field(
        default=[],
        description=(
            'Facets opt-in (institution, graduate_program, modality, '
            'category_level)'
        ),
    )
    facet_limit: int = Field(20, ge=1, le=100)

    split_facets = _split_facets(SCHOLARSHIP_FACETS)


class ScholarshipResearcher(V2Model):
    id: UUID
    name: str


class Scholarship(V2Model):
    id: UUID = Field(description='Identificador do registro de fomento')
    researcher: ScholarshipResearcher
    modality: Optional[str] = Field(None, description='Modalidade')
    category_level: Optional[str] = Field(None, description='Nível')
    call_title: Optional[str] = Field(None, description='Chamada')
    funding_program: Optional[str] = Field(
        None, description='Programa de fomento'
    )
    institute: Optional[str] = Field(None, description='Instituição')
    aid_quantity: Optional[int] = Field(None, description='Auxílios')
    scholarship_quantity: Optional[int] = Field(None, description='Bolsas')


class ScholarshipListResponse(BaseModel):
    data: list[Scholarship]
    pagination: Pagination
    filters_applied: ScholarshipFilter
    sort: Sort
    meta: Meta
    facets: Optional[dict[str, FacetResult]] = None


# =========================================================================
# Termos do pesquisador
# =========================================================================


class TermsFilter(BaseModel):
    """Filtros de escopo para `GET /v2/metrics/terms`.

    Exige ao menos um filtro de escopo (`institution_id`,
    `graduate_program_id` ou `researcher_id`). Quando `source_type` não é
    informado, agrega títulos de todos os 12 tipos de produção canônicos.
    """

    institution_id: list[UUID] = Field(
        default_factory=list, description='IDs das instituições'
    )
    graduate_program_id: list[UUID] = Field(
        default_factory=list, description='IDs dos programas de pós-graduação'
    )
    researcher_id: list[UUID] = Field(
        default_factory=list, description='IDs dos pesquisadores'
    )
    source_type: list[ProductionKindParam] = Field(
        default_factory=list,
        description=(
            'Tipos de produção considerados (ex.: article, book, guidance). '
            'Quando omitido, agrega todos os 12 tipos canônicos'
        ),
    )
    year_start: Optional[int] = Field(None, description='Ano inicial')
    year_end: Optional[int] = Field(None, description='Ano final')
    collection: list[str] = Field(
        default_factory=list,
        description=(
            "Slugs das coleções (sem filtro por padrão). Use 'all' ou '*' "
            'para todas as coleções'
        ),
    )

    @field_validator('collection', mode='before')
    @classmethod
    def _normalize_collection(cls, v: Any) -> Any:
        return ProductionBaseFilter._normalize_collection(v)

    @field_validator('source_type', mode='before')
    @classmethod
    def _normalize_source_type(cls, v: Any) -> Any:
        return normalize_kind_list(v)

    @field_validator('year_start', 'year_end')
    @classmethod
    def _valid_year(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and (v < MIN_VALID_YEAR or v > MAX_VALID_YEAR):
            raise ValueError('Ano deve estar entre 1900 e 2100')
        return v

    @model_validator(mode='after')
    def _validate_scope_and_years(self) -> 'TermsFilter':
        if (
            not self.institution_id
            and not self.graduate_program_id
            and not self.researcher_id
        ):
            raise ValueError(
                'Informe ao menos um filtro de escopo: institution_id, '
                'graduate_program_id ou researcher_id'
            )
        if (
            self.year_start is not None
            and self.year_end is not None
            and self.year_start > self.year_end
        ):
            raise ValueError('year_start não pode ser maior que year_end')
        return self


class TermsParams(BaseModel):
    limit: int = Field(30, ge=1, le=100, description='Quantidade de termos')


class Term(BaseModel):
    term: str = Field(
        description='Palavra normalizada (sem acento, minúscula)'
    )
    label: str = Field(description='Grafia mais frequente com acento')
    frequency: int = Field(description='Títulos em que a palavra aparece')


class TermsResponse(BaseModel):
    data: list[Term]
    meta: Meta


# =========================================================================
# Indicadores
# =========================================================================


class ProductionMetricFilter(ProductionBaseFilter):
    """Filtros aceitos por `GET /v2/metrics/production/{kind}`.

    Reúne os filtros específicos dos tipos de produção; o roteador valida
    quais campos pertencem ao `{kind}` informado.
    """

    qualis: list[QualisFilterValue] = Field(
        default_factory=list,
        description=(
            'Estrato Qualis (A1...C) ou ausência (not_rated, '
            'not_applicable). Aceita também SQ e NP (apenas article)'
        ),
    )
    has_open_access: Optional[bool] = Field(
        None,
        description=(
            'Filtrar apenas artigos com PDF em acesso aberto (article)'
        ),
    )
    magazine_name: list[str] = Field(
        default_factory=list,
        description='Nome da revista/periódico (article)',
    )
    issn: list[str] = Field(
        default_factory=list,
        description='ISSN do periódico (article)',
    )
    category: list[str] = Field(
        default_factory=list,
        description='Categoria da patente (patent)',
    )
    granted: Optional[bool] = Field(
        None,
        description=(
            'Apenas patentes concedidas (true) ou não (false) (patent)'
        ),
    )
    nature: list[str] = Field(
        default_factory=list,
        description=(
            'Natureza da produção (event, research-project, brand, '
            'guidance, magazine-text, event-work)'
        ),
    )
    type_participation: list[str] = Field(
        default_factory=list,
        description='Tipo de participação em evento (event)',
    )
    form_participation: list[str] = Field(
        default_factory=list,
        description='Forma de participação em evento (event)',
    )
    status: list[str] = Field(
        default_factory=list,
        description='Situação (research-project, guidance)',
    )
    type: list[str] = Field(
        default_factory=list,
        description='Tipo de orientação (guidance)',
    )
    event_classification: list[str] = Field(
        default_factory=list,
        description='Classificação do evento (event-work)',
    )


class SeriesPoint(BaseModel):
    period: int = Field(description='Ano')
    value: int = Field(description='Quantidade de produções no ano')
    groups: Optional[dict[str, int]] = Field(
        None,
        exclude_if=lambda v: v is None,
        description=(
            'Quebra por valor da dimensão de agrupamento '
            '(presente quando group_by é informado)'
        ),
    )


class ProductionMetricResponse(BaseModel):
    kind: ProductionKind = Field(description='Tipo de produção contado')
    group_by: Optional[str] = Field(
        None,
        exclude_if=lambda v: v is None,
        description='Dimensão de agrupamento aplicada',
    )
    data: list[SeriesPoint] = Field(description='Série anual, ano crescente')
    filters_applied: SerializeAsAny[ProductionBaseFilter]
    meta: Meta


class GeneralMetrics(BaseModel):
    articles: int = Field(0, description='Total de artigos únicos')
    books: int = Field(0, description='Total de livros únicos')
    book_chapters: int = Field(
        0, description='Total de capítulos de livros únicos'
    )
    work_in_event: int = Field(
        0, description='Total de trabalhos em eventos únicos'
    )
    patents: int = Field(0, description='Total de patentes únicas')
    software: int = Field(0, description='Total de softwares únicos')
    brands: int = Field(0, description='Total de marcas únicas')
    researchers: int = Field(
        0, description='Total de pesquisadores cadastrados'
    )
