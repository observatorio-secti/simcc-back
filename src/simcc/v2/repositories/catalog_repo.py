"""Repositório dos catálogos v2: instituições e programas de pós-graduação."""

from typing import Optional
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    exists,
    func,
    or_,
    select,
    union,
)
from sqlalchemy.ext.asyncio import AsyncSession

from simcc.core.db.models.graduate_program import (
    GraduateProgram,
    GraduateProgramInstitution,
    GraduateProgramMember,
    GraduateProgramResearcher,
    ResearchLinesPrograms,
)
from simcc.core.db.models.institution import Institution
from simcc.core.db.models.location import IdentityTerritory, Municipality
from simcc.core.db.models.miscellaneous import Labs
from simcc.core.db.models.production import Foment
from simcc.core.db.models.research_group import ResearchGroup
from simcc.core.db.models.researcher import Researcher
from simcc.core.db.models.researcher_institution import ResearcherInstitution
from simcc.core.utils import (
    get_institution_cover_url,
    get_institution_logo_url,
)
from simcc.v2.repositories.geo import (
    gp_city_code_condition,
    gp_municipality_join,
    gp_territory_code,
    gp_territory_condition,
    resolve_territory_codes,
)
from simcc.v2.repositories.researcher_facets_repo import (
    rank_facet_values,
    rank_pivot_values,
)
from simcc.v2.repositories.researcher_repo import fetch_affiliations
from simcc.v2.repositories.search_tables import mv_researcher_search
from simcc.v2.schemas.catalog import (
    CatalogSort,
    GraduateProgramCounts,
    GraduateProgramDetail,
    GraduateProgramFilter,
    GraduateProgramMembersCounts,
    GraduateProgramResearcherItem,
    GraduateProgramResearchersFilter,
    GraduateProgramSummary,
    InstitutionCounts,
    InstitutionDetail,
    InstitutionFilter,
    ProgramInstitution,
    ResearchLine,
    ScholarshipBreakdownItem,
)
from simcc.v2.schemas.institution import InstitutionRef
from simcc.v2.schemas.params import PaginationParams
from simcc.v2.schemas.researcher import (
    MV_COUNT_FIELDS,
    FacetResult,
    ResearcherCounts,
    ResearcherSummary,
)

GP = GraduateProgram
GPI = GraduateProgramInstitution
GPM = GraduateProgramMember


def _text_match(q: Optional[str], *columns) -> Optional[ColumnElement]:
    if not q or not q.strip():
        return None
    term = f'%{q.strip()}%'
    return or_(*(col.ilike(term) for col in columns))


def _order(sort: CatalogSort, name_col, acronym_col, id_col) -> list:
    col = acronym_col if sort.sort_by == 'acronym' else name_col
    ordered = col.desc() if sort.sort_order == 'desc' else col.asc()
    return [ordered.nulls_last(), id_col.asc()]


async def _paginate(
    session: AsyncSession,
    stmt: Select,
    count_stmt: Select,
    pagination: PaginationParams,
):
    total_items = (await session.execute(count_stmt)).scalar() or 0
    if total_items == 0:
        return [], 0
    offset = max(0, (pagination.page - 1) * pagination.per_page)
    rows = (
        (await session.execute(stmt.offset(offset).limit(pagination.per_page)))
        .mappings()
        .all()
    )
    return rows, total_items


# =========================================================================
# Instituições
# =========================================================================


async def fetch_institutions(
    session: AsyncSession,
    filters: Optional[InstitutionFilter] = None,
    pagination: Optional[PaginationParams] = None,
    sort: Optional[CatalogSort] = None,
) -> tuple[list[InstitutionRef], int]:
    """Lista paginada e total de instituições cadastradas com acrônimo."""
    filters = filters or InstitutionFilter()
    pagination = pagination or PaginationParams()
    sort = sort or CatalogSort()
    conditions = [
        Institution.acronym.is_not(None),
        func.length(func.trim(Institution.acronym)) > 0,
    ]
    cond = _text_match(filters.q, Institution.name, Institution.acronym)
    if cond is not None:
        conditions.append(cond)

    order_cols = _order(
        sort, Institution.name, Institution.acronym, Institution.id
    )
    stmt = (
        select(
            Institution.id,
            Institution.name,
            Institution.acronym,
            Institution.image,
        )
        .where(*conditions)
        .order_by(*order_cols)
    )
    count_stmt = select(func.count(Institution.id)).where(*conditions)

    rows, total = await _paginate(session, stmt, count_stmt, pagination)
    return [InstitutionRef.from_row(row) for row in rows], total


async def _fetch_institution_scholarships(
    session: AsyncSession, institution_id: UUID
) -> tuple[int, list[ScholarshipBreakdownItem]]:
    """Total distinto de bolsistas e detalhamento por modalidade/nível."""
    total_holders = (
        await session.execute(
            select(func.count(func.distinct(Foment.researcher_id)))
            .join(
                ResearcherInstitution,
                ResearcherInstitution.researcher_id == Foment.researcher_id,
            )
            .where(ResearcherInstitution.institution_id == institution_id)
        )
    ).scalar() or 0

    if total_holders == 0:
        return 0, []

    count_expr = func.count(func.distinct(Foment.researcher_id))
    ri_join_cond = ResearcherInstitution.researcher_id == Foment.researcher_id
    rows = (
        (
            await session.execute(
                select(
                    Foment.modality_name.label('modality'),
                    Foment.category_level_code.label('category_level'),
                    count_expr.label('researchers'),
                )
                .join(ResearcherInstitution, ri_join_cond)
                .where(ResearcherInstitution.institution_id == institution_id)
                .group_by(Foment.modality_name, Foment.category_level_code)
                .order_by(
                    count_expr.desc(),
                    Foment.modality_name.asc().nulls_last(),
                    Foment.category_level_code.asc().nulls_last(),
                )
            )
        )
        .mappings()
        .all()
    )
    breakdown = [
        ScholarshipBreakdownItem(
            modality=row['modality'],
            category_level=row['category_level'],
            researchers=row['researchers'],
        )
        for row in rows
    ]
    return total_holders, breakdown


async def _fetch_institution_research_groups_count(
    session: AsyncSession, institution_id: UUID
) -> int:
    """Conta grupos de pesquisa cujos líderes são vinculados à instituição."""
    inst_researchers = (
        select(ResearcherInstitution.researcher_id)
        .where(ResearcherInstitution.institution_id == institution_id)
        .cte('inst_researchers')
    )
    by_first = select(ResearchGroup.id).join(
        inst_researchers,
        ResearchGroup.first_leader_id == inst_researchers.c.researcher_id,
    )
    by_second = select(ResearchGroup.id).join(
        inst_researchers,
        ResearchGroup.second_leader_id == inst_researchers.c.researcher_id,
    )
    groups_union = union(by_first, by_second).subquery()
    return (
        await session.execute(select(func.count()).select_from(groups_union))
    ).scalar() or 0


async def _fetch_institution_labs_count(
    session: AsyncSession, institution_id: UUID
) -> int:
    """Conta laboratórios da instituição (diretamente ou via pesquisador)."""
    inst_researchers = select(ResearcherInstitution.researcher_id).where(
        ResearcherInstitution.institution_id == institution_id
    )
    return (
        await session.execute(
            select(func.count(func.distinct(Labs.id))).where(
                or_(
                    Labs.institution_id == institution_id,
                    and_(
                        Labs.institution_id.is_(None),
                        Labs.researcher_id.in_(inst_researchers),
                    ),
                )
            )
        )
    ).scalar() or 0


async def fetch_institution(
    session: AsyncSession, institution_id: UUID
) -> Optional[InstitutionDetail]:
    """Detalhe da instituição com contagens e bolsistas, ou None."""
    row = (
        (
            await session.execute(
                select(
                    Institution.id,
                    Institution.name,
                    Institution.acronym,
                    Institution.image,
                    Institution.description,
                    Institution.lattes_id,
                    Institution.latitude,
                    Institution.longitude,
                ).where(Institution.id == institution_id)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None

    researchers = (
        await session.execute(
            select(
                func.count(func.distinct(ResearcherInstitution.researcher_id))
            ).where(ResearcherInstitution.institution_id == institution_id)
        )
    ).scalar() or 0
    by_gpi = select(GPI.graduate_program_id).where(
        GPI.institution_id == institution_id
    )
    by_gp = select(GP.graduate_program_id).where(
        GP.institution_id == institution_id
    )
    programs_union = union(by_gpi, by_gp).subquery()
    programs = (
        await session.execute(select(func.count()).select_from(programs_union))
    ).scalar() or 0
    scholarship_holders, scholarships = await _fetch_institution_scholarships(
        session, institution_id
    )
    research_groups = await _fetch_institution_research_groups_count(
        session, institution_id
    )
    labs = await _fetch_institution_labs_count(session, institution_id)

    ref = InstitutionRef.from_row(row)
    return InstitutionDetail(
        **ref.model_dump(),
        description=row['description'],
        lattes_id=row['lattes_id'],
        latitude=row['latitude'],
        longitude=row['longitude'],
        counts=InstitutionCounts(
            researchers=researchers,
            graduate_programs=programs,
            scholarship_holders=scholarship_holders,
            research_groups=research_groups,
            labs=labs,
        ),
        scholarships=scholarships,
    )


# =========================================================================
# Programas de pós-graduação
# =========================================================================

# Filtro de lista → coluna do programa
_GP_COLUMNS = {
    'institution_id': GP.institution_id,
    'area': GP.area,
    'modality': GP.modality,
    'type': GP.type,
    'rating': GP.rating,
    'state': GP.state,
    'city': GP.city,
}

# Nome da faceta → campo de filtro em GraduateProgramFilter (quando difere)
_GP_FACET_PARAMS = {'institution': 'institution_id'}

# Filtros geográficos derivados da sede (cidade + UF → município)
_GP_GEO_CONDITIONS = {
    'identity_territory': gp_territory_condition,
    'city_code': gp_city_code_condition,
}
# A faceta hierárquica ignora todos os filtros de território e cidade
_GP_TERRITORY_CITY_EXCLUDE = frozenset({
    'identity_territory',
    'city',
    'city_code',
})


def _gp_conditions(
    filters: GraduateProgramFilter, exclude: frozenset[str] = frozenset()
) -> list[ColumnElement]:
    conditions = []
    text_cond = _text_match(filters.q, GP.name, GP.acronym)
    if text_cond is not None:
        conditions.append(text_cond)
    if filters.institution_id and 'institution_id' not in exclude:
        conditions.append(
            or_(
                GP.institution_id.in_(filters.institution_id),
                exists(
                    select(1).where(
                        GPI.graduate_program_id == GP.graduate_program_id,
                        GPI.institution_id.in_(filters.institution_id),
                    )
                ),
            )
        )
    for field, column in _GP_COLUMNS.items():
        if field == 'institution_id':
            continue
        values = getattr(filters, field)
        if values and field not in exclude:
            conditions.append(column.in_(values))
    for field, build in _GP_GEO_CONDITIONS.items():
        cond = build(getattr(filters, field))
        if cond is not None and field not in exclude:
            conditions.append(cond)
    return conditions


def _program_institution_from_row(
    row, *, include_contacts: bool = False
) -> ProgramInstitution:
    inst_id = row['inst_id']
    acronym = row['inst_acronym'] if inst_id is not None else row['acronym']
    name = row['inst_name'] if inst_id is not None else row['name']
    image = None
    cover = None
    if inst_id is not None:
        image = get_institution_logo_url(acronym) or row['inst_image']
        cover = get_institution_cover_url(acronym)
    return ProgramInstitution(
        id=inst_id,
        ies_code=row['ies_code'],
        name=name,
        acronym=acronym,
        image=image,
        cover=cover,
        is_partner=inst_id is not None,
        email=row['email'] if include_contacts else None,
        phone=row['phone'] if include_contacts else None,
        site=row['site'] if include_contacts else None,
    )


async def _fetch_program_institutions_map(
    session: AsyncSession,
    program_ids: list[UUID],
    *,
    include_contacts: bool = False,
) -> dict[UUID, tuple[Optional[ProgramInstitution], list[ProgramInstitution]]]:
    if not program_ids:
        return {}
    stmt = (
        select(
            GPI.graduate_program_id,
            GPI.ies_code,
            GPI.name,
            GPI.acronym,
            GPI.is_headquarters,
            GPI.email,
            GPI.phone,
            GPI.site,
            Institution.id.label('inst_id'),
            Institution.name.label('inst_name'),
            Institution.acronym.label('inst_acronym'),
            Institution.image.label('inst_image'),
        )
        .outerjoin(Institution, Institution.id == GPI.institution_id)
        .where(GPI.graduate_program_id.in_(program_ids))
        .order_by(GPI.is_headquarters.desc(), GPI.name.asc())
    )
    rows = (await session.execute(stmt)).mappings().all()
    grouped: dict[
        UUID, tuple[Optional[ProgramInstitution], list[ProgramInstitution]]
    ] = {}
    for row in rows:
        pid = row['graduate_program_id']
        hq, partners = grouped.get(pid, (None, []))
        item = _program_institution_from_row(
            row, include_contacts=include_contacts
        )
        if row['is_headquarters'] and hq is None:
            hq = item
        else:
            partners.append(item)
        grouped[pid] = (hq, partners)
    return grouped


async def _fetch_program_counts_map(
    session: AsyncSession, program_ids: list[UUID]
) -> dict[UUID, GraduateProgramCounts]:
    if not program_ids:
        return {}
    member_rows = (
        (
            await session.execute(
                select(
                    GPM.graduate_program_id.label('pid'),
                    func.count(GPM.id).label('total'),
                    func.count(func.distinct(GPM.researcher_id)).label(
                        'linked'
                    ),
                )
                .where(GPM.graduate_program_id.in_(program_ids))
                .group_by(GPM.graduate_program_id)
            )
        )
        .mappings()
        .all()
    )
    res_rows = (
        (
            await session.execute(
                select(
                    GraduateProgramResearcher.graduate_program_id.label('pid'),
                    func.count(
                        func.distinct(GraduateProgramResearcher.researcher_id)
                    ).label('cnt'),
                )
                .where(
                    GraduateProgramResearcher.graduate_program_id.in_(
                        program_ids
                    )
                )
                .group_by(GraduateProgramResearcher.graduate_program_id)
            )
        )
        .mappings()
        .all()
    )
    line_rows = (
        (
            await session.execute(
                select(
                    ResearchLinesPrograms.graduate_program_id.label('pid'),
                    func.count(ResearchLinesPrograms.name).label('cnt'),
                )
                .where(
                    ResearchLinesPrograms.graduate_program_id.in_(program_ids)
                )
                .group_by(ResearchLinesPrograms.graduate_program_id)
            )
        )
        .mappings()
        .all()
    )
    member_map = {
        row['pid']: (int(row['total'] or 0), int(row['linked'] or 0))
        for row in member_rows
    }
    res_map = {row['pid']: int(row['cnt'] or 0) for row in res_rows}
    line_map = {row['pid']: int(row['cnt'] or 0) for row in line_rows}
    counts: dict[UUID, GraduateProgramCounts] = {}
    for pid in program_ids:
        gpr_linked = res_map.get(pid, 0)
        if pid in member_map:
            total, linked = member_map[pid]
            linked = max(linked, gpr_linked)
            total = max(total, linked)
        else:
            total = gpr_linked
            linked = gpr_linked
        counts[pid] = GraduateProgramCounts(
            researchers=total,
            researchers_linked=linked,
            research_lines=line_map.get(pid, 0),
        )
    return counts


def _gp_summary(
    row,
    institutions_entry: Optional[
        tuple[Optional[ProgramInstitution], list[ProgramInstitution]]
    ] = None,
    counts: Optional[GraduateProgramCounts] = None,
) -> GraduateProgramSummary:
    institution = None
    if row['inst_id'] is not None:
        institution = InstitutionRef.from_row({
            'id': row['inst_id'],
            'name': row['inst_name'],
            'acronym': row['inst_acronym'],
            'image': row['inst_image'],
        })
    hq, partners = institutions_entry if institutions_entry else (None, [])
    if hq is None and institution is not None:
        hq = ProgramInstitution(
            id=institution.id,
            name=institution.name,
            acronym=institution.acronym,
            image=institution.image,
            cover=institution.cover,
            is_partner=True,
        )
    return GraduateProgramSummary(
        id=row['id'],
        name=row['name'],
        acronym=row['acronym'],
        institution_id=row['institution_id'],
        institution=institution,
        is_associative=bool(row['is_associative']) or bool(partners),
        headquarters=hq,
        partner_institutions=partners,
        area=row['area'],
        modality=row['modality'],
        type=row['type'],
        rating=row['rating'],
        state=row['state'],
        city=row['city'],
        counts=counts or GraduateProgramCounts(),
    )


_GP_SUMMARY_COLUMNS = (
    GP.graduate_program_id.label('id'),
    GP.name,
    GP.acronym,
    GP.institution_id,
    GP.is_associative,
    GP.area,
    GP.modality,
    GP.type,
    GP.rating,
    GP.state,
    GP.city,
    Institution.id.label('inst_id'),
    Institution.name.label('inst_name'),
    Institution.acronym.label('inst_acronym'),
    Institution.image.label('inst_image'),
)


async def fetch_graduate_programs(
    session: AsyncSession,
    filters: Optional[GraduateProgramFilter] = None,
    pagination: Optional[PaginationParams] = None,
    sort: Optional[CatalogSort] = None,
) -> tuple[list[GraduateProgramSummary], int]:
    """Lista paginada e total de programas de pós-graduação."""
    filters = filters or GraduateProgramFilter()
    pagination = pagination or PaginationParams()
    sort = sort or CatalogSort()
    conditions = _gp_conditions(filters)

    stmt = (
        select(*_GP_SUMMARY_COLUMNS)
        .outerjoin(Institution, Institution.id == GP.institution_id)
        .where(*conditions)
        .order_by(*_order(sort, GP.name, GP.acronym, GP.graduate_program_id))
    )
    count_stmt = select(func.count(GP.graduate_program_id)).where(*conditions)
    rows, total = await _paginate(session, stmt, count_stmt, pagination)
    program_ids = [row['id'] for row in rows]
    inst_map = await _fetch_program_institutions_map(
        session, program_ids, include_contacts=False
    )
    counts_map = await _fetch_program_counts_map(session, program_ids)
    return [
        _gp_summary(row, inst_map.get(row['id']), counts_map.get(row['id']))
        for row in rows
    ], total


async def fetch_graduate_program_facets(
    session: AsyncSession,
    filters: GraduateProgramFilter,
    requested_facets: list[str],
    limit: int,
) -> dict[str, FacetResult]:
    """Facetas disjuntivas: cada uma ignora o próprio filtro."""
    facets = {}
    for name in requested_facets:
        if name in _GP_GEO_FACETS:
            facets[name] = await _GP_GEO_FACETS[name](session, filters, limit)
            continue
        field = _GP_FACET_PARAMS.get(name, name)
        selected = getattr(filters, field)
        if name == 'institution':
            base_conds = _gp_conditions(filters, frozenset({'institution_id'}))
            by_gp = select(
                GP.graduate_program_id, GP.institution_id.label('value')
            ).where(GP.institution_id.isnot(None), *base_conds)
            by_gpi = (
                select(
                    GPI.graduate_program_id,
                    GPI.institution_id.label('value'),
                )
                .select_from(GPI)
                .join(GP, GP.graduate_program_id == GPI.graduate_program_id)
                .where(GPI.institution_id.isnot(None), *base_conds)
            )
            inst_pairs = union(by_gp, by_gpi).subquery()
            pairs = select(
                inst_pairs.c.graduate_program_id, inst_pairs.c.value
            )
            facet = await rank_facet_values(
                session,
                pairs,
                selected=selected,
                limit=limit,
                entity=Institution,
                entity_id=Institution.id,
            )
            facet.param = field
            facets[name] = facet
            continue
        column = _GP_COLUMNS[field]
        non_empty = [
            column.isnot(None),
            func.length(func.trim(column)) > 0,
        ]
        pairs = select(GP.graduate_program_id, column.label('value')).where(
            *non_empty, *_gp_conditions(filters, frozenset({field}))
        )
        facet = await rank_facet_values(
            session, pairs, selected=selected, limit=limit
        )
        facet.param = field
        facets[name] = facet
    return facets


async def _gp_identity_territory_facet(session, filters, limit):
    territory = gp_territory_code()
    pairs = select(GP.graduate_program_id, territory.label('value')).where(
        territory.isnot(None),
        *_gp_conditions(filters, frozenset({'identity_territory'})),
    )
    facet = await rank_facet_values(
        session,
        pairs,
        selected=await resolve_territory_codes(
            session, filters.identity_territory
        ),
        limit=limit,
        entity=IdentityTerritory,
        entity_id=IdentityTerritory.code,
        code=IdentityTerritory.code,
    )
    facet.param = 'identity_territory'
    return facet


async def _gp_territory_city_facet(session, filters, limit):
    pairs = (
        select(
            GP.graduate_program_id,
            Municipality.territory_code.label('parent'),
            Municipality.ibge_code.label('child'),
        )
        .select_from(GP)
        .join(Municipality, gp_municipality_join())
        .where(*_gp_conditions(filters, _GP_TERRITORY_CITY_EXCLUDE))
    )
    facet = await rank_pivot_values(
        session,
        pairs,
        selected_parents=await resolve_territory_codes(
            session, filters.identity_territory
        ),
        selected_children=filters.city_code,
        limit=limit,
    )
    facet.param = ['identity_territory', 'city_code']
    return facet


_GP_GEO_FACETS = {
    'identity_territory': _gp_identity_territory_facet,
    'territory_city': _gp_territory_city_facet,
}


async def fetch_graduate_program(
    session: AsyncSession, program_id: UUID
) -> Optional[GraduateProgramDetail]:
    """Detalhe do programa com linhas de pesquisa, ou None."""
    row = (
        (
            await session.execute(
                select(
                    *_GP_SUMMARY_COLUMNS,
                    GP.code,
                    GP.name_en,
                    GP.description,
                    GP.site,
                    GP.coordinator,
                    GP.email,
                    GP.phone,
                    GP.start,
                )
                .outerjoin(Institution, Institution.id == GP.institution_id)
                .where(GP.graduate_program_id == program_id)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None

    lines = (
        (
            await session.execute(
                select(
                    ResearchLinesPrograms.name,
                    ResearchLinesPrograms.area,
                    ResearchLinesPrograms.start_year,
                    ResearchLinesPrograms.end_year,
                )
                .where(ResearchLinesPrograms.graduate_program_id == program_id)
                .order_by(ResearchLinesPrograms.name)
            )
        )
        .mappings()
        .all()
    )
    inst_map = await _fetch_program_institutions_map(
        session, [program_id], include_contacts=True
    )
    counts_map = await _fetch_program_counts_map(session, [program_id])
    summary = _gp_summary(
        row, inst_map.get(program_id), counts_map.get(program_id)
    )
    return GraduateProgramDetail(
        **summary.model_dump(),
        code=row['code'],
        name_en=row['name_en'],
        description=row['description'],
        site=row['site'],
        coordinator=row['coordinator'],
        email=row['email'],
        phone=row['phone'],
        start=row['start'],
        research_lines=[ResearchLine(**dict(line)) for line in lines],
    )


async def _fetch_linked_researchers_map(
    session: AsyncSession, researcher_ids: list[UUID]
) -> dict[UUID, ResearcherSummary]:
    if not researcher_ids:
        return {}
    r = mv_researcher_search
    mv_stmt = select(
        r.c.researcher_id,
        r.c.name,
        r.c.graduation,
        r.c.classification,
        r.c.lattes_update,
        *(r.c[field] for field in MV_COUNT_FIELDS),
    ).where(r.c.researcher_id.in_(researcher_ids))
    mv_rows = (await session.execute(mv_stmt)).mappings().all()
    affiliations_map = await fetch_affiliations(session, researcher_ids)

    summaries: dict[UUID, ResearcherSummary] = {}
    for row in mv_rows:
        rid = row['researcher_id']
        summaries[rid] = ResearcherSummary(
            researcher_id=rid,
            name=row['name'],
            graduation=row['graduation'],
            classification=row['classification'],
            lattes_update=row['lattes_update'],
            affiliations=affiliations_map.get(rid, []),
            counts=ResearcherCounts.model_validate(dict(row)),
        )

    missing_ids = [rid for rid in researcher_ids if rid not in summaries]
    if missing_ids:
        fallback_rows = (
            (
                await session.execute(
                    select(
                        Researcher.id,
                        Researcher.name,
                        Researcher.graduation,
                        Researcher.classification,
                        Researcher.last_update,
                    ).where(Researcher.id.in_(missing_ids))
                )
            )
            .mappings()
            .all()
        )
        for row in fallback_rows:
            rid = row['id']
            summaries[rid] = ResearcherSummary(
                researcher_id=rid,
                name=row['name'],
                graduation=row['graduation'],
                classification=row['classification'],
                lattes_update=row['last_update'],
                affiliations=affiliations_map.get(rid, []),
                counts=ResearcherCounts(),
            )
    return summaries


async def _query_program_members_page(
    session: AsyncSession,
    program_id: UUID,
    filters: GraduateProgramResearchersFilter,
    pagination: PaginationParams,
):
    conditions = [GPM.graduate_program_id == program_id]
    if filters.only_linked:
        conditions.append(GPM.researcher_id.is_not(None))
    text_cond = _text_match(filters.q, GPM.name, GPM.ies_acronym)
    if text_cond is not None:
        conditions.append(text_cond)
    stmt = (
        select(
            GPM.name,
            GPM.category,
            GPM.ies_acronym,
            GPM.lattes_id,
            GPM.researcher_id,
        )
        .where(*conditions)
        .order_by(GPM.researcher_id.is_not(None).desc(), GPM.name.asc())
    )
    count_stmt = select(func.count(GPM.id)).where(*conditions)
    return await _paginate(session, stmt, count_stmt, pagination)


async def _query_gpr_fallback_page(
    session: AsyncSession,
    program_id: UUID,
    filters: GraduateProgramResearchersFilter,
    pagination: PaginationParams,
):
    gpr = GraduateProgramResearcher
    gpr_total = (
        await session.execute(
            select(func.count(func.distinct(gpr.researcher_id))).where(
                gpr.graduate_program_id == program_id
            )
        )
    ).scalar() or 0
    counts = GraduateProgramMembersCounts(
        total=int(gpr_total), linked=int(gpr_total), unlinked=0
    )
    conditions = [gpr.graduate_program_id == program_id]
    text_cond = _text_match(filters.q, Researcher.name)
    if text_cond is not None:
        conditions.append(text_cond)
    stmt = (
        select(
            Researcher.name,
            gpr.type_.label('category'),
            Researcher.lattes_id,
            gpr.researcher_id,
        )
        .select_from(gpr)
        .join(Researcher, Researcher.id == gpr.researcher_id)
        .where(*conditions)
        .order_by(Researcher.name.asc())
    )
    count_stmt = (
        select(func.count(gpr.researcher_id))
        .select_from(gpr)
        .join(Researcher, Researcher.id == gpr.researcher_id)
        .where(*conditions)
    )
    rows, total_items = await _paginate(
        session, stmt, count_stmt, pagination
    )
    return rows, total_items, counts


async def fetch_program_researchers(
    session: AsyncSession,
    program_id: UUID,
    filters: Optional[GraduateProgramResearchersFilter] = None,
    pagination: Optional[PaginationParams] = None,
) -> Optional[
    tuple[
        list[GraduateProgramResearcherItem],
        int,
        GraduateProgramMembersCounts,
    ]
]:
    """Lista docentes do programa (indexados no SIMCC e apenas CAPES)."""
    exists_gp = (
        await session.execute(
            select(GP.graduate_program_id).where(
                GP.graduate_program_id == program_id
            )
        )
    ).scalar_one_or_none()
    if exists_gp is None:
        return None

    filters = filters or GraduateProgramResearchersFilter()
    pagination = pagination or PaginationParams()
    member_totals = (
        (
            await session.execute(
                select(
                    func.count(GPM.id).label('total'),
                    func.count(func.distinct(GPM.researcher_id)).label(
                        'linked'
                    ),
                ).where(GPM.graduate_program_id == program_id)
            )
        )
        .mappings()
        .one()
    )
    total_all = int(member_totals['total'] or 0)
    if total_all > 0:
        linked_all = int(member_totals['linked'] or 0)
        counts = GraduateProgramMembersCounts(
            total=total_all,
            linked=linked_all,
            unlinked=max(0, total_all - linked_all),
        )
        rows, total_items = await _query_program_members_page(
            session, program_id, filters, pagination
        )
    else:
        rows, total_items, counts = await _query_gpr_fallback_page(
            session, program_id, filters, pagination
        )

    linked_ids = [
        row['researcher_id']
        for row in rows
        if row['researcher_id'] is not None
    ]
    researchers_map = await _fetch_linked_researchers_map(session, linked_ids)

    items = [
        GraduateProgramResearcherItem(
            name=row['name'],
            category=row['category'],
            ies_acronym=row.get('ies_acronym'),
            lattes_id=row.get('lattes_id'),
            is_linked=(
                row['researcher_id'] is not None
                and row['researcher_id'] in researchers_map
            ),
            researcher=(
                researchers_map.get(row['researcher_id'])
                if row['researcher_id'] is not None
                else None
            ),
        )
        for row in rows
    ]
    return items, total_items, counts
