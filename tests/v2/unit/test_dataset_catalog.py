# ruff: noqa: PLR2004
"""Catálogo do construtor de tabelas: chaves, grãos e validação."""

from http import HTTPStatus

import pytest

from simcc.v2.errors import ApiError
from simcc.v2.schemas.dataset import XLSX_MAX_ROWS, DatasetSpec
from simcc.v2.services import dataset_catalog as catalog
from simcc.v2.services.dataset_service import validate_spec

DOC_ATTRIBUTES = {
    'name', 'acronym', 'lattes_id', 'orcid', 'graduation', 'classification',
    'institutions', 'graduate_programs', 'research_groups', 'city',
    'identity_territories', 'collections', 'lattes_updated_at',
    'institution', 'area', 'modality', 'rating', 'code', 'members_total',
    'members_linked', 'leaders', 'title', 'year', 'doi', 'authors',
    'qualis', 'magazine', 'issn', 'jcr', 'citations', 'isbn', 'publisher',
    'book_title', 'patent_code', 'category', 'deposit_date', 'grant_date',
    'platform', 'event_name', 'participation', 'nature', 'status',
    'start_year', 'end_year', 'agency',
}  # fmt: skip
DOC_METRICS = {
    'articles', 'articles_a1', 'articles_a2', 'articles_a3', 'articles_a4',
    'articles_b1', 'articles_b2', 'articles_b3', 'articles_b4',
    'articles_c', 'articles_not_rated', 'citations', 'books',
    'book_chapters', 'patents', 'software', 'brands', 'events',
    'event_works', 'research_projects', 'guidance', 'reports',
    'magazine_texts',
}  # fmt: skip


def _spec(**kwargs) -> DatasetSpec:
    return DatasetSpec.model_validate(kwargs)


def test_catalog_has_every_key_of_the_doc():
    keys = {c.key for c in catalog.COLUMNS}
    assert keys == DOC_ATTRIBUTES | DOC_METRICS
    assert len(keys) == len(catalog.COLUMNS)


def test_catalog_metrics_have_role_and_grains():
    for key in DOC_METRICS - {'citations'}:
        column = catalog.COLUMNS_BY_KEY[key]
        assert column.role == 'metric'
        assert 'production' not in column.grains
    assert catalog.COLUMNS_BY_KEY['name'].role == 'attribute'


def test_valid_keys_follow_grain_and_kind():
    assert 'qualis' in catalog.valid_keys('production', 'article')
    assert 'qualis' not in catalog.valid_keys('production', 'book')
    assert 'isbn' in catalog.valid_keys('production', 'event_work')
    assert 'lattes_id' not in catalog.valid_keys('graduate_program', None)
    assert 'members_linked' in catalog.valid_keys('graduate_program', None)


def test_catalog_formats_and_collections():
    built = catalog.build_catalog()
    formats = {f.key: f for f in built.formats}
    assert formats['xlsx'].max_rows == XLSX_MAX_ROWS
    assert formats['csv'].max_rows is None
    assert 'IA' in formats['parquet'].description
    assert {o.value for o in built.collections} == {'simcc', 'fomento'}
    assert {g.key for g in built.grains} == set(catalog.ALL_GRAINS)
    assert all(g.notices for g in built.grains)


@pytest.mark.asyncio
async def test_catalog_endpoint(client):
    response = client.get('/v2/datasets/catalog')

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    data = body['data']
    assert {c['key'] for c in data['columns']} == DOC_ATTRIBUTES | DOC_METRICS
    filters = {f['key'] for f in data['filters']}
    assert {'collection', 'qualis', 'graduate_program_id'} <= filters
    assert data['max_columns'] == 60
    assert data['preview_rows'] == 50
    assert 'data_as_of' in body['meta']


def test_validate_spec_returns_columns_in_order():
    columns = validate_spec(
        _spec(grain='researcher', columns=['articles', 'name'])
    )
    assert [c.key for c in columns] == ['articles', 'name']


def test_validate_spec_invalid_column_one_detail_per_key():
    spec = _spec(
        grain='production',
        kind='book',
        columns=['title', 'qualis', 'xpto'],
    )

    with pytest.raises(ApiError) as exc:
        validate_spec(spec)

    error = exc.value
    assert error.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert error.code == 'invalid_column'
    assert [d.input for d in error.details] == ['qualis', 'xpto']
    assert all(d.field == 'columns' for d in error.details)
    assert 'isbn' in str(error.detail)
    assert 'articles_a1' not in str(error.detail).split('Colunas válidas')[1]


def test_validate_spec_qualis_filter_only_in_production_article():
    with pytest.raises(ApiError) as exc:
        validate_spec(
            _spec(
                grain='researcher',
                columns=['name'],
                filters={'qualis': ['A1']},
            )
        )
    assert exc.value.code == 'invalid_filter'

    with pytest.raises(ApiError):
        validate_spec(
            _spec(
                grain='production',
                kind='book',
                columns=['title'],
                filters={'qualis': ['A1']},
            )
        )

    validate_spec(
        _spec(
            grain='production',
            kind='article',
            columns=['title'],
            filters={'qualis': ['A1']},
        )
    )
