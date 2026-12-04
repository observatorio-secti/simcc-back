import gzip
import re
import stat
from pathlib import Path

import pytest

from simcc.v1.cli import export_powerbi
from simcc.v1.services import powerBi_service

pytestmark = pytest.mark.unit


def test_cli_covers_all_powerbi_router_endpoints():
    router_path = (
        Path(__file__).resolve().parents[2]
        / 'src'
        / 'simcc'
        / 'v1'
        / 'routers'
        / 'powerBi.py'
    )
    routes = re.findall(
        r"@router\.get\('([^']+)'\)",
        router_path.read_text(encoding='utf-8'),
    )
    expected = {
        'dim_titulacao.xlsx' if r == '/dim_titulacao.csv' else r.lstrip('/')
        for r in routes
    }
    assert set(export_powerbi.ALL_EXPORTS) == expected
    assert len(export_powerbi.ALL_EXPORTS) == len(routes)

    for filename in export_powerbi.DYNAMIC_FILES:
        fn_name = Path(filename).stem
        assert callable(getattr(powerBi_service, fn_name))


def test_resolve_targets_filters_and_rejects_unknown():
    assert export_powerbi.resolve_targets(['dim_city.csv']) == ['dim_city.csv']
    with pytest.raises(ValueError, match='desconhecido'):
        export_powerbi.resolve_targets(['nao_existe.csv'])


@pytest.mark.asyncio
async def test_export_single_publishes_csv_and_valid_gzip(
    tmp_path, monkeypatch
):
    payload = 'id,name\n1,Salvador\n2,Feira de Santana\n'.encode('utf-8')

    async def fake_dim_city(_session):
        Path(powerBi_service.PATH, 'dim_city.csv').write_bytes(payload)

    monkeypatch.setattr(powerBi_service, 'dim_city', fake_dim_city)

    output_dir = tmp_path / 'exports'
    staging_dir = output_dir / '.staging'
    output_dir.mkdir()
    staging_dir.mkdir()

    config = export_powerbi.ExportConfig(
        output_dir=output_dir,
        staging_dir=staging_dir,
        origin='http://localhost',
        gzip_enabled=True,
    )
    res = await export_powerbi.export_single(
        'dim_city.csv',
        config,
        session=object(),
    )

    assert res.ok is True
    assert res.size_bytes == len(payload)
    assert res.gzip_bytes > 0

    csv_path = output_dir / 'dim_city.csv'
    gz_path = output_dir / 'dim_city.csv.gz'
    assert csv_path.read_bytes() == payload
    assert gzip.decompress(gz_path.read_bytes()) == payload
    assert stat.S_IMODE(csv_path.stat().st_mode) == export_powerbi.FILE_MODE
    assert stat.S_IMODE(gz_path.stat().st_mode) == export_powerbi.FILE_MODE
    assert list(staging_dir.iterdir()) == []


def test_main_returns_nonzero_on_failure_unless_allow_partial(
    tmp_path, monkeypatch
):
    async def fake_export_all(
        output_dir, only=None, *, gzip_enabled=True, settings=None
    ):
        return [
            export_powerbi.ExportResult(
                filename='dim_city.csv',
                ok=True,
                elapsed_s=0.1,
                size_bytes=10,
                gzip_bytes=8,
            ),
            export_powerbi.ExportResult(
                filename='fat_simcc_bibliographic_production.csv',
                ok=False,
                elapsed_s=0.2,
                error='TimeoutError: boom',
            ),
        ]

    monkeypatch.setattr(export_powerbi, 'export_all', fake_export_all)

    code_fail = export_powerbi.main(['--output-dir', str(tmp_path)])
    code_ok = export_powerbi.main([
        '--output-dir',
        str(tmp_path),
        '--allow-partial',
    ])

    assert code_fail == 1
    assert code_ok == 0
