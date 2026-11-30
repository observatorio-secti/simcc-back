# ruff: noqa: PLC2701
from uuid import uuid4

import pytest

from simcc.v1.queries.institution_query import (
    InstitutionFrequencyQuery,
    InstitutionQuery,
)
from simcc.v1.queries.metrics_query import (
    BaseMetricsQuery,
    GraduateProgramProductionQuery,
    LattesUpdateMetricsQuery,
)
from simcc.v1.queries.powerBi_query import (
    ArticleQualisYearInstitutionQuery,
    ArticleQualisYearQuery,
    FatFomentQuery,
    FatProductionTecnicalYearNovoCsvDbQuery,
    FatSimccBibliographicProductionQuery,
    ProductionYearDistinctQuery,
    ProductionYearQuery,
)
from simcc.v1.queries.production_query import BaseProductionQuery
from simcc.v1.queries.researcher_query import (
    OutstandingResearchersQuery,
    ResearcherFilterQuery,
    ResearcherSearchQuery,
)
from simcc.v1.repositories.common import build_common_filters
from simcc.v1.schemas import DefaultFilters
from simcc.v2.repositories.production_repo import build_production_conditions
from simcc.v2.repositories.researcher_filters import _by_collections
from simcc.v2.repositories.search_tables import (
    mv_canonical_articles,
    mv_canonical_book_chapters,
    mv_canonical_books,
    mv_canonical_events,
    mv_canonical_patents,
    mv_canonical_research_projects,
    mv_canonical_software,
)
from simcc.v2.schemas.filters import ResearcherFilter
from simcc.v2.schemas.production import ArticleFilter, ProductionBaseFilter


@pytest.fixture(scope='session', autouse=True)
def setup_database():
    """Sobrescreve fixture global para testes sem banco/docker."""
    return


class DummySession:
    pass


# ---------------------------------------------------------------------------
# V2 Tests
# ---------------------------------------------------------------------------


def test_v2_researcher_filter_default_collection():
    rf = ResearcherFilter()
    assert rf.collection == []


def test_v2_researcher_filter_collection_string_normalization():
    rf1 = ResearcherFilter(collection='simcc,fomento')
    assert rf1.collection == ['simcc', 'fomento']

    rf2 = ResearcherFilter(collection=['simcc; fomento'])
    assert rf2.collection == ['simcc', 'fomento']


def test_v2_by_collections_default():
    rf = ResearcherFilter()
    assert _by_collections(rf) is None

    cond = _by_collections(ResearcherFilter(collection=['simcc']))
    assert cond is not None
    compiled = str(cond)
    assert 'collection_slugs' in compiled


def test_v2_by_collections_all_and_wildcard():
    assert _by_collections(ResearcherFilter(collection=['all'])) is None
    assert _by_collections(ResearcherFilter(collection=['*'])) is None
    assert _by_collections(ResearcherFilter(collection='all')) is None
    assert _by_collections(ResearcherFilter(collection='*')) is None


def test_v2_production_filter_default_collection():
    pf = ProductionBaseFilter()
    assert pf.collection == []

    af = ArticleFilter()
    assert af.collection == []


def test_v2_build_production_conditions_with_collection():
    canonical_tables = [
        mv_canonical_articles,
        mv_canonical_books,
        mv_canonical_book_chapters,
        mv_canonical_software,
        mv_canonical_patents,
        mv_canonical_events,
        mv_canonical_research_projects,
    ]
    # 1. Padrão (sem coleção) não deve gerar condição de coleção
    pf_default = ProductionBaseFilter()
    for tbl in canonical_tables:
        assert build_production_conditions(tbl, pf_default) == []

    # 2. Com coleção explícita, todas as 7 MVs canônicas usam condição direta GIN em collection_slugs
    pf_simcc = ProductionBaseFilter(collection=['simcc'])
    for tbl in canonical_tables:
        conds = build_production_conditions(tbl, pf_simcc)
        assert len(conds) == 1
        compiled = str(conds[0])
        assert f'{tbl.name}.collection_slugs' in compiled
        assert 'researcher_ids' not in compiled

    # 3. 'all' ou '*' não deve gerar condição de coleção
    pf_all = ProductionBaseFilter(collection=['all'])
    conds_all = build_production_conditions(mv_canonical_articles, pf_all)
    assert len(conds_all) == 0

    pf_star = ProductionBaseFilter(collection=['*'])
    conds_star = build_production_conditions(mv_canonical_articles, pf_star)
    assert len(conds_star) == 0


# ---------------------------------------------------------------------------
# V1 Tests
# ---------------------------------------------------------------------------


def test_v1_default_filters_has_collection():
    df = DefaultFilters()
    assert df.collection is None


def test_v1_researcher_search_query_collection_filter():
    session = DummySession()
    q = ResearcherSearchQuery(session)
    assert 'collection' in q.SUPPORTED_FILTERS

    # Padrão sem filtro de coleção
    q.apply_filters(DefaultFilters())
    sql_default = q.build_sql()
    assert 'researcher_collection' not in sql_default
    assert 'collections' not in q.params
    assert 'r.status IS True' not in sql_default
    assert 'r.institution_id' not in sql_default

    # Filtro explícito 'simcc'
    q_explicit = ResearcherSearchQuery(session)
    q_explicit.apply_filters(DefaultFilters(collection='simcc'))
    sql = q_explicit.build_sql()
    assert 'researcher_collection' in sql
    assert 'c.slug = ANY(:collections)' in sql
    assert q_explicit.params['collections'] == ['simcc']


def test_v1_researcher_search_query_collection_all():
    session = DummySession()
    q = ResearcherSearchQuery(session)
    q.apply_filters(DefaultFilters(collection='all'))
    sql = q.build_sql()
    assert 'researcher_collection' not in sql
    assert 'collections' not in q.params


def test_v1_researcher_filter_query_no_status_no_institution_id():
    session = DummySession()
    q = ResearcherFilterQuery(session, filters=DefaultFilters())
    sql = q.build_sql()
    assert 'r.status IS True' not in sql
    assert 'mr.institution_id' not in sql
    assert 'researcher_institution ri' in sql
    assert 'r.institution_id' not in sql
    assert 'researcher_collection' not in sql


def test_v1_outstanding_researchers_query_no_status():
    session = DummySession()
    q = OutstandingResearchersQuery(session)
    sql = q.build_sql()
    assert 'r.status IS True' not in sql
    assert 'i.id = r.institution_id' not in sql
    assert 'researcher_institution ri' in sql


def test_v1_base_production_query_collection_and_no_institution_id():
    session = DummySession()
    q = BaseProductionQuery(session, table_alias='bp', year_col='year_')
    assert 'collection' in q.SUPPORTED_FILTERS

    q.apply_filters(
        DefaultFilters(institution_id=str(uuid4()), collection='simcc')
    )
    components = q._get_base_sql_components()
    filters_sql = components['filters']
    assert 'researcher_collection' in filters_sql
    assert 'researcher_institution ri' in filters_sql
    assert 'i.id = r.institution_id' not in filters_sql


def test_v1_metrics_query_collection_and_no_status():
    session = DummySession()
    q = BaseMetricsQuery(session)
    assert 'collection' in q.SUPPORTED_FILTERS

    q.apply_filters(
        DefaultFilters(institution_id=str(uuid4()), collection='simcc')
    )
    filters_sql = ' '.join(q.filters_sql)
    assert 'researcher_collection' in filters_sql
    assert 'researcher_institution ri' in filters_sql
    assert 'r.institution_id = :institution_id' not in filters_sql


def test_v1_graduate_program_ind_prod_metrics_no_status():
    session = DummySession()
    q = GraduateProgramProductionQuery(session)
    sql = q.build_sql()
    assert 'r.status = TRUE' not in sql
    assert 'r.institution_id = i.id' not in sql
    assert 'researcher_institution ri' in sql


def test_v1_lattes_update_metrics_no_status():
    session = DummySession()
    q = LattesUpdateMetricsQuery(session)
    sql = q.build_sql()
    assert 'r.status IS True' not in sql


def test_v1_institution_and_powerbi_queries_use_researcher_institution():
    session = DummySession()

    inst_sql = InstitutionQuery(
        session, institution_id=str(uuid4())
    ).build_sql()
    assert 'FROM researcher_institution' in inst_sql
    assert 'SELECT r.institution_id' not in inst_sql
    assert 'FROM researcher\n' not in inst_sql
    assert 'INNER JOIN researcher r' not in inst_sql.split(
        'ranked_researchers'
    )[0]

    for freq_type in ('SPEAKER', 'ABSTRACT', 'ARTICLE', 'PATENT', 'AREA'):
        freq_sql = InstitutionFrequencyQuery(
            session, 'dengue', None, freq_type
        ).build_sql()
        assert 'researcher_institution ri' in freq_sql
        assert 'r.institution_id' not in freq_sql

    cf = build_common_filters(
        DefaultFilters(institution_id=str(uuid4()), institution='UFBA')
    )
    assert not cf['joins']['institution']
    assert 'researcher_institution ri' in cf['filters_sql']
    assert 'r.institution_id' not in cf['filters_sql']

    for query_cls in (
        FatFomentQuery,
        FatProductionTecnicalYearNovoCsvDbQuery,
        FatSimccBibliographicProductionQuery,
        ArticleQualisYearInstitutionQuery,
        ArticleQualisYearQuery,
        ProductionYearDistinctQuery,
        ProductionYearQuery,
    ):
        sql = query_cls(session).build_sql()
        assert 'researcher_institution ri' in sql
        assert 'r.institution_id' not in sql
