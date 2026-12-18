# Changelog da API v2

O contrato publicado é o `/v2/openapi.json`, versionado em [`openapi-v2.json`](openapi-v2.json). Os tipos do front devem ser gerados a partir dele, e não do `/openapi.json` mesclado (V1 + V2), que sobrescreve componentes de mesmo nome.

Toda mudança de contrato altera esse arquivo e aparece no diff do PR (teste `tests/v2/unit/test_openapi_contract.py`).

## 2026-12-19 — Construtor de tabelas (`/v2/datasets`)

### Acréscimos (não quebram)

- `GET /v2/datasets/catalog`: grãos (`researcher`, `graduate_program`, `institution`, `research_group`, `production`), colunas (chave, rótulo, definição, grupo, papel, tipo, grãos e tipos aceitos), filtros, formatos (`xlsx` com teto de 100 mil linhas, `csv`, `parquet`) e coleções (`simcc`, `fomento`). Os filtros `graduation`, `area` e `modality` trazem as opções vindas do banco.
- `POST /v2/datasets/preview`: recebe uma `DatasetSpec` e devolve até 50 linhas, `total_rows` e os avisos do grão. Métricas vêm das `mv_canonical_*` e respeitam a janela de anos. Nos grãos coletivos, cada produção conta uma vez por linha (`COUNT(DISTINCT canonical_id)`). Timeout de 10 s (504 `query_timeout`) e cache pelo hash da spec.
- `GET /v2/datasets/exports/{token}`: download do arquivo exportado (`attachment`, nome legível), válido por 24 h. 404 `not_found` se não existir, expirou ou o token for inválido.
- `POST /v2/internal/datasets/exports` (fora do OpenAPI, protegido por `X-Internal-API-Key`): gera XLSX, CSV (ZIP) ou Parquet e devolve `url`, `file_name`, `rows`, `size_bytes`, `expires_at` e `data_as_of`. XLSX acima de 100 mil linhas responde 422 `too_many_rows_for_xlsx`. Consulta acima de 120 s responde 504 `query_timeout`.
- Erros 422 novos: `invalid_column` (um detalhe por chave recusada, com a lista das válidas) e `invalid_filter` (ex.: `qualis` fora de `production` + `article`).

## 2026-12-14 — Programas multi-instituição e corpo docente completo

### Acréscimos (não quebram)

- `/v2/graduate-program` e `/v2/graduate-program/{program_id}`:
  - `GraduateProgramSummary` e `GraduateProgramDetail` passam a retornar `is_associative`, `headquarters` (sede) e `partner_institutions` (demais associadas, parceiras ou externas), além de `counts` (`researchers`, `researchers_linked`, `research_lines`). No detalhe, cada `ProgramInstitution` inclui `email`, `phone` e `site` quando disponíveis.
  - `institution_id` e `institution` permanecem preenchidos com a sede (quando parceira) para compatibilidade retroativa.
  - Filtro `institution_id`, faceta `institution` e `InstitutionCounts.graduate_programs` passam a considerar também instituições associadas via `graduate_program_institution`.
  - `counts.researchers` passa a refletir o total oficial CAPES (`graduate_program_member`), enquanto `counts.researchers_linked` informa quantos docentes possuem perfil indexado no SIMCC.
- Novo endpoint `GET /v2/graduate-program/{program_id}/researchers`: lista paginada com todos os docentes do programa (vinculados ao SIMCC + apenas CAPES), com busca `q`, filtro `only_linked` e bloco `counts` (`total`, `linked`, `unlinked`).

### Operação

- Migrações `c8d9e1f2a3b4` (`graduate_program_institution`) e `d9e0f1a2b3c4` (`graduate_program_member`): aplicar em `write_db` e `read_db` antes de rodar o ETL.

## 2026-11-20 — Fases 0, 1 e 2 (branch `feat/v2-contrato`)

### Mudanças que quebram o front atual

Precisam ser publicadas junto com a versão do front que as consome.

| Onde | Antes | Agora | Ajuste no front |
| --- | --- | --- | --- |
| Rotas de detalhe (`/v2/production/{kind}/{id}`, `/v2/researcher/{id}`) | Objeto solto | `{ data, meta }` | Ler `body.data` |
| Erros | `{ detail: "..." }` ou `{ detail: [...] }` | `{ error: { code, message, details[] } }` | Ler `error.code` e `error.message` |
| Tipos de produção em `source_type`, `matches.by_type`, `matches.items[].source_type`, faceta `source_type` e `/v2/suggestion` | `ARTICLE`, `BOOK_CHAPTER`, `PARTICIPATION_EVENT`, `AREA_SPECIALTY`, `PROFILE`... | `article`, `book_chapter`, `event`, `area_specialty`, `profile`... | Comparar com os valores novos. Na entrada, os antigos continuam aceitos |
| Trecho destacado (`matches[].snippet` em pesquisadores e produções) | Texto com `[[termo]]` ou `<b>termo</b>` | Texto puro + `highlights: [início, fim)[]` em unidades UTF-16 | `snippet.slice(início, fim)` |
| `magazine.qualis` em artigos | Texto livre (`A1`, `SQ`, `NP`, `None`) | Enum `A1`…`C` ou `null`, mais `qualis_status` (`not_rated`, `not_applicable`) | Exibir `qualis_status` quando `qualis` for `null` |
| `magazine.jcr` em artigos | `string` | `number \| null` | — |
| Faceta e filtro `qualis` em artigos | Valores do banco (`SQ`, `NP`...) | `A1`…`C`, `not_rated`, `not_applicable` | `SQ`/`NP` ainda aceitos na entrada |
| `ArticleDetail.keywords` | `string` | `string[]` | — |
| `/v2/researcher` | Campo `summary` (sempre `null`) | Removido | — |
| `/v2/analytics` | `data[].date` em `YYYYMMDD` | ISO (`2026-11-20`) e `meta` | — |

### Campos obsoletos (`deprecated`), removidos na virada

| Campo | Use no lugar |
| --- | --- |
| `researcher_id` em `ResearcherSummary`/`ResearcherDetail` | `id` |
| `image` (caminho relativo) | `image_url` (URL absoluta) |
| Parâmetros `by` e `order` em `/v2/production/*` | `sort_by` e `sort_order` |
| Caminho `/v2/graduate_program` | `/v2/graduate-program` |

### Acréscimos (não quebram)

- `meta.data_as_of` passa a vir preenchido. Antes saía sempre `null` em produção, porque o valor ficava só na memória de um processo que nunca fazia refresh.
- `param` em cada faceta: o nome do filtro correspondente (`institution` → `institution_id`; `year` → `["year_start", "year_end"]`).
- `/v2/institution`: `meta`, `sort`, `filters_applied`, `sort_by`/`sort_order` e detalhe `/v2/institution/{id}` com contagens.
- `/v2/graduate-program`: filtros `institution_id`, `area`, `modality`, `rating`, `state`, `city`; facetas desses campos; item com área, modalidade e conceito; detalhe com linhas de pesquisa e instituição.
- Novos tipos de produção, com lista, detalhe, facetas e os filtros comuns: `/v2/production/brand` (filtro `nature`), `/v2/production/guidance` (`nature`, `type`, `status`) e `/v2/production/report`.
- `/v2/researcher`: filtro `researcher_id`; `counts.guidance` e `counts.reports`.
- `/v2/researcher/{id}?include=education,experience,foment`: formação, experiência profissional e bolsas.
- `authors: { name }[]` em artigos, livros e capítulos, separados de `all_authors_raw` (sem casar com pesquisadores; esses continuam em `platform_authors`).
- `/v2/magazine` e `/v2/magazine/{id}`: busca por nome, filtros `issn` e `qualis`, ordenação por nome ou JCR, faceta `qualis`.
- `/v2/scholarship`: bolsas e auxílios, com filtros `researcher_id`, `institution_id`, `graduate_program_id`, `modality`, `category_level` e facetas.
- `/v2/researcher/{id}/terms`: palavras mais frequentes nos títulos das produções (nuvem de palavras).
- `/v2/metrics/production/{kind}`: série anual `{ period, value }[]` com os mesmos filtros de `/v2/production/{kind}`.
- Exemplos no OpenAPI para `meta`, erro, paginação, faceta e evidência.

### Operação

- Novas MVs: `mv_canonical_brands`, `mv_canonical_guidance`, `mv_canonical_reports` (migração `a1c4e7f2b9d3`). **A rotina de refresh do ETL precisa incluí-las**, na ordem de `SEARCH_MATERIALIZED_VIEWS` (`src/simcc/v2/services/mv_refresh_service.py`), e gravar `mv_refresh_metadata`, de onde sai o `data_as_of`.
- O cache de busca no Redis mudou de versão (`SCHEMA_VERSION = 4`): as entradas antigas deixam de ser lidas no deploy, sem limpeza manual.
- CI: os testes rodam também em PR para `develop` e `main`; o deploy roda só em push na `main`.

## 2026-11-22 — Agrupamento (`group_by`) em `/v2/metrics/production/{kind}`

### Acréscimos (não quebram)

- `/v2/metrics/production/{kind}` passa a aceitar o query param opcional `group_by`:
  - `article`: `qualis` (`A1`…`C`, `not_rated`, `not_applicable`)
  - `guidance`: `nature`, `status`
  - `event`: `nature`, `type_participation`
  - `research-project`: `status`, `nature` (usando `start_year` como `period`)
- Quando `group_by` é informado, `ProductionMetricResponse` inclui `group_by` e cada item de `data` inclui `groups` (`Record<string, number>`, omitindo chaves com contagem `0`). Quando omitido, o payload permanece idêntico ao contrato anterior.
- `/v2/metrics/production/{kind}` passa a aceitar os filtros específicos de cada `{kind}` já existentes em `/v2/production/{kind}` (ex.: `qualis` em `article`, `nature` e `status` em `guidance`).

## 2026-11-22 — Territórios e municípios com código (faceta `territory_city`)

### Mudanças que quebram o front atual

| Onde | Antes | Agora | Ajuste no front |
| --- | --- | --- | --- |
| Faceta `identity_territory` (pesquisadores e produções) | `value` = nome gravado no vínculo | `value` = código SEI (`"5"`), `code` = 5, `label` = nome da referência | Casar pelo `code`. O filtro aceita o código e o nome |
| Território de pesquisadores e produções | Texto livre do vínculo, divisão antiga de 26 territórios | Derivado do município do vínculo, com 27 territórios (Costa do Descobrimento separada do Extremo Sul) | Contagens de Extremo Sul caem e Costa do Descobrimento (27) aparece |

### Acréscimos (não quebram)

- Faceta hierárquica `territory_city` em `/v2/researcher`, `/v2/production/{kind}` e `/v2/graduate-program`: cada território (`value`/`code` SEI) traz `children` com os municípios (`value`/`code` IBGE). O `facet_limit` vale por nível, então os 27 territórios e todos os municípios cabem numa chamada sem passar de 100. A contagem do território é de itens distintos, não a soma dos filhos. Municípios fora da BA ficam num grupo com `value: null`, por último. `param` = `["identity_territory", "city_code"]`; a faceta ignora os filtros de território e de cidade.
- `code` em `FacetItem`: SEI nas facetas de território, IBGE na faceta `city`.
- `covered` em `FacetResult`: itens distintos com algum valor na faceta. Use no lugar da soma dos `count` (ex.: KPI de bolsistas em `modality`).
- Filtro `city_code` (IBGE, lista) em pesquisadores, produções e programas.
- `/v2/graduate-program`: filtro e faceta `identity_territory`, derivados da cidade e UF da sede. Programas cuja sede não casa com um município da referência ficam fora das facetas geográficas.
- O máximo de `facet_limit` é 100 em todas as rotas, por nível nas facetas hierárquicas.

### Operação

- Migração `a7c3e9f1b2d4` (depois de `f1a2b3c4d5e6`, de labs): tabelas `identity_territory` e `municipality`, coluna `city.ibge_code` e `mv_researcher_search` com `ibge_codes` e `territory_codes`.
- Os dados vêm da rotina `seed_geo_reference` do simcc-etl (rotina padrão, antes de `enrich_researcher_institution`). Sem ela, as facetas geográficas saem vazias.
- Cache de busca: `SCHEMA_VERSION = 5`.

## 2026-11-23 — Correção do contrato: schemas de faceta e métrica

- `FacetItem`, `FacetResult`, `SeriesPoint` e `ProductionMetricResponse` voltam a publicar os campos no OpenAPI. Desde a faceta `territory_city` (e, nas métricas, desde o `group_by`), saíam como objeto sem propriedades, e os tipos gerados no front perdiam os campos. As respostas não mudam: `children`, `covered`, `groups` e `group_by` continuam omitidos quando são nulos.
- Teste novo em `tests/v2/unit/test_openapi_contract.py`: nenhum modelo pode sair como objeto sem propriedades.

## 2026-11-23 — Métricas gerais (`/v2/metrics/general`)

### Acréscimos (não quebram)

- `GET /v2/metrics/general`: retorna as contagens únicas de produções (`articles`, `books`, `book_chapters`, `work_in_event`, `patents`, `software`, `brands`) a partir das MVs canônicas e o total de pesquisadores (`researchers`), no envelope `{ data, meta }` com cache Redis (`SearchCacheDep`).

### Operação

- Migração de merge `d9b4f2c6a8e1`: une a linha geográfica (`a7c3e9f1b2d4`) à do módulo de consistência (`c7e2a41f9b36`). A `main` com o PR #24 tem duas heads e o `alembic upgrade head` falha nela; com este merge, há uma head só. A partir de `f1a2b3c4d5e6` (produção), o upgrade roda `4a1b2c3d4e5f`, `c7e2a41f9b36`, `a7c3e9f1b2d4` e `d9b4f2c6a8e1`.

## 2026-11-25 — Tipo do programa (`type`) em `/v2/graduate-program`

### Acréscimos (não quebram)

- `GET /v2/graduate-program`: cada item de `data` (`GraduateProgramSummary`) passa a incluir `type` (ex.: `Mestrado`, `Mestrado/Doutorado`), além do filtro `?type=` e da faceta disjuntiva `facets=type`.

## 2026-11-30 — Contagem Qualis por pesquisador e nuvem de termos por escopo

### Acréscimos (não quebram)

- `GET /v2/researcher?include=qualis_counts`: adiciona `qualis_counts` (`by_qualis`, `total`, `citations`) em cada item de `data`, calculado sobre `mv_canonical_articles` para a página corrente (respeitando `year_start` e `year_end` quando informados, sem a limitação de `per_page <= 50` de `include=matches`). Valores sem estrato (`SQ`, `null`, vazio) são consolidados em `not_rated` para garantir `sum(by_qualis) == total`. Aceita ordenação paginada via `sort_by` em `articles`, `citations` e `qualis_a1`..`qualis_c`, `qualis_not_rated`, `qualis_not_applicable` (padrão `desc`).
- `GET /v2/metrics/terms`: palavras mais frequentes nos títulos das produções agregadas por escopo (`institution_id`, `graduate_program_id`, `researcher_id` — ao menos um obrigatório; `source_type` opcional para filtrar tipos de produção como `article`, agregando todos os 12 tipos canônicos quando omitido; `year_start`, `year_end`, `collection`, `limit`), sem stopwords (incluindo stopwords acadêmicas versionadas em código), com agrupamento singular/plural e `label` com a grafia acentuada mais frequente, usando cache Redis (`SearchCacheDep`). O campo `label` também passa a ser retornado em `GET /v2/researcher/{researcher_id}/terms`.

### Operação

- Cache de busca: `SCHEMA_VERSION = 7`.

## 2026-12-08 — Faceta `collection` em `/v2/researcher`

### Acréscimos (não quebram)

- `GET /v2/researcher?facets=collection`: pesquisadores por coleção, com `value` = slug (o mesmo valor do filtro `collection`) e `label` = nome da coleção. Disjuntiva como as demais: ignora o próprio filtro `collection`.
- `FacetResult.overlap`: quantidade de pesquisadores do resultado em mais de uma coleção. Só aparece na faceta `collection`; nas outras é omitido. Use junto com `covered` para explicar por que a soma dos `count` passa do total.
