import argparse
import asyncio
import gc
import gzip
import logging
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from simcc.core.settings import Settings
from simcc.v1.services import powerBi_service

logger = logging.getLogger(__name__)

DEFAULT_OUTPUT_DIR = Path('data/simcc-exports')
FILE_MODE = 0o644
GZIP_CHUNK_BYTES = 1024 * 1024
GZIP_LEVEL = 6

STATIC_FILES: tuple[str, ...] = (
    'dim_titulacao.xlsx',
    'researcher_area_leader.csv',
    'npai.png',
    'iapos.png',
    'DimensaoAno.xlsx',
    'DimensaoTipoProducao.xlsx',
    'platform_image.xlsx',
    'Qualis.xlsx',
    'guidance.csv',
    'supervisor.csv',
    'guidance_per_year.csv',
    'in_progress_per_year.csv',
    'dim_tags.csv',
    'fat_tags.csv',
    'EtapaOrientacao.xlsx',
    'ind_guidance_ori.csv',
    'ind_guidance_distori.csv',
    'ind_guidance_coaut.csv',
    'fat_guidance_history.csv',
    'dim_territorio_identidade.csv',
)

DYNAMIC_FILES: tuple[str, ...] = (
    'fat_area_specialty.csv',
    'fat_great_area.csv',
    'dim_area_specialty.csv',
    'dim_great_area.csv',
    'fat_openalex_researcher.csv',
    'fat_openalex_article.csv',
    'dim_area_leader.csv',
    'dim_city.csv',
    'ufmg_researcher.csv',
    'data.csv',
    'cimatec_graduate_program_student.csv',
    'dim_graduate_program_acronym.csv',
    'graduate_program_researcher_year_unnest.csv',
    'graduate_program_student_year_unnest.csv',
    'dim_departament_technician.csv',
    'dim_departament_researcher.csv',
    'fat_group_leaders.csv',
    'dim_research_group.csv',
    'dim_category_level_code.csv',
    'fat_foment.csv',
    'fat_production_tecnical_year_novo_csv_db.csv',
    'dim_institution.csv',
    'researcher_city.csv',
    'dim_researcher.csv',
    'fat_simcc_bibliographic_production.csv',
    'production_tecnical_year.csv',
    'researcher.csv',
    'article_qualis_year_institution.csv',
    'production_researcher.csv',
    'article_qualis_year.csv',
    'production_year_distinct.csv',
    'production_year.csv',
    'production_coauthors_csv_db.csv',
    'fat_researcher_ind_prod.csv',
    'graduate_program_ind_prod.csv',
    'researcher_production_novo_csv_db.csv',
    'article_distinct_novo_csv_db.csv',
    'production_distinct_novo_csv_db.csv',
    'cimatec_graduate_program_researcher.csv',
    'cimatec_graduate_program.csv',
    'dim_departament.csv',
    'dim_research_project.csv',
    'fat_research_project_foment.csv',
    'dim_bibliographic_production_terms.csv',
    'dim_tecnical_production_terms.csv',
    'fat_event_organization.csv',
    'fat_participation_events.csv',
    'materialized_vision.csv',
    'dim_article_keyword.csv',
    'fat_article_keyword_.csv',
    'fat_article_co_authorship.csv',
    'fat_keywords_cooccurrences.csv',
    'fat_co_authorship.csv',
    'dim_sdg.csv',
    'fat_sdg_articles.csv',
    'fat_sdg_alignment_researcher.csv',
)

ALL_EXPORTS: tuple[str, ...] = STATIC_FILES + DYNAMIC_FILES
STATIC_FILE_SET = frozenset(STATIC_FILES)


@dataclass(slots=True)
class ExportConfig:
    """Configuração de execução para exportação de arquivos."""

    output_dir: Path
    staging_dir: Path
    origin: str
    gzip_enabled: bool = True


@dataclass(slots=True)
class ExportResult:
    """Resultado da geração e publicação de um arquivo de exportação."""

    filename: str
    ok: bool
    elapsed_s: float
    size_bytes: int = 0
    gzip_bytes: int = 0
    error: str | None = None


def compress_gzip(src: Path, dst: Path) -> int:
    """Compacta ``src`` para ``dst`` em streaming e retorna o tamanho final."""
    with (
        src.open('rb') as f_in,
        gzip.open(dst, 'wb', compresslevel=GZIP_LEVEL) as f_out,
    ):
        shutil.copyfileobj(f_in, f_out, length=GZIP_CHUNK_BYTES)
    return dst.stat().st_size


def publish_file(src: Path, dst: Path) -> None:
    """Ajusta permissão de leitura e move atomicamente para o destino."""
    os.chmod(src, FILE_MODE)
    os.replace(src, dst)


async def _generate_file(
    filename: str,
    session: AsyncSession | None,
    origin: str,
) -> None:
    if filename in STATIC_FILE_SET:
        powerBi_service._ensure_static_file(filename)
        return

    if session is None:
        raise RuntimeError(
            f'Sessão de banco obrigatória para gerar {filename}.'
        )

    if filename == 'dim_researcher.csv':
        await powerBi_service.dim_researcher(session, origin)
        return

    fn_name = Path(filename).stem
    generator = getattr(powerBi_service, fn_name)
    await generator(session)


async def _run_and_publish(
    filename: str,
    config: ExportConfig,
    session: AsyncSession | None,
) -> tuple[int, int]:
    staged_file = config.staging_dir / filename
    staged_gz = config.staging_dir / f'{filename}.gz'
    for leftover in (staged_file, staged_gz):
        if leftover.exists():
            leftover.unlink()

    powerBi_service.PATH = str(config.staging_dir)
    await _generate_file(filename, session, config.origin)

    if not staged_file.exists():
        raise FileNotFoundError(
            f'Gerador não produziu o arquivo esperado: {staged_file}'
        )

    size_bytes = staged_file.stat().st_size
    gzip_bytes = 0
    if config.gzip_enabled and filename.endswith('.csv'):
        gzip_bytes = compress_gzip(staged_file, staged_gz)
        publish_file(staged_gz, config.output_dir / f'{filename}.gz')

    publish_file(staged_file, config.output_dir / filename)
    return size_bytes, gzip_bytes


async def export_single(
    filename: str,
    config: ExportConfig,
    session: AsyncSession | None,
) -> ExportResult:
    """Gera, opcionalmente compacta e publica um único arquivo."""
    previous_path = powerBi_service.PATH
    start = time.perf_counter()

    try:
        size_bytes, gzip_bytes = await _run_and_publish(
            filename, config, session
        )
        elapsed = round(time.perf_counter() - start, 3)
        return ExportResult(
            filename=filename,
            ok=True,
            elapsed_s=elapsed,
            size_bytes=size_bytes,
            gzip_bytes=gzip_bytes,
        )
    except Exception as exc:
        elapsed = round(time.perf_counter() - start, 3)
        for leftover in (
            config.staging_dir / filename,
            config.staging_dir / f'{filename}.gz',
        ):
            if leftover.exists():
                leftover.unlink()
        logger.exception('Falha ao gerar %s', filename)
        return ExportResult(
            filename=filename,
            ok=False,
            elapsed_s=elapsed,
            error=f'{type(exc).__name__}: {exc}',
        )
    finally:
        powerBi_service.PATH = previous_path
        gc.collect()


def resolve_targets(only: Sequence[str] | None) -> list[str]:
    """Filtra e valida os arquivos solicitados para exportação."""
    if not only:
        return list(ALL_EXPORTS)

    known = set(ALL_EXPORTS)
    unknown = [name for name in only if name not in known]
    if unknown:
        joined = ', '.join(unknown)
        raise ValueError(f'Arquivo(s) desconhecido(s): {joined}')

    requested = set(only)
    return [name for name in ALL_EXPORTS if name in requested]


async def export_all(
    output_dir: Path,
    only: Sequence[str] | None = None,
    *,
    gzip_enabled: bool = True,
    settings: Settings | None = None,
) -> list[ExportResult]:
    """Executa sequencialmente a geração dos arquivos do Power BI."""
    targets = resolve_targets(only)
    output_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = output_dir / '.staging'
    staging_dir.mkdir(parents=True, exist_ok=True)

    needs_db = any(name not in STATIC_FILE_SET for name in targets)
    cfg = settings or Settings()
    results: list[ExportResult] = []

    engine = (
        create_async_engine(cfg.DATABASE_URL, future=True, echo=False)
        if needs_db
        else None
    )
    session_factory = (
        async_sessionmaker(
            engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )
        if engine is not None
        else None
    )

    config = ExportConfig(
        output_dir=output_dir,
        staging_dir=staging_dir,
        origin=cfg.URL,
        gzip_enabled=gzip_enabled,
    )

    try:
        total = len(targets)
        for idx, filename in enumerate(targets, 1):
            if session_factory is not None and filename not in STATIC_FILE_SET:
                async with session_factory() as session:
                    res = await export_single(filename, config, session)
            else:
                res = await export_single(filename, config, None)

            results.append(res)
            status_label = 'OK' if res.ok else 'ERRO'
            logger.info(
                '[%d/%d] %s %s (%.2fs | raw=%dB | gz=%dB)%s',
                idx,
                total,
                status_label,
                res.filename,
                res.elapsed_s,
                res.size_bytes,
                res.gzip_bytes,
                f' -> {res.error}' if res.error else '',
            )
    finally:
        if engine is not None:
            await engine.dispose()
        shutil.rmtree(staging_dir, ignore_errors=True)

    return results


def build_parser() -> argparse.ArgumentParser:
    """Constrói o parser de linha de comando."""
    parser = argparse.ArgumentParser(
        description=(
            'Gera sequencialmente os arquivos estáticos do Power BI '
            'e suas versões .gz.'
        ),
    )
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help='Diretório de saída publicado para o Nginx.',
    )
    parser.add_argument(
        '--only',
        nargs='+',
        default=None,
        help='Lista opcional de arquivos específicos para gerar.',
    )
    parser.add_argument(
        '--no-gzip',
        action='store_true',
        help='Não gera arquivos .csv.gz.',
    )
    parser.add_argument(
        '--allow-partial',
        action='store_true',
        help='Retorna código 0 mesmo se algum arquivo falhar.',
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Ponto de entrada do CLI."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
    )
    args = build_parser().parse_args(argv)
    t0 = time.perf_counter()

    results = asyncio.run(
        export_all(
            output_dir=args.output_dir,
            only=args.only,
            gzip_enabled=not args.no_gzip,
        )
    )

    total_time = round(time.perf_counter() - t0, 2)
    succeeded = [r for r in results if r.ok]
    failed = [r for r in results if not r.ok]
    total_raw = sum(r.size_bytes for r in succeeded)
    total_gz = sum(r.gzip_bytes for r in succeeded)

    logger.info(
        'Concluído em %.2fs: %d/%d OK, %d falhas, raw=%dB, gz=%dB',
        total_time,
        len(succeeded),
        len(results),
        len(failed),
        total_raw,
        total_gz,
    )
    if failed:
        failed_names = ', '.join(r.filename for r in failed)
        logger.error('Arquivos com falha: %s', failed_names)
        if not args.allow_partial:
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
