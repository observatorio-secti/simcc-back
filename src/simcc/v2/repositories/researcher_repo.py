"""Repositório de acesso a dados para pesquisadores v2 sobre MVs."""

from typing import Optional
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Float,
    Integer,
    Select,
    and_,
    cast,
    func,
    literal,
    literal_column,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from simcc.core.db.models.institution import Institution
from simcc.core.db.models.location import City
from simcc.core.db.models.openalex import OpenAlexArticle
from simcc.core.db.models.production import Guidance, ResearchReport
from simcc.core.db.models.researcher_institution import ResearcherInstitution
from simcc.v2.repositories.highlight import (
    HEADLINE_OPTIONS,
    parse_highlight,
)
from simcc.v2.repositories.researcher_filters import (
    build_researcher_conditions,
    document_conditions,
    documents_count,
    profile_counts,
    profile_match,
    profile_vector_for,
    search_tsquery,
)
from simcc.v2.repositories.search_tables import (
    mv_canonical_articles,
    mv_researcher_search,
    mv_search_documents,
)
from simcc.v2.schemas.city import CityRef
from simcc.v2.schemas.filters import ResearcherFilter
from simcc.v2.schemas.institution import InstitutionRef
from simcc.v2.schemas.kinds import from_db
from simcc.v2.schemas.params import (
    QUALIS_SORT_KEYS,
    QUALIS_SORTS,
    PaginationParams,
    SortParams,
)
from simcc.v2.schemas.qualis import qualis_key_from_db
from simcc.v2.schemas.researcher import (
    MV_COUNT_FIELDS,
    Affiliation,
    MatchesSummary,
    MatchItem,
    QualisCountsSummary,
    ResearcherCounts,
    ResearcherSummary,
    researcher_image_url,
)

r = mv_researcher_search
d = mv_search_documents

SORTABLE = {
    'name': r.c.name,
    'id': r.c.researcher_id,
}


def _document_matches(filters: ResearcherFilter, *, with_rank: bool):
    """Obras que contam agregadas por pesquisador: `n` e, com `with_rank`,
    o melhor `ts_rank` (`best`).

    A agregação roda uma única vez e é juntada ao pesquisador. Um subselect
    correlacionado repetiria a varredura do índice GIN para cada
    pesquisador, o que custa dezenas de segundos em termos amplos."""
    columns = [d.c.researcher_id, func.count().label('n')]
    if with_rank:
        tsq = search_tsquery(filters)
        columns.append(
            func.max(func.ts_rank(d.c.search_vector, tsq)).label('best')
        )
    return (
        select(*columns)
        .where(*document_conditions(filters))
        .group_by(d.c.researcher_id)
        .subquery('doc_matches')
    )


def _relevance_score(
    stmt: Select, filters: ResearcherFilter, tsq
) -> tuple[Select, ColumnElement]:
    """Perfil × 1.5 + melhor obra + ln(obras que contam + 1)."""
    if not documents_count(filters):
        return stmt, func.ts_rank(profile_vector_for(filters), tsq) * 1.5
    docs = _document_matches(filters, with_rank=True)
    stmt = stmt.outerjoin(docs, docs.c.researcher_id == r.c.researcher_id)
    doc_relevance = func.coalesce(docs.c.best, 0.0) + func.ln(
        cast(func.coalesce(docs.c.n, 0), Float) + 1.0
    )
    if not profile_counts(filters):
        return stmt, doc_relevance
    return (
        stmt,
        func.ts_rank(profile_vector_for(filters), tsq) * 1.5 + doc_relevance,
    )


def _matches_score(
    stmt: Select, filters: ResearcherFilter
) -> tuple[Select, ColumnElement]:
    """Número de obras que contam, o mesmo valor de `matches.total`. O
    perfil não entra na contagem."""
    docs = _document_matches(filters, with_rank=False)
    stmt = stmt.outerjoin(docs, docs.c.researcher_id == r.c.researcher_id)
    return stmt, func.coalesce(docs.c.n, 0)


def _qualis_sort_score(
    stmt: Select,
    sort_by: str,
    filters: ResearcherFilter,
) -> tuple[Select, ColumnElement]:
    """Agrega artigos canônicos (total, citações ou estrato Qualis) por
    pesquisador para ordenação paginada, com pushdown dos índices GIN."""
    a = mv_canonical_articles
    conds: list[ColumnElement[bool]] = []
    if filters.institution_id:
        conds.append(
            a.c.institution_ids.op('&&')(
                cast(filters.institution_id, ARRAY(PG_UUID(as_uuid=True)))
            )
        )
    if filters.graduate_program_id:
        conds.append(
            a.c.graduate_program_ids.op('&&')(
                cast(
                    filters.graduate_program_id,
                    ARRAY(PG_UUID(as_uuid=True)),
                )
            )
        )
    if filters.researcher_id:
        conds.append(
            a.c.researcher_ids.op('&&')(
                cast(filters.researcher_id, ARRAY(PG_UUID(as_uuid=True)))
            )
        )
    if filters.year_start is not None:
        conds.append(a.c.year >= filters.year_start)
    if filters.year_end is not None:
        conds.append(a.c.year <= filters.year_end)

    target_qualis = QUALIS_SORT_KEYS.get(sort_by)
    if target_qualis is not None:
        normalized = func.upper(func.nullif(func.trim(a.c.qualis), ''))
        if target_qualis == 'not_rated':
            conds.append(or_(normalized.is_(None), normalized == 'SQ'))
        elif target_qualis == 'not_applicable':
            conds.append(normalized == 'NP')
        else:
            conds.append(normalized == target_qualis)

    unnested_stmt = select(
        func.unnest(a.c.researcher_ids).label('researcher_id'),
        a.c.citations_count,
    )
    if conds:
        unnested_stmt = unnested_stmt.where(*conds)
    unnested = unnested_stmt.subquery('qualis_sort_articles')

    metric_expr = (
        func.coalesce(func.sum(unnested.c.citations_count), 0)
        if sort_by == 'citations'
        else func.count()
    )
    agg = (
        select(
            unnested.c.researcher_id,
            metric_expr.label('metric'),
        )
        .group_by(unnested.c.researcher_id)
        .subquery('qualis_sort_agg')
    )
    stmt = stmt.outerjoin(agg, agg.c.researcher_id == r.c.researcher_id)
    return stmt, func.coalesce(agg.c.metric, 0)


def _apply_sorting(
    stmt: Select,
    sort: SortParams,
    filters: ResearcherFilter,
) -> Select:
    """Aplica ordenação determinística, por relevância, evidências ou
    métricas de artigos/Qualis. Empates são desfeitos por nome e id."""
    tsq = search_tsquery(filters)
    score = None
    if sort.sort_by == 'relevance' and tsq is not None:
        stmt, score = _relevance_score(stmt, filters, tsq)
    elif sort.sort_by == 'matches' and tsq is not None:
        stmt, score = _matches_score(stmt, filters)
    elif sort.sort_by in QUALIS_SORTS:
        stmt, score = _qualis_sort_score(stmt, sort.sort_by, filters)
    if score is not None:
        direction = score.desc() if sort.sort_order == 'desc' else score.asc()
        return stmt.order_by(
            direction, r.c.name.asc(), r.c.researcher_id.asc()
        )

    sort_col = SORTABLE.get(sort.sort_by, r.c.name)
    if sort.sort_order == 'desc':
        return (
            stmt.order_by(sort_col.desc())
            if sort_col is r.c.researcher_id
            else stmt.order_by(sort_col.desc(), r.c.researcher_id.desc())
        )

    return (
        stmt.order_by(sort_col.asc())
        if sort_col is r.c.researcher_id
        else stmt.order_by(sort_col.asc(), r.c.researcher_id.asc())
    )


async def fetch_researchers(
    session: AsyncSession,
    filters: ResearcherFilter,
    pagination: PaginationParams,
    sort: SortParams,
) -> tuple[list[ResearcherSummary], int]:
    """Consulta pesquisadores aplicando filtros, ordenação e paginação."""
    conditions = build_researcher_conditions(filters)

    # 1. Total de itens
    count_stmt = select(func.count(r.c.researcher_id))
    if conditions:
        count_stmt = count_stmt.where(and_(*conditions))
    total_items = (await session.execute(count_stmt)).scalar() or 0

    if total_items == 0:
        return [], 0

    # 2. Registros da página
    stmt = select(
        r.c.researcher_id,
        r.c.name,
        r.c.graduation,
        r.c.classification,
        r.c.lattes_update,
        *(r.c[field] for field in MV_COUNT_FIELDS),
    )
    if conditions:
        stmt = stmt.where(and_(*conditions))

    stmt = _apply_sorting(stmt, sort, filters)

    offset = max(0, (pagination.page - 1) * pagination.per_page)
    stmt = stmt.offset(offset).limit(pagination.per_page)

    result = await session.execute(stmt)
    rows = result.mappings().all()
    data = [
        ResearcherSummary(
            researcher_id=row['researcher_id'],
            name=row['name'],
            image=researcher_image_url(row['researcher_id']),
            graduation=row['graduation'],
            classification=row['classification'],
            lattes_update=row['lattes_update'],
            counts=ResearcherCounts.model_validate(dict(row)),
        )
        for row in rows
    ]

    return data, total_items


async def fetch_affiliations(
    session: AsyncSession,
    page_ids: list[UUID],
) -> dict[UUID, list[Affiliation]]:
    """Busca os vínculos institucionais dos pesquisadores da página."""
    if not page_ids:
        return {}

    ri = ResearcherInstitution
    stmt = (
        select(
            ri.researcher_id,
            ri.workload,
            ri.identity_territory,
            Institution.id,
            Institution.name,
            Institution.acronym,
            Institution.image,
            City.id.label('city_id'),
            City.name.label('city_name'),
        )
        .join(Institution, Institution.id == ri.institution_id)
        .outerjoin(City, City.id == ri.city_id)
        .where(ri.researcher_id.in_(page_ids))
        .order_by(Institution.name.asc(), Institution.id.asc())
    )

    affiliations: dict[UUID, list[Affiliation]] = {pid: [] for pid in page_ids}
    for row in (await session.execute(stmt)).mappings().all():
        city = None
        if row['city_id'] is not None:
            city = CityRef(id=row['city_id'], name=row['city_name'])
        affiliations[row['researcher_id']].append(
            Affiliation(
                institution=InstitutionRef.from_row(row),
                workload=row['workload'],
                identity_territory=row['identity_territory'],
                city=city,
            )
        )
    return affiliations


async def fetch_matches(
    session: AsyncSession,
    page_ids: list[UUID],
    filters: ResearcherFilter,
    limit: int = 3,
) -> dict[UUID, MatchesSummary]:
    """Evidências por pesquisador da página: as `limit` obras (ou o perfil)
    que mais casam com `q`, e a contagem por tipo. Usa as mesmas regras de
    obra da busca (`document_conditions`), incluindo anos e `source_type`."""
    tsq = search_tsquery(filters)
    if not page_ids or tsq is None:
        return {}

    doc_conds = [
        d.c.researcher_id.in_(page_ids),
        *document_conditions(filters),
    ]

    profile_candidates = select(
        r.c.researcher_id,
        literal('PROFILE').label('source_type'),
        r.c.researcher_id.label('source_id'),
        r.c.name.label('title'),
        null().cast(Integer).label('year_'),
        func.ts_rank(profile_vector_for(filters), tsq).label('rank'),
    ).where(
        r.c.researcher_id.in_(page_ids),
        profile_match(filters, tsq),
    )

    if not documents_count(filters):
        candidates = profile_candidates
    else:
        candidates = select(
            d.c.researcher_id,
            d.c.source_type,
            d.c.source_id,
            d.c.title,
            d.c.year_,
            func.ts_rank(d.c.search_vector, tsq).label('rank'),
        ).where(*doc_conds)
        if profile_counts(filters):
            candidates = union_all(candidates, profile_candidates)
    candidates = candidates.subquery()

    ranked = select(
        candidates,
        func
        .row_number()
        .over(
            partition_by=candidates.c.researcher_id,
            order_by=(candidates.c.rank.desc(), candidates.c.source_id),
        )
        .label('position'),
    ).subquery()

    snippet_source = func.coalesce(
        func.substring(OpenAlexArticle.abstract, 1, 2000), ranked.c.title, ''
    )
    items_stmt = (
        select(
            ranked.c.researcher_id,
            ranked.c.source_type,
            ranked.c.source_id,
            ranked.c.title,
            ranked.c.year_,
            func.ts_headline(
                literal_column("'pt_unaccent'::regconfig"),
                snippet_source,
                tsq,
                literal(HEADLINE_OPTIONS),
            ).label('snippet'),
        )
        .outerjoin(
            OpenAlexArticle, OpenAlexArticle.article_id == ranked.c.source_id
        )
        .where(ranked.c.position <= limit)
        .order_by(ranked.c.researcher_id, ranked.c.position)
    )
    items_rows = (await session.execute(items_stmt)).mappings().all()
    if documents_count(filters):
        counts_stmt = (
            select(d.c.researcher_id, d.c.source_type, func.count().label('n'))
            .where(*doc_conds)
            .group_by(d.c.researcher_id, d.c.source_type)
        )
        counts_rows = (await session.execute(counts_stmt)).mappings().all()
    else:
        counts_rows = []

    by_type_map: dict[UUID, dict[str, int]] = {pid: {} for pid in page_ids}
    for row in counts_rows:
        by_type_map[row['researcher_id']][from_db(row['source_type'])] = row[
            'n'
        ]

    items_map: dict[UUID, list[MatchItem]] = {pid: [] for pid in page_ids}
    for row in items_rows:
        items_map[row['researcher_id']].append(
            MatchItem(
                source_type=from_db(row['source_type']),
                source_id=row['source_id'],
                title=row['title'],
                year=row['year_'],
                **_snippet_fields(row['snippet']),
            )
        )

    return {
        pid: MatchesSummary(
            total=sum(by_type_map[pid].values()),
            by_type=by_type_map[pid],
            items=items_map[pid],
        )
        for pid in page_ids
    }


async def fetch_extra_counts(
    session: AsyncSession, page_ids: list[UUID]
) -> dict[UUID, dict[str, int]]:
    """Orientações e relatórios técnicos por pesquisador da página.

    Não estão em `researcher_production`, então são contados nas tabelas
    de origem (indexadas por `researcher_id`).
    """
    counts: dict[UUID, dict[str, int]] = {pid: {} for pid in page_ids}
    if not page_ids:
        return counts
    parts = [
        select(
            model.researcher_id.label('researcher_id'),
            literal(name).label('kind'),
            func.count().label('n'),
        )
        .where(model.researcher_id.in_(page_ids))
        .group_by(model.researcher_id)
        for name, model in (
            ('guidance', Guidance),
            ('reports', ResearchReport),
        )
    ]
    for row in (await session.execute(union_all(*parts))).mappings():
        counts[row['researcher_id']][row['kind']] = row['n']
    return counts


def _snippet_fields(marked: str | None) -> dict:
    if not marked:
        return {'snippet': None, 'highlights': []}
    snippet, highlights = parse_highlight(marked)
    return {'snippet': snippet, 'highlights': highlights}


async def fetch_qualis_counts(
    session: AsyncSession,
    page_ids: list[UUID],
    *,
    year_start: Optional[int] = None,
    year_end: Optional[int] = None,
) -> dict[UUID, QualisCountsSummary]:
    """Contagem de artigos canônicos por estrato Qualis e citações por
    pesquisador da página, opcionalmente filtrada por janela de anos."""
    result: dict[UUID, QualisCountsSummary] = {
        pid: QualisCountsSummary() for pid in page_ids
    }
    if not page_ids:
        return result

    a = mv_canonical_articles
    conds: list[ColumnElement[bool]] = [
        a.c.researcher_ids.op('&&')(
            cast(page_ids, ARRAY(PG_UUID(as_uuid=True)))
        )
    ]
    if year_start is not None:
        conds.append(a.c.year >= year_start)
    if year_end is not None:
        conds.append(a.c.year <= year_end)

    unnested = (
        select(
            func.unnest(a.c.researcher_ids).label('researcher_id'),
            a.c.qualis,
            a.c.citations_count,
        )
        .where(*conds)
        .subquery()
    )
    stmt = (
        select(
            unnested.c.researcher_id,
            unnested.c.qualis,
            func.count().label('n'),
            func.coalesce(func.sum(unnested.c.citations_count), 0).label(
                'citations'
            ),
        )
        .where(unnested.c.researcher_id.in_(page_ids))
        .group_by(unnested.c.researcher_id, unnested.c.qualis)
    )

    rows = (await session.execute(stmt)).mappings().all()
    for row in rows:
        summary = result[row['researcher_id']]
        key = qualis_key_from_db(row['qualis'])
        count = int(row['n'])
        summary.by_qualis[key] = summary.by_qualis.get(key, 0) + count
        summary.total += count
        summary.citations += int(row['citations'])
    return result
