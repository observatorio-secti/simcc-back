"""Schemas dos catálogos v2: instituições e programas de pós-graduação."""

from datetime import date
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from simcc.v2.schemas.base import V2Model
from simcc.v2.schemas.envelope import Meta
from simcc.v2.schemas.institution import InstitutionRef
from simcc.v2.schemas.params import Pagination
from simcc.v2.schemas.researcher import (
    FacetResult,
    ResearcherSummary,
    Sort,
)


class CatalogItem(V2Model):
    id: UUID = Field(description='Identificador do recurso')
    name: str = Field(description='Nome do recurso')
    acronym: Optional[str] = Field(None, description='Sigla do recurso')


class CatalogSort(BaseModel):
    """Ordenação das listagens de catálogo."""

    sort_by: Literal['name', 'acronym'] = Field(
        'name', description='Campo para ordenação'
    )
    sort_order: Literal['asc', 'desc'] = Field(
        'asc', description='Direção da ordenação (asc/desc)'
    )


def _split(v: Any) -> Any:
    if isinstance(v, str):
        return [v]
    return v


# =========================================================================
# Instituições
# =========================================================================


class InstitutionFilter(BaseModel):
    q: Optional[str] = Field(
        None, description='Termo para busca por nome ou sigla'
    )


class InstitutionCounts(BaseModel):
    researchers: int = Field(0, description='Pesquisadores vinculados')
    graduate_programs: int = Field(
        0, description='Programas de pós-graduação da instituição'
    )
    scholarship_holders: int = Field(
        0, description='Pesquisadores bolsistas vinculados à instituição'
    )
    research_groups: int = Field(
        0, description='Grupos de pesquisa vinculados à instituição'
    )
    labs: int = Field(0, description='Laboratórios vinculados à instituição')


class ScholarshipBreakdownItem(BaseModel):
    modality: Optional[str] = Field(None, description='Modalidade da bolsa')
    category_level: Optional[str] = Field(
        None, description='Categoria/nível (ex.: 1A, 1B, 2)'
    )
    researchers: int = Field(
        description='Quantidade distinta de pesquisadores bolsistas'
    )


class InstitutionDetail(InstitutionRef):
    description: Optional[str] = Field(None, description='Descrição')
    lattes_id: Optional[str] = Field(None, description='Código no Lattes')
    latitude: Optional[float] = Field(None, description='Latitude')
    longitude: Optional[float] = Field(None, description='Longitude')
    counts: InstitutionCounts = Field(default_factory=InstitutionCounts)
    scholarships: list[ScholarshipBreakdownItem] = Field(
        default_factory=list,
        description='Detalhamento de bolsistas por modalidade e nível',
    )


class InstitutionListResponse(BaseModel):
    data: list[InstitutionRef] = Field(description='Lista de instituições')
    pagination: Pagination = Field(description='Metadados de paginação')
    filters_applied: InstitutionFilter
    sort: Sort
    meta: Meta
    facets: Optional[dict[str, FacetResult]] = None


# =========================================================================
# Programas de pós-graduação
# =========================================================================


GRADUATE_PROGRAM_FACETS = (
    'institution',
    'area',
    'modality',
    'type',
    'rating',
    'state',
    'city',
    'identity_territory',
    'territory_city',
)


class GraduateProgramFilter(BaseModel):
    """Filtros de `GET /v2/graduate-program`. Listas são repetidas na URL
    e combinadas com OU; filtros diferentes, com E."""

    q: Optional[str] = Field(
        None, description='Termo para busca por nome ou sigla'
    )
    institution_id: list[UUID] = Field(
        default_factory=list, description='IDs das instituições'
    )
    area: list[str] = Field(
        default_factory=list, description='Área de avaliação CAPES'
    )
    modality: list[str] = Field(
        default_factory=list,
        description='Modalidade (ex.: Acadêmico, Profissional)',
    )
    type: list[str] = Field(
        default_factory=list,
        description='Tipo do programa (ex.: Mestrado, Doutorado)',
    )
    rating: list[str] = Field(
        default_factory=list, description='Conceito CAPES'
    )
    state: list[str] = Field(default_factory=list, description='UF')
    city: list[str] = Field(default_factory=list, description='Cidade')
    city_code: list[str] = Field(
        default_factory=list,
        description='Código IBGE (7 dígitos) do município da sede',
    )
    identity_territory: list[str] = Field(
        default_factory=list,
        description=(
            'Território de identidade da sede: código SEI (1 a 27) ou nome'
        ),
    )

    split_lists = field_validator(
        'institution_id',
        'area',
        'modality',
        'type',
        'rating',
        'state',
        'city',
        'city_code',
        'identity_territory',
        mode='before',
    )(_split)


class GraduateProgramOptions(BaseModel):
    facets: list[str] = Field(
        default=[],
        description=(
            f'Lista de facets opt-in ({", ".join(GRADUATE_PROGRAM_FACETS)})'
        ),
    )
    facet_limit: int = Field(
        20, ge=1, le=100, description='Número máximo de valores por facet'
    )

    @field_validator('facets', mode='before')
    @classmethod
    def _split_facets(cls, v: Any) -> list[str]:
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
        invalid = [f for f in values if f not in GRADUATE_PROGRAM_FACETS]
        if invalid:
            raise ValueError(
                f'Facets desconhecidos: {invalid}. '
                f'Permitidos: {list(GRADUATE_PROGRAM_FACETS)}'
            )
        return values


class ProgramInstitution(V2Model):
    """Instituição vinculada ao programa (sede ou associada/parceira)."""

    id: Optional[UUID] = Field(
        None,
        description='ID da instituição no SIMCC (null se externa à rede)',
    )
    ies_code: Optional[str] = Field(
        None, description='Código da IES na CAPES/Sucupira'
    )
    name: str = Field(description='Nome da instituição')
    acronym: Optional[str] = Field(None, description='Sigla da instituição')
    image: Optional[str] = Field(
        None, description='URL do logo (se cadastrada no SIMCC)'
    )
    cover: Optional[str] = Field(
        None, description='URL da capa (se cadastrada no SIMCC)'
    )
    is_partner: bool = Field(
        False, description='True quando a instituição faz parte da rede SIMCC'
    )
    email: Optional[str] = Field(None, description='E-mail nessa instituição')
    phone: Optional[str] = Field(
        None, description='Telefone nessa instituição'
    )
    site: Optional[str] = Field(None, description='Site nessa instituição')


class GraduateProgramCounts(BaseModel):
    researchers: int = Field(
        0,
        description=(
            'Total oficial de docentes no programa '
            '(dentro e fora da plataforma)'
        ),
    )
    researchers_linked: int = Field(
        0,
        description='Docentes com perfil indexado na plataforma SIMCC',
    )
    research_lines: int = Field(
        0, description='Quantidade de linhas de pesquisa'
    )


class GraduateProgramSummary(CatalogItem):
    institution_id: Optional[UUID] = Field(
        None, description='ID da instituição sede (quando parceira no SIMCC)'
    )
    institution: Optional[InstitutionRef] = Field(
        None, description='Referência da instituição sede (quando parceira)'
    )
    is_associative: bool = Field(
        False, description='Indica se o programa opera em forma associativa'
    )
    headquarters: Optional[ProgramInstitution] = Field(
        None, description='Instituição sede/proponente do programa'
    )
    partner_institutions: list[ProgramInstitution] = Field(
        default_factory=list,
        description='Demais instituições associadas/parceiras do programa',
    )
    area: Optional[str] = Field(None, description='Área de avaliação')
    modality: Optional[str] = Field(None, description='Modalidade')
    type: Optional[str] = Field(None, description='Tipo (ex.: Mestrado)')
    rating: Optional[str] = Field(None, description='Conceito CAPES')
    state: Optional[str] = Field(None, description='UF')
    city: Optional[str] = Field(None, description='Cidade')
    counts: GraduateProgramCounts = Field(
        default_factory=GraduateProgramCounts
    )


class ResearchLine(V2Model):
    name: str = Field(description='Nome da linha de pesquisa')
    area: Optional[str] = Field(None, description='Área da linha')
    start_year: Optional[int] = Field(None, description='Ano de início')
    end_year: Optional[int] = Field(None, description='Ano de término')


class GraduateProgramDetail(GraduateProgramSummary):
    code: Optional[str] = Field(None, description='Código CAPES')
    name_en: Optional[str] = Field(None, description='Nome em inglês')
    description: Optional[str] = Field(None, description='Descrição')
    site: Optional[str] = Field(None, description='Site do programa')
    coordinator: Optional[str] = Field(None, description='Coordenação')
    email: Optional[str] = Field(None, description='E-mail de contato')
    phone: Optional[str] = Field(None, description='Telefone de contato')
    start: Optional[date] = Field(None, description='Data de início')
    research_lines: list[ResearchLine] = Field(
        default_factory=list, description='Linhas de pesquisa'
    )


class CatalogResponse(BaseModel):
    """Resposta da listagem de programas de pós-graduação."""

    data: list[GraduateProgramSummary] = Field(
        description='Lista de programas'
    )
    pagination: Pagination = Field(description='Metadados de paginação')
    filters_applied: GraduateProgramFilter
    sort: Sort
    meta: Meta
    facets: Optional[dict[str, FacetResult]] = None


class GraduateProgramResearchersFilter(BaseModel):
    """Filtros de `GET /v2/graduate-program/{program_id}/researchers`."""

    q: Optional[str] = Field(
        None, description='Termo para busca por nome do docente'
    )
    only_linked: bool = Field(
        False,
        description=(
            'Quando verdadeiro, retorna apenas docentes com currículo '
            'indexado na plataforma SIMCC'
        ),
    )


class GraduateProgramMembersCounts(BaseModel):
    total: int = Field(
        0, description='Total oficial de docentes no programa (CAPES)'
    )
    linked: int = Field(
        0, description='Docentes com perfil indexado na plataforma SIMCC'
    )
    unlinked: int = Field(
        0, description='Docentes sem perfil indexado na plataforma SIMCC'
    )


class GraduateProgramResearcherItem(V2Model):
    """Docente vinculado ao programa (indexado no SIMCC ou apenas CAPES)."""

    name: str = Field(description='Nome do docente')
    category: Optional[str] = Field(
        None, description='Categoria (ex.: PERMANENTE, COLABORADOR)'
    )
    ies_acronym: Optional[str] = Field(
        None, description='Sigla da IES de origem, quando disponível'
    )
    lattes_id: Optional[str] = Field(
        None, description='Identificador Lattes, quando disponível'
    )
    is_linked: bool = Field(
        False,
        description='True quando o docente possui perfil indexado no SIMCC',
    )
    researcher: Optional[ResearcherSummary] = Field(
        None,
        description='Resumo do pesquisador na plataforma (quando indexado)',
    )


class GraduateProgramResearchersResponse(BaseModel):
    """Resposta paginada dos docentes de um programa de pós-graduação."""

    data: list[GraduateProgramResearcherItem] = Field(
        description='Lista de docentes do programa'
    )
    pagination: Pagination = Field(description='Metadados de paginação')
    filters_applied: GraduateProgramResearchersFilter
    counts: GraduateProgramMembersCounts
    meta: Meta
