"""Consultas da Fase 2: revistas, bolsistas, termos e indicadores."""

from typing import Optional
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Float,
    Table,
    cast,
    exists,
    func,
    literal_column,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from simcc.core.db.models.graduate_program import (
    GraduateProgram,
    GraduateProgramResearcher,
)
from simcc.core.db.models.institution import Institution, PeriodicalMagazine
from simcc.core.db.models.production import Foment
from simcc.core.db.models.researcher import Researcher
from simcc.core.db.models.researcher_institution import ResearcherInstitution
from simcc.core.stopwords import STOPWORDS
from simcc.v2.repositories import search_tables
from simcc.v2.repositories.production_repo import build_production_conditions
from simcc.v2.repositories.researcher_facets_repo import rank_facet_values
from simcc.v2.schemas.indicators import (
    GeneralMetrics,
    Magazine,
    MagazineFilter,
    MagazineSort,
    Scholarship,
    ScholarshipFilter,
    ScholarshipSort,
    SeriesPoint,
    Term,
    TermsFilter,
)
from simcc.v2.schemas.params import PaginationParams
from simcc.v2.schemas.production import ProductionBaseFilter
from simcc.v2.schemas.qualis import qualis_from_db, qualis_to_db
from simcc.v2.schemas.researcher import FacetResult

# Palavras com até este tamanho ficam fora da nuvem de termos
MIN_TERM_LENGTH = 3
_TERM_CANDIDATE_FACTOR = 2
_MAX_TERM_CANDIDATES = 200
_MIN_PLURAL_SUFFIX_LEN = 5
_MIN_S_PLURAL_LEN = 4

# Tabela canônica de cada tipo de produção
PRODUCTION_TABLES: dict[str, Table] = {
    'article': search_tables.mv_canonical_articles,
    'book': search_tables.mv_canonical_books,
    'book_chapter': search_tables.mv_canonical_book_chapters,
    'software': search_tables.mv_canonical_software,
    'patent': search_tables.mv_canonical_patents,
    'event': search_tables.mv_canonical_events,
    'research_project': search_tables.mv_canonical_research_projects,
    'brand': search_tables.mv_canonical_brands,
    'guidance': search_tables.mv_canonical_guidance,
    'report': search_tables.mv_canonical_reports,
    'magazine_text': search_tables.mv_canonical_magazine_texts,
    'event_work': search_tables.mv_canonical_event_works,
}


async def _page(session, stmt, count_stmt, pagination: PaginationParams):
    total = (await session.execute(count_stmt)).scalar() or 0
    if total == 0:
        return [], 0
    offset = (pagination.page - 1) * pagination.per_page
    rows = (
        (await session.execute(stmt.offset(offset).limit(pagination.per_page)))
        .mappings()
        .all()
    )
    return rows, total


def _ordered(column, order: str):
    return (column.desc() if order == 'desc' else column.asc()).nulls_last()


# =========================================================================
# Revistas
# =========================================================================

m = PeriodicalMagazine


def _magazine_conditions(
    filters: MagazineFilter, exclude: frozenset[str] = frozenset()
) -> list[ColumnElement]:
    conds = []
    if filters.q and filters.q.strip():
        conds.append(m.name.ilike(f'%{filters.q.strip()}%'))
    if filters.issn and 'issn' not in exclude:
        conds.append(m.issn.in_(filters.issn))
    if filters.qualis and 'qualis' not in exclude:
        db_values = [qualis_to_db(v) for v in filters.qualis]
        qualis_cond = m.qualis.in_(db_values)
        if 'not_rated' in filters.qualis:
            qualis_cond = or_(
                qualis_cond, m.qualis.is_(None), func.trim(m.qualis) == ''
            )
        conds.append(qualis_cond)
    return conds


def _jcr_number():
    """JCR textual como número (vírgula decimal); inválido vira NULL."""
    text_value = func.replace(func.trim(m.jcr), ',', '.')
    return cast(
        func.nullif(func.substring(text_value, r'^\d+(?:\.\d+)?$'), ''),
        Float,
    )


async def fetch_magazines(
    session: AsyncSession,
    filters: MagazineFilter,
    pagination: PaginationParams,
    sort: MagazineSort,
) -> tuple[list[Magazine], int]:
    conds = _magazine_conditions(filters)
    sort_col = _jcr_number() if sort.sort_by == 'jcr' else m.name
    stmt = (
        select(m)
        .where(*conds)
        .order_by(_ordered(sort_col, sort.sort_order), m.id)
    )
    count_stmt = select(func.count(m.id)).where(*conds)
    total = (await session.execute(count_stmt)).scalar() or 0
    if total == 0:
        return [], 0
    offset = (pagination.page - 1) * pagination.per_page
    rows = (
        await session.execute(stmt.offset(offset).limit(pagination.per_page))
    ).scalars()
    return [_magazine(row) for row in rows], total


def _magazine(row: PeriodicalMagazine) -> Magazine:
    return Magazine.model_validate({
        'id': row.id,
        'name': row.name,
        'issn': row.issn,
        'qualis': row.qualis,
        'jcr': row.jcr,
        'jcr_link': row.jcr_link,
        'reference_period': row.reference_period,
    })


async def fetch_magazine(
    session: AsyncSession, magazine_id: UUID
) -> Optional[Magazine]:
    row = await session.get(PeriodicalMagazine, magazine_id)
    return _magazine(row) if row is not None else None


async def fetch_magazine_facets(
    session: AsyncSession,
    filters: MagazineFilter,
    requested: list[str],
    limit: int,
) -> dict[str, FacetResult]:
    facets = {}
    if 'qualis' in requested:
        normalized_qualis = func.coalesce(
            func.nullif(func.trim(m.qualis), ''), 'SQ'
        )
        pairs = select(m.id, normalized_qualis.label('value')).where(
            *_magazine_conditions(filters, frozenset({'qualis'})),
        )
        facet = await rank_facet_values(
            session,
            pairs,
            selected=[qualis_to_db(v) for v in filters.qualis],
            limit=limit,
        )
        items = []
        for item in facet.items:
            value = qualis_from_db(item.value)
            if value is None:
                facet.total -= 1
                continue
            item.value = item.label = value
            items.append(item)
        facet.items = items
        facet.param = 'qualis'
        facets['qualis'] = facet
    return facets


# =========================================================================
# Bolsistas
# =========================================================================

f = Foment
_SCHOLARSHIP_COLUMNS = {
    'modality': f.modality_name,
    'category_level': f.category_level_code,
}


def _scholarship_conditions(
    filters: ScholarshipFilter, exclude: frozenset[str] = frozenset()
) -> list[ColumnElement]:
    conds = []
    if filters.researcher_id:
        conds.append(f.researcher_id.in_(filters.researcher_id))
    if filters.institution_id and 'institution_id' not in exclude:
        ri = ResearcherInstitution
        conds.append(
            exists().where(
                ri.researcher_id == f.researcher_id,
                ri.institution_id.in_(filters.institution_id),
            )
        )
    if filters.graduate_program_id and 'graduate_program_id' not in exclude:
        gpr = GraduateProgramResearcher
        conds.append(
            exists().where(
                gpr.researcher_id == f.researcher_id,
                gpr.graduate_program_id.in_(filters.graduate_program_id),
            )
        )
    for field, column in _SCHOLARSHIP_COLUMNS.items():
        values = getattr(filters, field)
        if values and field not in exclude:
            conds.append(column.in_(values))
    return conds


async def fetch_scholarships(
    session: AsyncSession,
    filters: ScholarshipFilter,
    pagination: PaginationParams,
    sort: ScholarshipSort,
) -> tuple[list[Scholarship], int]:
    r = Researcher
    conds = _scholarship_conditions(filters)
    sort_col = {
        'researcher_name': r.name,
        'modality': f.modality_name,
        'category_level': f.category_level_code,
    }[sort.sort_by]
    stmt = (
        select(f, r.name.label('researcher_name'))
        .join(r, r.id == f.researcher_id)
        .where(*conds)
        .order_by(_ordered(sort_col, sort.sort_order), r.name, f.id)
    )
    count_stmt = select(func.count(f.id)).where(*conds)
    rows, total = await _page(session, stmt, count_stmt, pagination)
    data = [
        Scholarship(
            id=row['Foment'].id,
            researcher={
                'id': row['Foment'].researcher_id,
                'name': row['researcher_name'],
            },
            modality=row['Foment'].modality_name,
            category_level=row['Foment'].category_level_code,
            call_title=row['Foment'].call_title,
            funding_program=row['Foment'].funding_program_name,
            institute=row['Foment'].institute_name,
            aid_quantity=row['Foment'].aid_quantity,
            scholarship_quantity=row['Foment'].scholarship_quantity,
        )
        for row in rows
    ]
    return data, total


async def fetch_scholarship_facets(
    session: AsyncSession,
    filters: ScholarshipFilter,
    requested: list[str],
    limit: int,
) -> dict[str, FacetResult]:
    facets = {}
    for name in requested:
        if name == 'institution':
            ri = ResearcherInstitution
            pairs = (
                select(f.id, ri.institution_id.label('value'))
                .join(ri, ri.researcher_id == f.researcher_id)
                .where(
                    ri.institution_id.isnot(None),
                    *_scholarship_conditions(
                        filters, frozenset({'institution_id'})
                    ),
                )
            )
            facet = await rank_facet_values(
                session,
                pairs,
                selected=filters.institution_id,
                limit=limit,
                entity=Institution,
                entity_id=Institution.id,
            )
            facet.param = 'institution_id'
        elif name == 'graduate_program':
            gpr = GraduateProgramResearcher
            pairs = (
                select(f.id, gpr.graduate_program_id.label('value'))
                .join(gpr, gpr.researcher_id == f.researcher_id)
                .where(
                    gpr.graduate_program_id.isnot(None),
                    *_scholarship_conditions(
                        filters, frozenset({'graduate_program_id'})
                    ),
                )
            )
            facet = await rank_facet_values(
                session,
                pairs,
                selected=filters.graduate_program_id,
                limit=limit,
                entity=GraduateProgram,
                entity_id=GraduateProgram.graduate_program_id,
            )
            facet.param = 'graduate_program_id'
        else:
            column = _SCHOLARSHIP_COLUMNS[name]
            pairs = select(f.id, column.label('value')).where(
                column.isnot(None),
                *_scholarship_conditions(filters, frozenset({name})),
            )
            facet = await rank_facet_values(
                session, pairs, selected=getattr(filters, name), limit=limit
            )
            facet.param = name
        facets[name] = facet
    return facets


# =========================================================================
# Termos do pesquisador
# =========================================================================


def _singular_candidates(term: str) -> tuple[str, ...]:
    """Possíveis formas no singular (PT/EN) de um termo sem acento."""
    candidates: list[str] = []
    if term.endswith('oes') and len(term) > _MIN_PLURAL_SUFFIX_LEN:
        candidates.append(f'{term[:-3]}ao')
    if term.endswith('ais') and len(term) > _MIN_PLURAL_SUFFIX_LEN:
        candidates.append(f'{term[:-3]}al')
    if term.endswith('eis') and len(term) > _MIN_PLURAL_SUFFIX_LEN:
        candidates.append(f'{term[:-3]}el')
    if term.endswith('ois') and len(term) > _MIN_PLURAL_SUFFIX_LEN:
        candidates.append(f'{term[:-3]}ol')
    if term.endswith('es') and len(term) > _MIN_PLURAL_SUFFIX_LEN:
        candidates.append(term[:-2])
    if (
        term.endswith('s')
        and not term.endswith('ss')
        and len(term) > _MIN_S_PLURAL_LEN
    ):
        candidates.append(term[:-1])
    return tuple(candidates)


def _fold_plurals(rows, limit: int) -> list[Term]:
    """Agrupa pares singular/plural nos candidatos sem custo SQL.

    Só agrupa quando a forma no singular também aparece nos candidatos,
    preservando palavras sempre no plural (ex.: dados, campus).
    """
    by_term: dict[str, tuple[str, int, int]] = {}
    for row in rows:
        term = str(row['term'])
        label = str(row['label'])
        freq = int(row['n'])
        by_term[term] = (label, freq, freq)

    merged: dict[str, tuple[str, int, int]] = {}
    for term, (label, freq, best_freq) in by_term.items():
        target = term
        for cand in _singular_candidates(term):
            if cand in by_term:
                target = cand
                break
        if target in merged:
            cur_label, cur_total, cur_best = merged[target]
            new_total = cur_total + freq
            if best_freq > cur_best or (
                best_freq == cur_best and label < cur_label
            ):
                merged[target] = (label, new_total, best_freq)
            else:
                merged[target] = (cur_label, new_total, cur_best)
        else:
            merged[target] = (label, freq, best_freq)

    ordered = sorted(merged.items(), key=lambda item: (-item[1][1], item[0]))
    return [
        Term(term=term, label=label, frequency=total)
        for term, (label, total, _) in ordered[:limit]
    ]


async def fetch_terms(
    session: AsyncSession,
    filters: TermsFilter,
    limit: int,
) -> list[Term]:
    """Palavras mais frequentes nos títulos das produções do escopo.

    Cada obra canônica conta uma vez por palavra. Palavras com até 3 letras
    e stopwords (incluindo stopwords acadêmicas) ficam de fora. Devolve
    `label` com a grafia acentuada mais frequente em uma única passada de
    `to_tsvector`.
    """
    prod_filters = ProductionBaseFilter(
        institution_id=filters.institution_id,
        graduate_program_id=filters.graduate_program_id,
        researcher_id=filters.researcher_id,
        year_start=filters.year_start,
        year_end=filters.year_end,
        collection=filters.collection,
    )
    selected_tables = (
        [PRODUCTION_TABLES[k] for k in dict.fromkeys(filters.source_type)]
        if filters.source_type
        else list(PRODUCTION_TABLES.values())
    )
    title_queries = [
        select(table.c.title.label('title')).where(
            table.c.title.isnot(None),
            *build_production_conditions(table, prod_filters),
        )
        for table in selected_tables
    ]
    titles = (
        title_queries[0].subquery()
        if len(title_queries) == 1
        else union_all(*title_queries).subquery()
    )
    raw_tokens = select(
        func.unnest(
            func.tsvector_to_array(
                func.to_tsvector(
                    literal_column("'simple'::regconfig"),
                    func.lower(titles.c.title),
                )
            )
        ).label('raw_tok')
    ).subquery()
    raw_counts = (
        select(
            func.unaccent(raw_tokens.c.raw_tok).label('term'),
            raw_tokens.c.raw_tok.label('label'),
            func.count().label('n'),
        )
        .where(
            func.char_length(raw_tokens.c.raw_tok) > MIN_TERM_LENGTH,
            ~raw_tokens.c.raw_tok.op('~')(r'^\d+$'),
        )
        .group_by(
            func.unaccent(raw_tokens.c.raw_tok),
            raw_tokens.c.raw_tok,
        )
        .subquery()
    )
    total_freq = func.sum(raw_counts.c.n).label('n')
    best_label = func.array_agg(
        aggregate_order_by(
            raw_counts.c.label,
            raw_counts.c.n.desc(),
            raw_counts.c.label.asc(),
        )
    )[1].label('label')
    candidate_limit = min(limit * _TERM_CANDIDATE_FACTOR, _MAX_TERM_CANDIDATES)
    stmt = (
        select(raw_counts.c.term, best_label, total_freq)
        .where(raw_counts.c.term.notin_(list(STOPWORDS)))
        .group_by(raw_counts.c.term)
        .order_by(total_freq.desc(), raw_counts.c.term)
        .limit(candidate_limit)
    )
    rows = (await session.execute(stmt)).mappings().all()
    return _fold_plurals(rows, limit)


async def fetch_researcher_terms(
    session: AsyncSession, researcher_id: UUID, limit: int
) -> list[Term]:
    """Palavras mais frequentes nos títulos das produções do pesquisador."""
    return await fetch_terms(
        session, TermsFilter(researcher_id=[researcher_id]), limit
    )


# =========================================================================
# Indicadores
# =========================================================================


ALLOWED_GROUP_BY: dict[str, tuple[str, ...]] = {
    'article': ('qualis',),
    'guidance': ('nature', 'status'),
    'event': ('nature', 'type_participation'),
    'research_project': ('status', 'nature'),
}


async def fetch_production_series(
    session: AsyncSession,
    kind: str,
    filters: ProductionBaseFilter,
    group_by: Optional[str] = None,
) -> list[SeriesPoint]:
    """Quantidade de produções por ano, com os filtros das listagens.

    Quando `group_by` é informado, agrega também a contagem por valor da
    dimensão solicitada em `SeriesPoint.groups`.
    """
    table = PRODUCTION_TABLES[kind]
    period_col = (
        table.c.start_year if kind == 'research_project' else table.c.year
    )
    conditions = [
        period_col.isnot(None),
        *build_production_conditions(table, filters, frozenset()),
    ]

    if group_by is None:
        stmt = (
            select(period_col.label('period'), func.count().label('n'))
            .where(*conditions)
            .group_by(period_col)
            .order_by(period_col)
        )
        rows = (await session.execute(stmt)).mappings().all()
        return [
            SeriesPoint(period=row['period'], value=row['n']) for row in rows
        ]

    group_col = table.c[group_by]
    stmt = (
        select(
            period_col.label('period'),
            group_col.label('group_val'),
            func.count().label('n'),
        )
        .where(*conditions)
        .group_by(period_col, group_col)
        .order_by(period_col, group_col)
    )
    rows = (await session.execute(stmt)).mappings().all()

    by_period: dict[int, tuple[int, dict[str, int]]] = {}
    for row in rows:
        period = row['period']
        count = row['n']
        total, groups = by_period.setdefault(period, (0, {}))
        total += count

        raw_val = row['group_val']
        if group_by == 'qualis':
            key = qualis_from_db(raw_val)
        elif raw_val:
            key = str(raw_val)
        else:
            key = None

        if key is not None and count > 0:
            groups[key] = groups.get(key, 0) + count

        by_period[period] = (total, groups)

    return [
        SeriesPoint(period=period, value=total, groups=groups)
        for period, (total, groups) in by_period.items()
    ]


async def fetch_general_metrics(session: AsyncSession) -> GeneralMetrics:
    """Contagem única de produções (MVs canônicas) e pesquisadores."""
    stmt = select(
        select(func.count())
        .select_from(search_tables.mv_canonical_articles)
        .scalar_subquery()
        .label('articles'),
        select(func.count())
        .select_from(search_tables.mv_canonical_books)
        .scalar_subquery()
        .label('books'),
        select(func.count())
        .select_from(search_tables.mv_canonical_book_chapters)
        .scalar_subquery()
        .label('book_chapters'),
        select(func.count())
        .select_from(search_tables.mv_canonical_event_works)
        .scalar_subquery()
        .label('work_in_event'),
        select(func.count())
        .select_from(search_tables.mv_canonical_patents)
        .scalar_subquery()
        .label('patents'),
        select(func.count())
        .select_from(search_tables.mv_canonical_software)
        .scalar_subquery()
        .label('software'),
        select(func.count())
        .select_from(search_tables.mv_canonical_brands)
        .scalar_subquery()
        .label('brands'),
        select(func.count())
        .select_from(Researcher)
        .scalar_subquery()
        .label('researchers'),
    )
    row = (await session.execute(stmt)).mappings().one()
    return GeneralMetrics(**row)
