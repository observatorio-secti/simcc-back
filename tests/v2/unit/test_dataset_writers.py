import io
import json
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timezone

import polars as pl
import pytest

from simcc.v2.schemas import dataset as dataset_schema
from simcc.v2.schemas.dataset import CatalogColumn, DatasetSpec
from simcc.v2.services.dataset_writers import (
    ExportAbout,
    TooManyRowsForXlsx,
    build_about_text,
    human_file_name,
    write_dataset,
)

LATTES = '8631970509932983'
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}


def _col(key, label, type_='string'):
    return CatalogColumn(
        key=key,
        label=label,
        description=f'Definição de {label}',
        group='g',
        role='attribute',
        type=type_,
        grains=['researcher'],
    )


@pytest.fixture
def about():
    return ExportAbout(
        spec=DatasetSpec(
            grain='researcher',
            columns=['lattes_id', 'name', 'n', 'areas', 'born'],
            filters={'city_code': ['2927408']},
            window={'year_start': 2020, 'year_end': 2024},
        ),
        columns=[
            _col('lattes_id', 'ID Lattes'),
            _col('name', 'Nome'),
            _col('n', 'Artigos', 'integer'),
            _col('areas', 'Áreas', 'list'),
            _col('born', 'Nascimento', 'date'),
        ],
        notices=['Aviso do grão.'],
        generated_at=datetime(2026, 12, 19, 10, 30, tzinfo=timezone.utc),
        data_as_of=datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc),
    )


@pytest.fixture
def rows():
    return [
        {
            'lattes_id': LATTES,
            'name': '=SOMA(1)',
            'n': 3,
            'areas': ['Saúde', 'Exatas'],
            'born': date(1980, 1, 2),
        },
        {
            'lattes_id': '0000000000000001',
            'name': '\tMaria',
            'n': None,
            'areas': [],
            'born': '1990-05-06',
        },
    ]


def _xlsx_sheets(path):
    """Lê as abas como listas de linhas de texto (sem leitor externo)."""
    with zipfile.ZipFile(path) as zf:
        shared = [
            ''.join(si.itertext())
            for si in ET.fromstring(zf.read('xl/sharedStrings.xml')).findall(
                'm:si', NS
            )
        ]
        names = [
            s.get('name')
            for s in ET.fromstring(zf.read('xl/workbook.xml')).iter(
                '{%s}sheet' % NS['m']
            )
        ]
        sheets = {}
        for i, name in enumerate(names, start=1):
            root = ET.fromstring(zf.read(f'xl/worksheets/sheet{i}.xml'))
            table = []
            for row in root.iter('{%s}row' % NS['m']):
                cells = []
                for c in row.findall('m:c', NS):
                    v = c.find('m:v', NS)
                    if v is None:
                        cells.append(None)
                    elif c.get('t') == 's':
                        cells.append(shared[int(v.text)])
                    else:
                        cells.append(v.text)
                table.append(cells)
            sheets[name] = (table, root)
        return sheets


def test_xlsx_abas_e_conteudo(tmp_path, about, rows):
    path = write_dataset(rows, about, 'xlsx', tmp_path, 'tok')
    assert path == tmp_path / 'tok.xlsx'
    sheets = _xlsx_sheets(path)
    assert list(sheets) == ['Dados', 'Sobre']
    dados, root = sheets['Dados']
    assert dados[0] == [
        'ID Lattes',
        'Nome',
        'Artigos',
        'Áreas',
        'Nascimento',
    ]
    assert dados[1][3] == 'Saúde; Exatas'
    assert dados[1][2] == '3'
    sobre, _ = sheets['Sobre']
    assert [r[0] for r in sobre] == build_about_text(about).splitlines()


def test_xlsx_lattes_id_e_texto(tmp_path, about, rows):
    path = write_dataset(rows, about, 'xlsx', tmp_path, 'tok')
    dados, root = _xlsx_sheets(path)['Dados']
    assert dados[1][0] == LATTES
    first = root.find('.//m:row[2]/m:c', NS)
    assert first.get('t') == 's'


def test_xlsx_escapa_formula(tmp_path, about, rows):
    path = write_dataset(rows, about, 'xlsx', tmp_path, 'tok')
    dados, _ = _xlsx_sheets(path)['Dados']
    assert dados[1][1] == "'=SOMA(1)"
    assert dados[2][1] == "'\tMaria"
    with zipfile.ZipFile(path) as zf:
        assert b'<f>' not in zf.read('xl/worksheets/sheet1.xml')


def test_xlsx_teto_de_linhas(tmp_path, about, rows, monkeypatch):
    monkeypatch.setattr(dataset_schema, 'XLSX_MAX_ROWS', 1)
    with pytest.raises(TooManyRowsForXlsx):
        write_dataset(rows, about, 'xlsx', tmp_path, 'tok')
    assert not list(tmp_path.iterdir())


def test_csv_zip_bom_separador_e_leia_me(tmp_path, about, rows):
    path = write_dataset(rows, about, 'csv', tmp_path, 'tok')
    assert path == tmp_path / 'tok.zip'
    with zipfile.ZipFile(path) as zf:
        assert sorted(zf.namelist()) == ['LEIA-ME.txt', 'dados.csv']
        raw = zf.read('dados.csv')
        leia_me = zf.read('LEIA-ME.txt').decode('utf-8')
    assert raw.startswith(b'\xef\xbb\xbf')
    lines = raw.decode('utf-8-sig').splitlines()
    assert lines[0] == 'ID Lattes;Nome;Artigos;Áreas;Nascimento'
    assert lines[1].startswith(f'{LATTES};')
    assert leia_me == build_about_text(about)


def test_csv_lattes_id_listas_e_escape(tmp_path, about, rows):
    path = write_dataset(rows, about, 'csv', tmp_path, 'tok')
    with zipfile.ZipFile(path) as zf:
        text = zf.read('dados.csv').decode('utf-8-sig')
    df = pl.read_csv(io.StringIO(text), separator=';', infer_schema=False)
    assert df['ID Lattes'].to_list() == [LATTES, '0000000000000001']
    assert df['Nome'].to_list() == ["'=SOMA(1)", "'\tMaria"]
    assert df['Áreas'][0] == 'Saúde; Exatas'
    assert df['Nascimento'].to_list() == ['1980-01-02', '1990-05-06']


def test_parquet_tipos_e_metadados(tmp_path, about, rows):
    path = write_dataset(rows, about, 'parquet', tmp_path, 'tok')
    assert path == tmp_path / 'tok.parquet'
    df = pl.read_parquet(path)
    assert df.columns == ['lattes_id', 'name', 'n', 'areas', 'born']
    assert df.schema['areas'] == pl.List(pl.Utf8)
    assert df.schema['born'] == pl.Date
    assert df['lattes_id'].to_list() == [LATTES, '0000000000000001']
    assert df['name'][0] == '=SOMA(1)'  # sem escape no Parquet
    assert df['areas'][0].to_list() == ['Saúde', 'Exatas']
    assert df['born'].to_list() == [date(1980, 1, 2), date(1990, 5, 6)]

    meta = pl.read_parquet_metadata(path)
    assert json.loads(meta['simcc.spec'])['grain'] == 'researcher'
    assert meta['simcc.generated_at'] == about.generated_at.isoformat()
    assert meta['simcc.data_as_of'] == about.data_as_of.isoformat()
    cols = json.loads(meta['simcc.columns'])
    assert cols[0] == {
        'key': 'lattes_id',
        'label': 'ID Lattes',
        'description': 'Definição de ID Lattes',
        'type': 'string',
    }
    assert json.loads(meta['simcc.notices']) == ['Aviso do grão.']
    assert meta['simcc.about'] == build_about_text(about)


def test_build_about_text(about):
    text = build_about_text(about)
    assert '19/12/2026' in text
    assert '18/12/2026' in text
    assert 'city_code: 2927408' in text
    assert 'institution_id' not in text
    assert '2020 a 2024' in text
    assert '- Nome: Definição de Nome' in text
    assert '- Aviso do grão.' in text
    assert '2021–2025' in text
    assert '2017–2020' in text
    assert 'Fapesb' in text
    assert 'CAPES' in text
    assert 'SIMCC (Observatório de CT&I da Bahia)' in text


def test_build_about_text_sem_data_dos_dados(about):
    text = build_about_text(
        ExportAbout(
            spec=about.spec,
            columns=about.columns,
            notices=[],
            generated_at=about.generated_at,
            data_as_of=None,
        )
    )
    assert 'Data dos dados: não informada' in text
    assert 'Avisos:' not in text


def test_human_file_name(about):
    assert (
        human_file_name(about, 'xlsx') == 'simcc-pesquisadores-2026-12-19.xlsx'
    )
    assert human_file_name(about, 'csv').endswith('.zip')
    assert human_file_name(about, 'parquet').endswith('.parquet')


def test_human_file_name_producao(about):
    spec = DatasetSpec(grain='production', kind='book_chapter', columns=['a'])
    prod = ExportAbout(
        spec=spec,
        columns=about.columns,
        notices=[],
        generated_at=about.generated_at,
        data_as_of=None,
    )
    assert (
        human_file_name(prod, 'csv')
        == 'simcc-producoes-book-chapter-2026-12-19.zip'
    )
