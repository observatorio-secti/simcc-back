import math
from typing import Any, Literal, Optional

from fastapi import HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from pydantic import (
    BaseModel,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)


class PaginationParams(BaseModel):
    page: int = Field(1, ge=1, description='Número da página')
    per_page: int = Field(20, ge=1, le=100, description='Itens por página')


class Pagination(BaseModel):
    model_config = {
        'json_schema_extra': {
            'examples': [
                {
                    'page': 1,
                    'per_page': 20,
                    'total_items': 137,
                    'total_pages': 7,
                    'has_next': True,
                    'has_prev': False,
                }
            ]
        }
    }

    page: int
    per_page: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool


def build_pagination(
    params: 'PaginationParams', total_items: int
) -> Pagination:
    """Metadados de paginação a partir dos parâmetros e do total."""
    total_pages = (
        math.ceil(total_items / params.per_page) if total_items > 0 else 0
    )
    return Pagination(
        page=params.page,
        per_page=params.per_page,
        total_items=total_items,
        total_pages=total_pages,
        has_next=params.page < total_pages,
        has_prev=total_pages > 0 and 1 < params.page <= total_pages + 1,
    )


# Ordenações por pontuação da busca textual: exigem `q` e são `desc` por
# padrão.
SCORE_SORTS = {'relevance', 'matches'}

# Ordenações por métricas de artigos/Qualis (padrão `desc`, não exigem `q`).
QUALIS_SORT_KEYS: dict[str, str] = {
    'qualis_a1': 'A1',
    'qualis_a2': 'A2',
    'qualis_a3': 'A3',
    'qualis_a4': 'A4',
    'qualis_b1': 'B1',
    'qualis_b2': 'B2',
    'qualis_b3': 'B3',
    'qualis_b4': 'B4',
    'qualis_b5': 'B5',
    'qualis_c': 'C',
    'qualis_not_rated': 'not_rated',
    'qualis_not_applicable': 'not_applicable',
}
QUALIS_SORTS = {'articles', 'citations', *QUALIS_SORT_KEYS}
DESC_DEFAULT_SORTS = SCORE_SORTS | QUALIS_SORTS


class SortParams(BaseModel):
    sort_by: Literal[
        'name',
        'id',
        'relevance',
        'matches',
        'articles',
        'citations',
        'qualis_a1',
        'qualis_a2',
        'qualis_a3',
        'qualis_a4',
        'qualis_b1',
        'qualis_b2',
        'qualis_b3',
        'qualis_b4',
        'qualis_b5',
        'qualis_c',
        'qualis_not_rated',
        'qualis_not_applicable',
    ] = Field('name', description='Campo para ordenação')
    sort_order: Optional[Literal['asc', 'desc']] = Field(
        None, description='Direção da ordenação (asc/desc)'
    )

    @model_validator(mode='after')
    def set_default_sort_order(self) -> 'SortParams':
        if self.sort_order is None:
            self.sort_order = (
                'desc' if self.sort_by in DESC_DEFAULT_SORTS else 'asc'
            )
        return self


ALLOWED_FACETS = {
    'institution',
    'graduate_program',
    'city',
    'identity_territory',
    'territory_city',
    'graduation',
    'classification',
    'collection',
    'year',
    'source_type',
    'area',
    'modality',
}
# Parâmetro de filtro de cada faceta, quando o nome difere. As demais
# facetas usam o próprio nome como parâmetro.
FACET_PARAMS: dict[str, str | list[str]] = {
    'institution': 'institution_id',
    'graduate_program': 'graduate_program_id',
    'city': 'city_id',
    'territory_city': ['identity_territory', 'city_code'],
    'year': ['year_start', 'year_end'],
}


def facet_param(name: str) -> str | list[str]:
    return FACET_PARAMS.get(name, name)


FACETS_DESCRIPTION = (
    f'Lista de facets opt-in ({", ".join(sorted(ALLOWED_FACETS))})'
)
ALLOWED_INCLUDES = {'matches', 'qualis_counts'}


class SearchOptions(BaseModel):
    facets: list[str] = Field(
        default=[],
        description=FACETS_DESCRIPTION,
    )
    include: list[str] = Field(
        default=[],
        description=(
            'Recursos adicionais opt-in (ex.: matches, qualis_counts)'
        ),
    )
    matches_limit: int = Field(
        3,
        ge=1,
        le=5,
        description='Número máximo de evidências por pesquisador',
    )
    facet_limit: int = Field(
        20,
        ge=1,
        le=100,
        description='Número máximo de valores por facet',
    )

    @field_validator('facets', 'include', mode='before')
    @classmethod
    def _split_comma_separated(cls, v: Any) -> list[str]:
        if not v or type(v).__name__ == '_HAS_DEFAULT_FACTORY_CLASS':
            return []
        if isinstance(v, str):
            return [part.strip() for part in v.split(',') if part.strip()]
        if isinstance(v, (list, tuple, set)):
            result = []
            for item in v:
                if isinstance(item, str):
                    result.extend([
                        p.strip() for p in item.split(',') if p.strip()
                    ])
                elif item:
                    result.append(str(item))
            return result
        return []

    @field_validator('facets', mode='after')
    @classmethod
    def _validate_facets(cls, v: list[str]) -> list[str]:
        invalid = [f for f in v if f not in ALLOWED_FACETS]
        if invalid:
            raise ValueError(
                f'Facets desconhecidos: {invalid}. '
                f'Permitidos: {sorted(ALLOWED_FACETS)}'
            )
        return v

    @field_validator('include', mode='after')
    @classmethod
    def _validate_include(cls, v: list[str]) -> list[str]:
        invalid = [inc for inc in v if inc not in ALLOWED_INCLUDES]
        if invalid:
            raise ValueError(
                f'Includes desconhecidos: {invalid}. '
                f'Permitidos: {sorted(ALLOWED_INCLUDES)}'
            )
        return v


def get_search_options(
    facets: list[str] = Query(
        default=[],
        description=(
            'Lista de facets opt-in (institution, graduate_program, '
            'year, source_type)'
        ),
    ),
    include: list[str] = Query(
        default=[],
        description='Recursos adicionais opt-in (ex.: matches)',
    ),
    matches_limit: int = Query(
        3,
        ge=1,
        le=5,
        description='Número máximo de evidências por pesquisador',
    ),
) -> SearchOptions:
    """Extrai opções de busca de parâmetros de query string."""
    try:
        return SearchOptions(
            facets=facets,
            include=include,
            matches_limit=matches_limit,
        )
    except ValidationError as err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=jsonable_encoder(err.errors()),
        ) from err
