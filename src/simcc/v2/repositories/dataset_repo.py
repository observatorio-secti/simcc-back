"""Compilador `DatasetSpec` -> SQLAlchemy Core (construtor de tabelas).

Contrato em `docs/construtor-de-tabelas.md`. Regras:

- Métricas vêm sempre das `mv_canonical_<tipo>`, nunca de
  `researcher_production`.
- Grão `researcher`: contagem das canônicas em que a pessoa está em
  `researcher_ids` (`unnest`), uma subconsulta agregada por tipo ligada por
  LEFT JOIN.
- Grãos coletivos: `COUNT(DISTINCT canonical_id)` das canônicas com algum
  membro em `researcher_ids`. Membro sem pesquisador só entra em
  `members_total`, e apenas sem filtro de pesquisador além de `collection`.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, NamedTuple, Optional

from sqlalchemy import (
    ColumnElement,
    Date,
    Select,
    Table,
    and_,
    any_,
    case,
    cast,
    func,
    literal,
    null,
    or_,
    select,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by, array
from sqlalchemy.ext.asyncio import AsyncSession

from simcc.core.db.models.graduate_program import (
    GraduateProgram,
    GraduateProgramMember,
)
from simcc.core.db.models.institution import Institution
from simcc.core.db.models.location import City
from simcc.core.db.models.research_group import (
    ResearchGroup,
    ResearchGroupResearcher,
)
from simcc.core.db.models.researcher import Researcher
from simcc.core.db.models.researcher_institution import ResearcherInstitution
from simcc.v2.repositories import search_tables as st
from simcc.v2.repositories.researcher_filters import (
    build_researcher_conditions,
)
from simcc.v2.schemas.dataset import CatalogColumn, CellValue, DatasetSpec
from simcc.v2.schemas.filters import ResearcherFilter
from simcc.v2.services.dataset_catalog import METRICS

r = st.mv_researcher_search
researcher_t: Table = Researcher.__table__
institution_t: Table = Institution.__table__
city_t: Table = City.__table__
gp_t: Table = GraduateProgram.__table__
gpm_t: Table = GraduateProgramMember.__table__
rg_t: Table = ResearchGroup.__table__
rgr_t: Table = ResearchGroupResearcher.__table__
ri_t: Table = ResearcherInstitution.__table__

CANONICAL: dict[str, Table] = {
    'articles': st.mv_canonical_articles,
    'books': st.mv_canonical_books,
    'book_chapters': st.mv_canonical_book_chapters,
    'patents': st.mv_canonical_patents,
    'software': st.mv_canonical_software,
    'brands': st.mv_canonical_brands,
    'events': st.mv_canonical_events,
    'event_works': st.mv_canonical_event_works,
    'research_projects': st.mv_canonical_research_projects,
    'guidance': st.mv_canonical_guidance,
    'reports': st.mv_canonical_reports,
    'magazine_texts': st.mv_canonical_magazine_texts,
}
KIND_SOURCE = {
    'article': 'articles',
    'book': 'books',
    'book_chapter': 'book_chapters',
    'patent': 'patents',
    'software': 'software',
    'brand': 'brands',
    'event': 'events',
    'event_work': 'event_works',
    'research_project': 'research_projects',
    'guidance': 'guidance',
    'report': 'reports',
    'magazine_text': 'magazine_texts',
}
# Campos de `DatasetFilters` que definem pesquisadores (além de `collection`)
_RESEARCHER_FIELDS = (
    'institution_id',
    'graduate_program_id',
    'research_group_id',
    'city_code',
    'identity_territory',
    'graduation',
    'area',
    'modality',
)
_NOT_RATED = ('SQ', 'NP')


@dataclass
class CompiledDataset:
    rows: Select
    count: Select
    keys: list[str]


# =========================================================================
# Filtros
# =========================================================================


def _has_researcher_filter(
    spec: DatasetSpec, skip: Optional[str] = None
) -> bool:
    return any(
        getattr(spec.filters, f) for f in _RESEARCHER_FIELDS if f != skip
    )


def _scope(spec: DatasetSpec, skip: Optional[str] = None) -> Select:
    """Ids dos pesquisadores que passam nos filtros de pesquisador.

    `skip` omite o filtro que, no grão coletivo, já restringe as linhas."""
    f = spec.filters
    values = {
        field: [] if field == skip else getattr(f, field)
        for field in ('institution_id', 'city_code', 'identity_territory')
        + ('graduation', 'area', 'modality')
    }
    rf = ResearcherFilter(collection=list(f.collection), **values)
    conditions = build_researcher_conditions(rf)
    if f.graduate_program_id and skip != 'graduate_program_id':
        conditions.append(
            r.c.researcher_id.in_(
                select(gpm_t.c.researcher_id).where(
                    gpm_t.c.graduate_program_id.in_(f.graduate_program_id)
                )
            )
        )
    if f.research_group_id and skip != 'research_group_id':
        conditions.append(
            r.c.researcher_id.in_(
                select(rgr_t.c.researcher_id).where(
                    rgr_t.c.research_group_id.in_(f.research_group_id)
                )
            )
        )
    return select(r.c.researcher_id).where(and_(*conditions))


def _window(
    year: ColumnElement, spec: DatasetSpec
) -> list[ColumnElement[bool]]:
    w = spec.window
    conditions = []
    if w.year_start is not None:
        conditions.append(year >= w.year_start)
    if w.year_end is not None:
        conditions.append(year <= w.year_end)
    return conditions


def _not_rated(qualis: ColumnElement) -> ColumnElement[bool]:
    return or_(qualis.in_(_NOT_RATED), qualis.is_(None), qualis == '')  # noqa: PLC1901


def _qualis_condition(
    qualis: ColumnElement, values: list[str]
) -> ColumnElement[bool]:
    """`SQ` cobre SQ, NP, nulo e vazio."""
    conditions = []
    explicit = [v for v in values if v != 'SQ']
    if explicit:
        conditions.append(qualis.in_(explicit))
    if 'SQ' in values:
        conditions.append(_not_rated(qualis))
    return or_(*conditions)


# =========================================================================
# Expressões auxiliares
# =========================================================================


def _list_of(value: ColumnElement, *where: ColumnElement) -> ColumnElement:
    """Subconsulta correlacionada: lista ordenada e sem repetição."""
    return (
        select(func.array_agg(aggregate_order_by(value.distinct(), value)))
        .where(*where)
        .scalar_subquery()
    )


def _text_of(value: ColumnElement, *where: ColumnElement) -> ColumnElement:
    return func.array_to_string(_list_of(value, *where), literal('; '))


def _institution_label() -> ColumnElement:
    return func.coalesce(institution_t.c.acronym, institution_t.c.name)


def _authors(c: Table) -> ColumnElement:
    element = func.jsonb_array_elements(
        c.c.platform_authors, type_=JSONB
    ).column_valued('author')
    name = element['name'].astext
    return select(
        func.array_agg(aggregate_order_by(name, name))
    ).scalar_subquery()


def _canonical_institutions(c: Table) -> ColumnElement:
    return _list_of(
        _institution_label(),
        institution_t.c.id == any_(c.c.institution_ids),
    )


def _canonical_programs(c: Table) -> ColumnElement:
    return _list_of(
        gp_t.c.name,
        gp_t.c.graduate_program_id == any_(c.c.graduate_program_ids),
    )


# =========================================================================
# Métricas (subconsultas agregadas por tipo canônico)
# =========================================================================


def _aggregates(
    keys: list[str], qualis: ColumnElement, citations: ColumnElement
) -> dict[str, ColumnElement]:
    """Agregados por chave de métrica sobre canônicas já deduplicadas."""
    aggregates: dict[str, ColumnElement] = {}
    for key in keys:
        if key == 'articles_not_rated':
            aggregates[key] = func.count().filter(_not_rated(qualis))
        elif key.startswith('articles_'):
            stratum = key.removeprefix('articles_').upper()
            aggregates[key] = func.count().filter(qualis == stratum)
        elif key == 'citations':
            aggregates[key] = func.coalesce(func.sum(citations), 0)
        else:
            aggregates[key] = func.count()
    return aggregates


def _metric_subquery(
    source: str,
    keys: list[str],
    spec: DatasetSpec,
    members: Optional[Any],
):
    """`entity_id` + uma coluna por métrica. Sem `members`, a entidade é o
    próprio pesquisador; com `members` (`entity_id`, `researcher_id`), conta
    canônicas distintas por entidade."""
    c = CANONICAL[source]
    researcher = func.unnest(c.c.researcher_ids).column_valued(
        'rid', joins_implicitly=True
    )
    where = _window(c.c.year, spec)
    if members is None:
        aggregates = _aggregates(
            keys,
            c.c.qualis if source == 'articles' else null(),
            c.c.citations_count if source == 'articles' else null(),
        )
        return (
            select(
                researcher.label('entity_id'),
                *[agg.label(k) for k, agg in aggregates.items()],
            )
            .select_from(c)
            .where(*where)
            .group_by(researcher)
            .subquery()
        )
    columns = [members.c.entity_id, c.c.canonical_id]
    if source == 'articles':
        columns += [c.c.qualis, c.c.citations_count]
    authors = (
        func
        .unnest(c.c.researcher_ids)
        .table_valued('rid')
        .render_derived()
        .lateral('authors')
    )
    distinct = (
        select(*columns)
        .select_from(c)
        .join(authors, true())
        .join(members, members.c.researcher_id == authors.c.rid)
        .where(*where)
        .distinct()
        .subquery()
    )
    aggregates = _aggregates(
        keys,
        distinct.c.qualis if source == 'articles' else null(),
        distinct.c.citations_count if source == 'articles' else null(),
    )
    return (
        select(
            distinct.c.entity_id,
            *[agg.label(k) for k, agg in aggregates.items()],
        )
        .group_by(distinct.c.entity_id)
        .subquery()
    )


def _with_metrics(
    entity: Any,
    entity_key: ColumnElement,
    keys: list[str],
    spec: DatasetSpec,
    members: Optional[Any],
) -> tuple[Any, dict[str, ColumnElement]]:
    """Liga as subconsultas de métrica à entidade (LEFT JOIN) e devolve
    `chave -> expressão` com 0 para linhas sem produção."""
    sources: dict[str, list[str]] = {}
    for key in keys:
        sources.setdefault(METRICS[key][2], []).append(key)
    exprs: dict[str, ColumnElement] = {}
    for source, source_keys in sources.items():
        sub = _metric_subquery(source, source_keys, spec, members)
        entity = entity.outerjoin(sub, sub.c.entity_id == entity_key)
        for key in source_keys:
            exprs[key] = func.coalesce(sub.c[key], 0)
    return entity, exprs


# =========================================================================
# Grão researcher
# =========================================================================


def _researcher_attributes() -> dict[str, ColumnElement]:
    rid = r.c.researcher_id
    return {
        'name': r.c.name,
        'lattes_id': researcher_t.c.lattes_id,
        'orcid': researcher_t.c.orcid,
        'graduation': r.c.graduation,
        'classification': r.c.classification,
        'institutions': _list_of(
            _institution_label(),
            institution_t.c.id == any_(r.c.institution_ids),
        ),
        'graduate_programs': _list_of(
            gp_t.c.name,
            gp_t.c.graduate_program_id == gpm_t.c.graduate_program_id,
            gpm_t.c.researcher_id == rid,
        ),
        'research_groups': _list_of(
            rg_t.c.name,
            rg_t.c.id == rgr_t.c.research_group_id,
            rgr_t.c.researcher_id == rid,
        ),
        'city': _text_of(
            city_t.c.name,
            city_t.c.id == ri_t.c.city_id,
            ri_t.c.researcher_id == rid,
        ),
        'identity_territories': r.c.identity_territories,
        'collections': r.c.collection_slugs,
        'lattes_updated_at': cast(r.c.lattes_update, Date),
    }


def _compile_researcher(spec: DatasetSpec, keys: list[str]):
    attributes = _researcher_attributes()
    entity: Any = r.join(researcher_t, researcher_t.c.id == r.c.researcher_id)
    where = [r.c.researcher_id.in_(_scope(spec))]
    metric_keys = [k for k in keys if k in METRICS]
    entity, metrics = _with_metrics(
        entity, r.c.researcher_id, metric_keys, spec, None
    )
    exprs = {k: attributes[k] for k in keys if k in attributes} | metrics
    count = select(func.count()).select_from(r).where(*where)
    return entity, exprs, where, count, [r.c.name.asc(), r.c.researcher_id]


# =========================================================================
# Grãos coletivos
# =========================================================================


def _members(table: Table, entity_col: str, scope: Select):
    """Subconsulta `entity_id`, `researcher_id` dos membros com currículo
    que passam nos filtros de pesquisador."""
    return (
        select(
            table.c[entity_col].label('entity_id'),
            table.c.researcher_id,
        )
        .where(table.c.researcher_id.in_(scope))
        .subquery('members')
    )


def _stats(table: Table, entity_col: str, scope: Select, unlinked: bool):
    """`members_total` e `members_linked` por entidade."""
    scoped = table.c.researcher_id.in_(scope)
    counted = (
        or_(scoped, table.c.researcher_id.is_(None)) if unlinked else scoped
    )
    return (
        select(
            table.c[entity_col].label('entity_id'),
            func.count().filter(counted).label('members_total'),
            func.count().filter(scoped).label('members_linked'),
        )
        .group_by(table.c[entity_col])
        .subquery('stats')
    )


def _program_attributes() -> dict[str, ColumnElement]:
    return {
        'name': gp_t.c.name,
        'acronym': gp_t.c.acronym,
        'institution': select(_institution_label())
        .where(institution_t.c.id == gp_t.c.institution_id)
        .scalar_subquery(),
        'area': gp_t.c.area,
        'modality': gp_t.c.modality,
        'rating': gp_t.c.rating,
        'code': gp_t.c.code,
    }


def _group_attributes() -> dict[str, ColumnElement]:
    return {
        'name': rg_t.c.name,
        'institution': func.coalesce(
            rg_t.c.institution_name, rg_t.c.institution
        ),
        'area': rg_t.c.area,
        'leaders': func.array_remove(
            array([rg_t.c.first_leader, rg_t.c.second_leader]), null()
        ),
    }


class _Collective(NamedTuple):
    """Como um grão coletivo liga entidade e membros."""

    table: Table
    pk: ColumnElement
    name: ColumnElement
    attributes: dict[str, ColumnElement]
    member_table: Table
    member_col: str
    row_ids: list
    skip: str  # filtro de pesquisador que já restringe as linhas


def _collective_setup(spec: DatasetSpec) -> _Collective:
    f = spec.filters
    if spec.grain == 'graduate_program':
        return _Collective(
            gp_t,
            gp_t.c.graduate_program_id,
            gp_t.c.name,
            _program_attributes(),
            gpm_t,
            'graduate_program_id',
            f.graduate_program_id,
            'graduate_program_id',
        )
    if spec.grain == 'institution':
        return _Collective(
            institution_t,
            institution_t.c.id,
            institution_t.c.name,
            {
                'name': institution_t.c.name,
                'acronym': institution_t.c.acronym,
            },
            ri_t,
            'institution_id',
            f.institution_id,
            'institution_id',
        )
    return _Collective(
        rg_t,
        rg_t.c.id,
        rg_t.c.name,
        _group_attributes(),
        rgr_t,
        'research_group_id',
        f.research_group_id,
        'research_group_id',
    )


def _compile_collective(spec: DatasetSpec, keys: list[str]):
    g = _collective_setup(spec)
    scope = _scope(spec, g.skip)
    where = [g.pk.in_(g.row_ids)] if g.row_ids else []
    entity: Any = g.table
    exprs = {k: g.attributes[k] for k in keys if k in g.attributes}

    if 'members_total' in keys or 'members_linked' in keys:
        unlinked = (
            spec.grain == 'graduate_program'
            and not _has_researcher_filter(spec, g.skip)
        )
        stats = _stats(g.member_table, g.member_col, scope, unlinked)
        entity = entity.outerjoin(stats, stats.c.entity_id == g.pk)
        for key in ('members_total', 'members_linked'):
            if key in keys:
                exprs[key] = func.coalesce(stats.c[key], 0)

    metric_keys = [k for k in keys if k in METRICS]
    if metric_keys:
        members = _members(g.member_table, g.member_col, scope)
        entity, metrics = _with_metrics(
            entity, g.pk, metric_keys, spec, members
        )
        exprs |= metrics
    count = select(func.count()).select_from(g.table).where(*where)
    return entity, exprs, where, count, [g.name.asc(), g.pk]


# =========================================================================
# Grão production
# =========================================================================

_KIND_COLUMNS: dict[str, dict[str, str]] = {
    'article': {
        'doi': 'doi',
        'qualis': 'qualis',
        'magazine': 'magazine_name',
        'issn': 'issn',
        'jcr': 'jcr',
        'citations': 'citations_count',
    },
    'book': {'doi': 'doi', 'isbn': 'isbn', 'publisher': 'publishing_company'},
    'book_chapter': {
        'doi': 'doi',
        'isbn': 'isbn',
        'publisher': 'publishing_company',
        'book_title': 'book_title',
    },
    'patent': {'patent_code': 'code', 'category': 'category'},
    'software': {'platform': 'platform'},
    'event': {
        'event_name': 'event_name',
        'participation': 'form_participation',
        'nature': 'nature',
    },
    'event_work': {
        'event_name': 'event_name',
        'isbn': 'isbn',
        'nature': 'nature',
    },
    'research_project': {
        'nature': 'nature',
        'status': 'status',
        'start_year': 'start_year',
        'end_year': 'end_year',
        'agency': 'agency_name',
    },
    'guidance': {'nature': 'nature', 'status': 'status'},
    'brand': {'nature': 'nature'},
    'magazine_text': {'nature': 'nature'},
}


def _production_attributes(spec: DatasetSpec, c: Table):
    attributes: dict[str, ColumnElement] = {
        'title': c.c.title,
        'year': c.c.year,
        'authors': _authors(c),
        'institutions': _canonical_institutions(c),
        'graduate_programs': _canonical_programs(c),
    }
    for key, column in _KIND_COLUMNS.get(spec.kind, {}).items():
        attributes[key] = c.c[column]
    if spec.kind == 'patent':
        deposit = c.c.deposit_date
        attributes['deposit_date'] = case(
            (
                deposit.op('~')(r'^\d{4}-\d{2}-\d{2}'),
                cast(func.left(deposit, 10), Date),
            ),
            else_=null(),
        )
        attributes['grant_date'] = cast(c.c.grant_date, Date)
    return attributes


def _compile_production(spec: DatasetSpec, keys: list[str]):
    c = CANONICAL[KIND_SOURCE[spec.kind]]
    attributes = _production_attributes(spec, c)
    f = spec.filters
    where = _window(c.c.year, spec)
    where.append(c.c.collection_slugs.overlap(list(f.collection)))
    if f.qualis:
        where.append(_qualis_condition(c.c.qualis, list(f.qualis)))
    if _has_researcher_filter(spec):
        # Semi-join por `unnest` + hash do escopo: bem mais rápido que
        # `researcher_ids && array_agg(escopo)` com dezenas de milhares de ids
        other = c.alias('authored')
        author = func.unnest(other.c.researcher_ids).column_valued(
            'author_id', joins_implicitly=True
        )
        where.append(
            c.c.canonical_id.in_(
                select(other.c.canonical_id).where(author.in_(_scope(spec)))
            )
        )
    exprs = {k: attributes[k] for k in keys}
    count = select(func.count()).select_from(c).where(*where)
    ties = [
        c.c.year.desc().nulls_last(),
        c.c.title.asc(),
        c.c.canonical_id,
    ]
    return c, exprs, where, count, ties


# =========================================================================
# Montagem
# =========================================================================


def compile_dataset(
    spec: DatasetSpec,
    columns: list[CatalogColumn],
    limit: Optional[int] = None,
) -> CompiledDataset:
    """Consulta de linhas (na ordem de `columns`) e consulta do total."""
    keys = [c.key for c in columns]
    if spec.grain == 'researcher':
        entity, exprs, where, count, ties = _compile_researcher(spec, keys)
    elif spec.grain == 'production':
        entity, exprs, where, count, ties = _compile_production(spec, keys)
    else:
        entity, exprs, where, count, ties = _compile_collective(spec, keys)

    stmt = (
        select(*[exprs[k].label(k) for k in keys])
        .select_from(entity)
        .where(*where)
    )
    stmt = stmt.order_by(*_ordering(spec, exprs, ties))
    if limit is not None:
        stmt = stmt.limit(limit)
    return CompiledDataset(rows=stmt, count=count, keys=keys)


def _ordering(
    spec: DatasetSpec,
    exprs: dict[str, ColumnElement],
    ties: list[ColumnElement],
) -> list[ColumnElement]:
    """`spec.sort` primeiro, depois o desempate estável do grão."""
    if spec.sort is None:
        return ties
    expr = exprs[spec.sort.key]
    direction = expr.desc() if spec.sort.order == 'desc' else expr.asc()
    return [direction.nulls_last(), *ties]


# =========================================================================
# Execução
# =========================================================================


def _cell(value: Any, type_: str) -> CellValue:
    if type_ == 'list':
        return [str(v) for v in value or [] if v is not None]
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value)
    return value


async def fetch(
    session: AsyncSession,
    spec: DatasetSpec,
    columns: list[CatalogColumn],
    limit: Optional[int],
) -> tuple[list[dict[str, CellValue]], int]:
    """Linhas (listas como `list[str]`, datas ISO) e total de linhas."""
    compiled = compile_dataset(spec, columns, limit)
    if spec.grain != 'production':
        # O Postgres estima 1 linha para `unnest(researcher_ids)` agrupado
        # e escolhe nested loop contra milhares de entidades (14 s em vez
        # de 1 s no banco real). Hash join é sempre o plano certo aqui.
        await session.execute(text('SET LOCAL enable_nestloop = off'))
    total = (await session.execute(compiled.count)).scalar_one()
    result = await session.execute(compiled.rows)
    rows = [
        {c.key: _cell(row[c.key], c.type) for c in columns}
        for row in result.mappings()
    ]
    return rows, total
