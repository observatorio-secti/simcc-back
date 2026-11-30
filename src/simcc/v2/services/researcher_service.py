"""Serviço para busca e listagem de pesquisadores v2."""

import math
import time
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from simcc.core import utils
from simcc.v2.errors import ApiError
from simcc.v2.repositories import (
    researcher_facets_repo,
    researcher_profile_repo,
    researcher_repo,
)
from simcc.v2.schemas.filters import ResearcherFilter
from simcc.v2.schemas.params import (
    SCORE_SORTS,
    Pagination,
    PaginationParams,
    SearchOptions,
    SortParams,
)
from simcc.v2.schemas.researcher import (
    ResearcherBase,
    ResearcherDetail,
    SearchResponse,
    Sort,
)
from simcc.v2.services.meta import build_meta
from simcc.v2.services.search_cache import SearchCache

MAX_MATCHES_PER_PAGE = 50


async def _attach_affiliations(
    session: AsyncSession, items: list[ResearcherBase]
) -> None:
    """Preenche os vínculos institucionais dos pesquisadores da página."""
    if not items:
        return
    affiliations_map = await researcher_repo.fetch_affiliations(
        session=session,
        page_ids=[r.id for r in items],
    )
    extra_counts = await researcher_repo.fetch_extra_counts(
        session=session, page_ids=[r.id for r in items]
    )
    for r in items:
        r.affiliations = affiliations_map[r.id]
        r.counts = r.counts.model_copy(update=extra_counts[r.id])


async def search_researchers(  # noqa: PLR0913
    session: AsyncSession,
    filters: Optional[ResearcherFilter] = None,
    pagination: Optional[PaginationParams] = None,
    sort: Optional[SortParams] = None,
    options: Optional[SearchOptions] = None,
    *,
    cache: Optional[SearchCache] = None,
) -> SearchResponse:
    """Busca pesquisadores com paginação, ordenação e filtros.

    Com `cache`, a resposta é reaproveitada até o próximo refresh das MVs
    (ver `search_cache`). Validações sempre rodam antes da consulta ao cache.

    Comportamento de paginação: quando uma página além do total de páginas é
    requisitada, retorna lista vazia com `has_next=False`. `has_prev` é True
    apenas se houver páginas e a página solicitada for a imediatamente
    posterior à última (`page <= total_pages + 1`), sendo False para páginas
    mais distantes ou quando `total_items == 0`.
    """
    start_time = time.perf_counter()
    resolved_filters = filters or ResearcherFilter()
    resolved_pagination = pagination or PaginationParams()
    resolved_sort = sort or SortParams()
    resolved_options = options or SearchOptions()

    # Validações de consistência entre parâmetros
    has_q = bool(resolved_filters.q and resolved_filters.q.strip())
    if resolved_sort.sort_by in SCORE_SORTS and not has_q:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Ordenação 'sort_by={resolved_sort.sort_by}' requer o "
                "filtro de busca 'q'."
            ),
        )

    if 'matches' in resolved_options.include:
        if not has_q:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Inclusão 'include=matches' requer o filtro de busca 'q'."
                ),
            )
        if resolved_pagination.per_page > MAX_MATCHES_PER_PAGE:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Inclusão 'include=matches' só é permitida "
                    f"com 'per_page <= {MAX_MATCHES_PER_PAGE}'."
                ),
            )

    cache_key = None
    if cache is not None:
        cache_key = await cache.build_key(
            'researcher_search',
            _cache_params(
                resolved_filters,
                resolved_pagination,
                resolved_sort,
                resolved_options,
            ),
        )
    if cache_key is not None:
        cached = await cache.get(cache_key)
        if cached is not None:
            return SearchResponse.model_validate({
                **cached,
                'filters_applied': resolved_filters,
                'meta': await build_meta(session, start_time, cached=True),
            })

    response = await _run_search(
        session,
        resolved_filters,
        resolved_pagination,
        resolved_sort,
        resolved_options,
    )
    response.meta = await build_meta(session, start_time, cached=False)

    if cache_key is not None:
        await cache.set(
            cache_key,
            response.model_dump(
                mode='json', exclude={'meta', 'filters_applied'}
            ),
        )
    return response


def _cache_params(
    filters: ResearcherFilter,
    pagination: PaginationParams,
    sort: SortParams,
    options: SearchOptions,
) -> dict:
    """Parâmetros normalizados: listas ordenadas geram a mesma chave."""
    filters_dump = _sort_lists(filters.model_dump(mode='json'))
    options_dump = _sort_lists(options.model_dump(mode='json'))
    return {
        'filters': filters_dump,
        'pagination': pagination.model_dump(mode='json'),
        'sort': sort.model_dump(mode='json'),
        'options': options_dump,
    }


def _sort_lists(dump: dict) -> dict:
    return {
        key: sorted(value) if isinstance(value, list) else value
        for key, value in dump.items()
    }


async def _run_search(
    session: AsyncSession,
    resolved_filters: ResearcherFilter,
    resolved_pagination: PaginationParams,
    resolved_sort: SortParams,
    resolved_options: SearchOptions,
) -> SearchResponse:
    """Executa a busca no banco (sem cache)."""
    items, total_items = await researcher_repo.fetch_researchers(
        session=session,
        filters=resolved_filters,
        pagination=resolved_pagination,
        sort=resolved_sort,
    )

    await _attach_affiliations(session, items)

    # Inclusão de matches (evidências textuais nos documentos e perfil)
    if 'matches' in resolved_options.include and items:
        page_ids = [r.id for r in items]
        matches_map = await researcher_repo.fetch_matches(
            session=session,
            page_ids=page_ids,
            filters=resolved_filters,
            limit=resolved_options.matches_limit,
        )
        for r in items:
            if r.id in matches_map:
                r.matches = matches_map[r.id]

    # Inclusão de qualis_counts (artigos por estrato Qualis + citações)
    if 'qualis_counts' in resolved_options.include and items:
        qualis_map = await researcher_repo.fetch_qualis_counts(
            session=session,
            page_ids=[r.id for r in items],
            year_start=resolved_filters.year_start,
            year_end=resolved_filters.year_end,
        )
        for r in items:
            if r.id in qualis_map:
                r.qualis_counts = qualis_map[r.id]

    # Cálculo dos facets opt-in
    facets = None
    if resolved_options.facets:
        facets = await researcher_facets_repo.fetch_requested_facets(
            session=session,
            filters=resolved_filters,
            requested_facets=resolved_options.facets,
            limit=resolved_options.facet_limit,
        )

    if total_items == 0:
        total_pages = 0
        has_next = False
        has_prev = False
    else:
        total_pages = (
            math.ceil(total_items / resolved_pagination.per_page)
            if resolved_pagination.per_page > 0
            else 0
        )
        has_next = resolved_pagination.page < total_pages
        has_prev = (
            resolved_pagination.page > 1
            and resolved_pagination.page <= total_pages + 1
        )

    return SearchResponse(
        data=items,
        pagination=Pagination(
            page=resolved_pagination.page,
            per_page=resolved_pagination.per_page,
            total_items=total_items,
            total_pages=total_pages,
            has_next=has_next,
            has_prev=has_prev,
        ),
        filters_applied=resolved_filters,
        sort=Sort(
            by=resolved_sort.sort_by,
            order=resolved_sort.sort_order,
        ),
        meta=await build_meta(session, time.perf_counter()),
        facets=facets,
        summary=None,
    )


async def get_researcher(
    session: AsyncSession,
    researcher_id: UUID | str,
    include: Optional[list[str]] = None,
) -> ResearcherDetail:
    """Retorna o perfil completo de um pesquisador."""
    researcher = await researcher_profile_repo.fetch_researcher_profile(
        session=session, researcher_id=researcher_id
    )
    if researcher is None:
        raise ApiError(404, 'Pesquisador não encontrado.')

    resolved_id = researcher.id
    await _attach_affiliations(session, [researcher])
    researcher.graduate_programs = (
        await researcher_profile_repo.fetch_graduate_programs(
            session=session, researcher_id=resolved_id
        )
    )
    researcher.research_groups = (
        await researcher_profile_repo.fetch_research_groups(
            session=session, researcher_id=resolved_id
        )
    )
    sections = {
        'education': researcher_profile_repo.fetch_education,
        'experience': researcher_profile_repo.fetch_experience,
        'foment': researcher_profile_repo.fetch_foment,
    }
    for name in include or []:
        setattr(researcher, name, await sections[name](session, resolved_id))
    return researcher


def _parse_uuid(value: UUID | str) -> UUID | None:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(value)
    except ValueError:
        return None


async def get_researcher_image_path(
    session: AsyncSession,
    researcher_id: UUID | str,
) -> Path:
    """Retorna a foto do pesquisador, baixando do CNPq na primeira vez."""
    resolved_id = _parse_uuid(researcher_id)
    if resolved_id is None:
        resolved_id = await researcher_profile_repo.fetch_researcher_uuid(
            session=session, researcher_id=researcher_id
        )
        if resolved_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail='Foto do pesquisador não encontrada.',
            )

    path = utils.RESEARCHER_IMAGE_DIR / f'{resolved_id}.jpg'
    if not path.exists():
        await utils.download_researcher_image(
            str(resolved_id), session=session
        )
    if not path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail='Foto do pesquisador não encontrada.',
        )
    return path
