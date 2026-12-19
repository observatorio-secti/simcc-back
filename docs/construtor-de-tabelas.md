# Construtor de tabelas (`/v2/datasets`)

A pessoa escolhe o grão (o que é cada linha), colunas de um catálogo fechado, filtros e uma janela de anos. A API devolve a prévia. Admins exportam em XLSX, CSV (ZIP) ou Parquet pelo simcc-admin.

Não é um Excel online: sem fórmulas, médias, pivô ou SQL livre. Os schemas estão em `src/simcc/v2/schemas/dataset.py`.

## Fluxo

```
Front /exportar-dados ──GET catálogo / POST prévia──▶ simcc-back (público)
   │  (admin) POST <admin>/datasets/exports + token do IdP
   ▼
simcc-admin (AdminUser) ──X-Internal-API-Key──▶ POST /v2/internal/datasets/exports
                                                   └─ grava EXPORTS_DIR/<token>.<ext>
Link ──▶ GET /v2/datasets/exports/<token>  (público, 24 h)

Maria ──GET catálogo / POST prévia──▶ simcc-back ──▶ bloco `dataset` ──▶ /exportar-dados
```

## Endpoints

| Método | Rota | Acesso | Resposta |
|---|---|---|---|
| GET | `/v2/datasets/catalog` | público | `DetailResponse[DatasetCatalog]` |
| POST | `/v2/datasets/preview` | público | `DetailResponse[DatasetPreview]`. Corpo: `DatasetSpec` |
| POST | `/v2/internal/datasets/exports` | `X-Internal-API-Key` (fora do OpenAPI) | `DatasetExportResult`. Corpo: `DatasetExportRequest` |
| GET | `/v2/datasets/exports/{token}` | público | O arquivo (`attachment`). 404 se não existir ou tiver mais de 24 h |
| POST | `<simcc-admin>/datasets/exports` | admin (token do IdP) | Repassa corpo e resposta do endpoint interno |

### Erros (envelope da v2)

| Código | Status | Quando |
|---|---|---|
| `validation_error` | 422 | Spec malformada (Pydantic) |
| `invalid_column` | 422 | Chave fora do catálogo ou incompatível com o grão/tipo. `details[].field = "columns"`, `details[].input` = chave recusada, `message` lista as válidas |
| `invalid_filter` | 422 | Filtro que não vale no grão (ex.: `qualis` fora de `production` + `article`) |
| `too_many_rows_for_xlsx` | 422 | XLSX com mais de 100 mil linhas. A mensagem sugere CSV ou Parquet |
| `query_timeout` | 504 | Consulta passou do `statement_timeout` (10 s na prévia, 120 s na exportação) |
| `not_found` | 404 | Download inexistente, expirado ou token fora do padrão |

### Exemplo

```json
POST /v2/datasets/preview
{
  "grain": "researcher",
  "columns": ["name", "lattes_id", "institutions", "articles_a1", "articles_a2", "books", "patents"],
  "filters": {"collection": ["simcc"], "graduate_program_id": ["…"]},
  "window": {"year_start": 2021, "year_end": 2024},
  "sort": {"key": "articles_a1", "order": "desc"}
}
```

## Grãos

| Grão | Cada linha | Membros usados nas métricas |
|---|---|---|
| `researcher` | Um pesquisador | Ele mesmo |
| `graduate_program` | Um programa | Corpo docente CAPES (`graduate_program_member`). Docentes sem currículo no SimCC contam em `members_total`, não nas métricas |
| `institution` | Uma instituição | Pesquisadores vinculados (`researcher_institution`) |
| `research_group` | Um grupo de pesquisa | Membros (`research_group_researcher`, atualizado pelo ETL a partir do ODA) |
| `production` | Uma produção do tipo `kind` | Autores com currículo no SimCC |

Avisos que acompanham cada grão (catálogo, prévia, LEIA-ME):
- Grãos coletivos: cada produção conta uma vez por linha, pela mesma regra do site (DOI ou título + ano, `mv_canonical_*`). Somar linhas repete produções em coautoria entre programas, instituições ou grupos.
- `researcher`: somar a coluna de vários pesquisadores repete produções em coautoria.
- Listas na célula vêm separadas por `; `.

## Colunas

`grains` abreviado: R = researcher, P = graduate_program, I = institution, G = research_group, X = production.

### Atributos

| Chave | Rótulo | Tipo | Grãos | Observação |
|---|---|---|---|---|
| `name` | Nome | string | R P I G | |
| `acronym` | Sigla | string | P I | |
| `lattes_id` | ID Lattes | string | R | Sempre texto (16 dígitos) |
| `orcid` | ORCID | string | R | |
| `graduation` | Maior titulação | string | R | Opções do filtro vêm do banco |
| `classification` | Classificação | string | R | |
| `institutions` | Instituições | list | R X | Siglas |
| `graduate_programs` | Programas de pós-graduação | list | R X | Via `graduate_program_member` em R |
| `research_groups` | Grupos de pesquisa | list | R | |
| `city` | Cidade | string | R | |
| `identity_territories` | Territórios de identidade | list | R | |
| `collections` | Coleções | list | R | `simcc`, `fomento` |
| `lattes_updated_at` | Atualização do Lattes | date | R | |
| `institution` | Instituição (sede) | string | P G | |
| `area` | Área | string | P G | Opções do filtro vêm do banco (grande área) |
| `modality` | Modalidade | string | P | Opções do filtro vêm do banco (modalidade de bolsa) |
| `rating` | Conceito CAPES | string | P | |
| `code` | Código CAPES | string | P | |
| `members_total` | Membros | integer | P I G | P: corpo docente CAPES |
| `members_linked` | Membros com currículo no SimCC | integer | P | |
| `leaders` | Líderes | list | G | |
| `title` | Título | string | X | |
| `year` | Ano | integer | X | |
| `doi` | DOI | string | X | article, book, book_chapter |
| `authors` | Autores no SimCC | list | X | Só autores com currículo na plataforma |
| `qualis` | Qualis | string | X (article) | Ver regra do Qualis |
| `magazine` | Periódico | string | X (article) | |
| `issn` | ISSN | string | X (article) | Texto |
| `jcr` | JCR | string | X (article) | |
| `citations` | Citações | integer | X (article) | OpenAlex. A chave `citations` vale em R P I G (soma, ver Métricas) e em X só para `article` |
| `isbn` | ISBN | string | X (book, book_chapter, event_work) | Texto |
| `publisher` | Editora | string | X (book, book_chapter) | |
| `book_title` | Livro | string | X (book_chapter) | |
| `patent_code` | Código da patente | string | X (patent) | Texto |
| `category` | Categoria | string | X (patent) | |
| `deposit_date` | Depósito | date | X (patent) | |
| `grant_date` | Concessão | date | X (patent) | |
| `platform` | Plataforma | string | X (software) | |
| `event_name` | Evento | string | X (event, event_work) | |
| `participation` | Forma de participação | string | X (event) | |
| `nature` | Natureza | string | X (event, guidance, brand, magazine_text, event_work, research_project) | |
| `status` | Situação | string | X (research_project, guidance) | |
| `start_year` | Ano de início | integer | X (research_project) | |
| `end_year` | Ano de término | integer | X (research_project) | |
| `agency` | Financiador | string | X (research_project) | |

### Métricas (R P I G, com a janela de anos)

| Chave | Rótulo | Fonte |
|---|---|---|
| `articles` | Artigos | `mv_canonical_articles` |
| `articles_a1` … `articles_a4`, `articles_b1` … `articles_b4`, `articles_c` | Artigos A1 … C | `qualis` da canônica |
| `articles_not_rated` | Artigos sem Qualis | `SQ`, `NP` ou nulo |
| `citations` | Citações (soma) | `citations_count` dos artigos |
| `books` | Livros | `mv_canonical_books` |
| `book_chapters` | Capítulos | `mv_canonical_book_chapters` |
| `patents` | Patentes | `mv_canonical_patents` |
| `software` | Softwares | `mv_canonical_software` |
| `brands` | Marcas | `mv_canonical_brands` |
| `events` | Participações em eventos | `mv_canonical_events` |
| `event_works` | Trabalhos em eventos | `mv_canonical_event_works` |
| `research_projects` | Projetos de pesquisa | `mv_canonical_research_projects` |
| `guidance` | Orientações | `mv_canonical_guidance` |
| `reports` | Relatórios técnicos | `mv_canonical_reports` |
| `magazine_texts` | Textos em jornais e revistas | `mv_canonical_magazine_texts` |

No grão `researcher`, a contagem é das canônicas em que ele está em `researcher_ids`. Nos grãos coletivos, é `COUNT(DISTINCT canonical_id)` das canônicas com algum membro em `researcher_ids`.

## Filtros

Campos de `DatasetFilters`. `collection` é obrigatório (padrão `["simcc"]`): `simcc` = instituições parceiras; `fomento` = bolsistas fornecidos pela Fapesb. `qualis` só vale em `production` + `article`. `graduate_program_id` usa o corpo docente CAPES (`graduate_program_member`).

## Arquivos

| Formato | Conteúdo | Teto |
|---|---|---|
| `xlsx` | Aba "Dados" + aba "Sobre" | 100 mil linhas |
| `csv` | ZIP com `dados.csv` (`;`, UTF-8 com BOM) + `LEIA-ME.txt` | — |
| `parquet` | zstd; listas como `list<string>`; "Sobre" nos metadados chave-valor | — |

- `lattes_id`, `issn`, `isbn`, `doi` e códigos sempre como texto.
- Células de texto que começam com `=`, `+`, `-` ou `@` recebem `'` na frente (CSV/XLSX).
- "Sobre" / LEIA-ME: spec, filtros, janela, `data_as_of`, data da geração, definição de cada coluna, avisos do grão, regra do Qualis, significado das coleções, origem do vínculo com programa.
- **Regra do Qualis:** a classificação é a do quadriênio 2021–2025; o que não está nele usa 2017–2020.

## Operação

| Setting | Padrão | Uso |
|---|---|---|
| `INTERNAL_API_KEY` | — | Chave do endpoint interno (a mesma em `SIMCC_INTERNAL_API_KEY` no simcc-admin) |
| `EXPORTS_DIR` | `data/dataset-exports` | Onde os arquivos ficam |
| `EXPORTS_BASE_URL` | `URL` | Base pública dos links de download |
| `EXPORTS_TTL_HOURS` | `24` | Validade dos arquivos |

- Prévia: `statement_timeout` de 10 s e cache no Redis pelo hash da spec. Exportação: 120 s.
- Arquivo: `<token>.<xlsx|zip|parquet>` mais `<token>.json` (nome legível, formato, data). Token: `secrets.token_urlsafe(24)`; o download só aceita `^[A-Za-z0-9_-]{16,64}$`.
- XLSX: a consulta lê no máximo 100 mil + 1 linhas; passou disso, 422 `too_many_rows_for_xlsx` sem gravar nada.
- O link é `<EXPORTS_BASE_URL ou URL sem barra final>/v2/datasets/exports/<token>`.
- Limpeza dos arquivos vencidos (e dos `.json`) a cada exportação. O download confere a idade e responde 404 depois do prazo.
- Produção: volume nomeado `simcc_dataset_exports:/app/data/dataset-exports` no serviço `api`, para sobreviver ao `--force-recreate`.
- Nginx: `proxy_read_timeout 180s` em `/simcc/admin/datasets/`. O download passa pelo bloco `/simcc/api/` atual.
