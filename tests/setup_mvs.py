# ruff: noqa: E501, W291, W293
"""Helper para inicialização de visões materializadas de busca nos testes."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SETUP_MVS_STATEMENTS = [
    'CREATE EXTENSION IF NOT EXISTS unaccent;',
    'CREATE EXTENSION IF NOT EXISTS pg_trgm;',
    """
    CREATE OR REPLACE FUNCTION public.f_unaccent(text)
    RETURNS text
    LANGUAGE sql
    IMMUTABLE
    PARALLEL SAFE
    STRICT
    AS $$
        SELECT public.unaccent('public.unaccent', $1);
    $$;
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_research_dictionary_term_prefix
    ON research_dictionary (public.f_unaccent(lower(term)) text_pattern_ops);
    """,
    """
    DO $$
    BEGIN
      IF NOT EXISTS (
        SELECT 1 FROM pg_ts_config WHERE cfgname = 'pt_unaccent'
      ) THEN
        CREATE TEXT SEARCH CONFIGURATION pt_unaccent ( COPY = portuguese );
        ALTER TEXT SEARCH CONFIGURATION pt_unaccent
          ALTER MAPPING FOR hword, hword_part, word
          WITH unaccent, portuguese_stem;
      END IF;
    END
    $$;
    """,
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_articles AS
    SELECT
        bp.researcher_id,
        bp.id AS source_id,
        'ARTICLE'::text AS source_type,
        bp.title,
        bp.year_,
        oa.abstract,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(bp.title, '')), 'B')
            || setweight(
                to_tsvector('pt_unaccent', coalesce(oa.keywords, '')), 'C'
            )
            || setweight(
                to_tsvector('pt_unaccent', coalesce(oa.abstract, '')), 'D'
            )
        ) AS search_vector
    FROM bibliographic_production bp
    LEFT JOIN openalex_article oa ON oa.article_id = bp.id
    WHERE bp.type = 'ARTICLE';
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_articles_pk '
        'ON mv_search_articles (source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_articles_researcher '
        'ON mv_search_articles (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_articles_vector '
        'ON mv_search_articles USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_books AS
    SELECT
        bp.researcher_id,
        bp.id AS source_id,
        bp.type::text AS source_type,
        bp.title,
        bp.year_,
        NULL::text AS abstract,
        setweight(
            to_tsvector('pt_unaccent', coalesce(bp.title, '')), 'B'
        ) AS search_vector
    FROM bibliographic_production bp
    WHERE bp.type IN ('BOOK', 'BOOK_CHAPTER');
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_books_pk '
        'ON mv_search_books (source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_books_researcher '
        'ON mv_search_books (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_books_vector '
        'ON mv_search_books USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_patents AS
    SELECT
        p.researcher_id,
        p.id AS source_id,
        'PATENT'::text AS source_type,
        p.title,
        CASE
            WHEN p.development_year ~ '^[0-9]+$'
            THEN p.development_year::int
            ELSE NULL
        END AS year_,
        NULL::text AS abstract,
        setweight(
            to_tsvector('pt_unaccent', coalesce(p.title, '')), 'B'
        ) AS search_vector
    FROM patent p;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_patents_pk '
        'ON mv_search_patents (source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_patents_researcher '
        'ON mv_search_patents (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_patents_vector '
        'ON mv_search_patents USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_software AS
    SELECT
        s.researcher_id,
        s.id AS source_id,
        'SOFTWARE'::text AS source_type,
        s.title,
        s.year AS year_,
        NULL::text AS abstract,
        setweight(
            to_tsvector('pt_unaccent', coalesce(s.title, '')), 'B'
        ) AS search_vector
    FROM software s;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_software_pk '
        'ON mv_search_software (source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_software_researcher '
        'ON mv_search_software (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_software_vector '
        'ON mv_search_software USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_events AS
    SELECT
        pe.researcher_id,
        pe.id AS source_id,
        'PARTICIPATION_EVENT'::text AS source_type,
        coalesce(pe.event_name, pe.title, '') AS title,
        pe.year AS year_,
        NULL::text AS abstract,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(pe.event_name, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(pe.title, '')), 'C')
        ) AS search_vector
    FROM participation_events pe;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_events_pk '
        'ON mv_search_events (source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_events_researcher '
        'ON mv_search_events (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_events_vector '
        'ON mv_search_events USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_areas AS
    SELECT
        rae.researcher_id,
        rae.id AS source_id,
        'AREA_SPECIALTY'::text AS source_type,
        replace(coalesce(asp.name, ''), '_', ' ') AS title,
        NULL::integer AS year_,
        NULL::text AS abstract,
        setweight(
            to_tsvector('pt_unaccent', replace(coalesce(asp.name, ''), '_', ' ')), 'A'
        ) AS search_vector
    FROM researcher_area_expertise rae
    JOIN area_specialty asp ON asp.id = rae.area_specialty_id;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_areas_pk '
        'ON mv_search_areas (source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_areas_researcher '
        'ON mv_search_areas (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_areas_vector '
        'ON mv_search_areas USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_search_documents AS
    SELECT researcher_id, source_id, source_type, title, year_, search_vector
    FROM mv_search_articles
    UNION ALL
    SELECT researcher_id, source_id, source_type, title, year_, search_vector
    FROM mv_search_books
    UNION ALL
    SELECT researcher_id, source_id, source_type, title, year_, search_vector
    FROM mv_search_patents
    UNION ALL
    SELECT researcher_id, source_id, source_type, title, year_, search_vector
    FROM mv_search_software
    UNION ALL
    SELECT researcher_id, source_id, source_type, title, year_, search_vector
    FROM mv_search_events
    UNION ALL
    SELECT researcher_id, source_id, source_type, title, year_, search_vector
    FROM mv_search_areas;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_search_docs_pk '
        'ON mv_search_documents (source_type, source_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_docs_researcher '
        'ON mv_search_documents (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_docs_vector '
        'ON mv_search_documents USING GIN (search_vector);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_search_docs_year_researcher '
        'ON mv_search_documents (year_, researcher_id);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_researcher_search AS
    WITH inst_agg AS (
        SELECT
            researcher_id,
            array_agg(DISTINCT institution_id) AS institution_ids,
            array_agg(DISTINCT city_id)
                FILTER (WHERE city_id IS NOT NULL) AS city_ids,
            array_agg(DISTINCT identity_territory)
                FILTER (WHERE identity_territory IS NOT NULL)
                AS identity_territories
        FROM researcher_institution
        GROUP BY researcher_id
    ),
    geo_agg AS (
        SELECT
            ri.researcher_id,
            array_agg(DISTINCT c.ibge_code::text)
                FILTER (WHERE c.ibge_code IS NOT NULL) AS ibge_codes,
            array_agg(DISTINCT m.territory_code)
                FILTER (WHERE m.territory_code IS NOT NULL)
                AS territory_codes
        FROM researcher_institution ri
        JOIN city c ON c.id = ri.city_id
        LEFT JOIN municipality m ON m.ibge_code = c.ibge_code
        GROUP BY ri.researcher_id
    ),
    years_agg AS (
        SELECT
            researcher_id,
            array_agg(DISTINCT year_)
                FILTER (WHERE year_ IS NOT NULL) AS production_years
        FROM mv_search_documents
        GROUP BY researcher_id
    ),
    gp_agg AS (
        SELECT
            researcher_id,
            array_agg(DISTINCT graduate_program_id)
                FILTER (WHERE graduate_program_id IS NOT NULL)
                AS graduate_program_ids
        FROM graduate_program_researcher
        GROUP BY researcher_id
    ),
    coll_agg AS (
        SELECT
            rc.researcher_id,
            array_agg(DISTINCT c.slug)
                FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs
        FROM researcher_collection rc
        JOIN collection c ON c.id = rc.collection_id
        GROUP BY rc.researcher_id
    )
    SELECT
        r.id AS researcher_id,
        r.name,
        r.graduation,
        r.classification,
        r.last_update AS lattes_update,
        coalesce(rp.articles, 0) AS articles,
        coalesce(rp.book_chapters, 0) AS book_chapters,
        coalesce(rp.book, 0) AS books,
        coalesce(rp.patent, 0) AS patents,
        coalesce(rp.software, 0) AS software,
        coalesce(rp.brand, 0) AS brands,
        coalesce(ia.institution_ids, '{}') AS institution_ids,
        coalesce(ia.city_ids, '{}') AS city_ids,
        coalesce(ia.identity_territories, '{}') AS identity_territories,
        coalesce(ga.ibge_codes, '{}') AS ibge_codes,
        coalesce(ga.territory_codes, '{}') AS territory_codes,
        coalesce(gp.graduate_program_ids, '{}') AS graduate_program_ids,
        coalesce(ya.production_years, '{}') AS production_years,
        coalesce(ca.collection_slugs, '{}') AS collection_slugs,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(r.name, '')), 'A')
            || setweight(
                to_tsvector('pt_unaccent', coalesce(r.abstract, '')), 'C'
            )
        ) AS profile_vector
    FROM researcher r
    LEFT JOIN researcher_production rp ON rp.researcher_id = r.id
    LEFT JOIN inst_agg ia ON ia.researcher_id = r.id
    LEFT JOIN geo_agg ga ON ga.researcher_id = r.id
    LEFT JOIN gp_agg gp ON gp.researcher_id = r.id
    LEFT JOIN years_agg ya ON ya.researcher_id = r.id
    LEFT JOIN coll_agg ca ON ca.researcher_id = r.id;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_researcher_id '
        'ON mv_researcher_search (researcher_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_researcher_profile_vector '
        'ON mv_researcher_search USING GIN (profile_vector);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_researcher_name_trgm '
        'ON mv_researcher_search USING GIN (name gin_trgm_ops);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_researcher_institution_ids '
        'ON mv_researcher_search USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_researcher_gp_ids '
        'ON mv_researcher_search USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_researcher_production_years '
        'ON mv_researcher_search USING GIN (production_years);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_researcher_collection_slugs '
        'ON mv_researcher_search USING GIN (collection_slugs);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_articles AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(bp.id ORDER BY bp.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT bp.id) AS production_ids,
            ARRAY_AGG(DISTINCT bp.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object(
                'id', r.id,
                'name', r.name,
                'lattes_id', r.lattes_id
            )) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            bp.title,
            bp.year_,
            bp.doi,
            MAX(bpa.qualis) AS qualis,
            MAX(bpa.jcr) AS jcr,
            MAX(bpa.periodical_magazine_name) AS magazine_name,
            MAX(bpa.issn) AS issn,
            MAX(oa.abstract) AS abstract,
            COALESCE(MAX(oa.citations_count), 0) AS citations_count,
            MAX(oa.landing_page_url) AS landing_page_url,
            MAX(oa.pdf) AS pdf_url,
            MAX(oa.keywords) AS keywords,
            MAX(bp.authors) AS all_authors_raw,
            MAX(oa.language) AS language
        FROM bibliographic_production bp
        JOIN bibliographic_production_article bpa ON bpa.bibliographic_production_id = bp.id
        LEFT JOIN researcher r ON r.id = bp.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = bp.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = bp.researcher_id
        LEFT JOIN openalex_article oa ON oa.article_id = bp.id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = bp.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        WHERE bp.type = 'ARTICLE'
        GROUP BY 
            COALESCE(NULLIF(LOWER(TRIM(bp.doi)), ''), LOWER(UNACCENT(TRIM(bp.title)))),
            bp.title,
            bp.year_,
            bp.doi
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year_ AS year,
        doi,
        qualis,
        jcr,
        magazine_name,
        issn,
        abstract,
        citations_count,
        landing_page_url,
        pdf_url,
        keywords,
        all_authors_raw,
        language,
        (abstract IS NOT NULL AND length(abstract) > 0) AS has_abstract,
        (pdf_url IS NOT NULL AND length(pdf_url) > 0) AS has_open_access_pdf,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(keywords, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(abstract, '')), 'C')
            || setweight(to_tsvector('pt_unaccent', coalesce(magazine_name, '') || ' ' || coalesce(issn, '')), 'D')
        ) AS search_vector
    FROM deduplicated;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_articles_pk '
        'ON mv_canonical_articles (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_doi '
        'ON mv_canonical_articles (doi);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_year '
        'ON mv_canonical_articles (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_citations '
        'ON mv_canonical_articles (citations_count DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_qualis '
        'ON mv_canonical_articles (qualis);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_researchers '
        'ON mv_canonical_articles USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_institutions '
        'ON mv_canonical_articles USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_programs '
        'ON mv_canonical_articles USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_collection_slugs '
        'ON mv_canonical_articles USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_prods '
        'ON mv_canonical_articles USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_articles_vector '
        'ON mv_canonical_articles USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_books AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(bp.id ORDER BY bp.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT bp.id) AS production_ids,
            ARRAY_AGG(DISTINCT bp.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            bp.title,
            bp.year_,
            bp.doi,
            MAX(bpb.isbn) AS isbn,
            MAX(bpb.publishing_company) AS publishing_company,
            MAX(bpb.publishing_company_city) AS publishing_company_city,
            MAX(bp.authors) AS all_authors_raw
        FROM bibliographic_production bp
        JOIN bibliographic_production_book bpb ON bpb.bibliographic_production_id = bp.id
        LEFT JOIN researcher r ON r.id = bp.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = bp.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = bp.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = bp.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        WHERE bp.type = 'BOOK'
        GROUP BY 
            COALESCE(NULLIF(LOWER(TRIM(bpb.isbn)), ''), LOWER(UNACCENT(TRIM(bp.title)))),
            bp.title,
            bp.year_,
            bp.doi
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year_ AS year,
        doi,
        isbn,
        publishing_company,
        publishing_company_city,
        all_authors_raw,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(publishing_company, '') || ' ' || coalesce(publishing_company_city, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(isbn, '')), 'C')
        ) AS search_vector
    FROM deduplicated;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_books_pk '
        'ON mv_canonical_books (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_isbn '
        'ON mv_canonical_books (isbn);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_year '
        'ON mv_canonical_books (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_researchers '
        'ON mv_canonical_books USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_institutions '
        'ON mv_canonical_books USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_programs '
        'ON mv_canonical_books USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_collection_slugs '
        'ON mv_canonical_books USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_prods '
        'ON mv_canonical_books USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_books_vector '
        'ON mv_canonical_books USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_book_chapters AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(bp.id ORDER BY bp.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT bp.id) AS production_ids,
            ARRAY_AGG(DISTINCT bp.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            bp.title,
            bp.year_,
            bp.doi,
            MAX(bpc.isbn) AS isbn,
            MAX(bpc.book_title) AS book_title,
            MAX(bpc.publishing_company) AS publishing_company,
            MAX(bpc.organizers) AS organizers,
            MAX(bpc.start_page) AS start_page,
            MAX(bpc.end_page) AS end_page,
            MAX(bp.authors) AS all_authors_raw
        FROM bibliographic_production bp
        JOIN bibliographic_production_book_chapter bpc ON bpc.bibliographic_production_id = bp.id
        LEFT JOIN researcher r ON r.id = bp.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = bp.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = bp.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = bp.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        WHERE bp.type = 'BOOK_CHAPTER'
        GROUP BY 
            COALESCE(NULLIF(LOWER(TRIM(bpc.isbn)), ''), LOWER(UNACCENT(TRIM(bp.title))) || '_' || LOWER(UNACCENT(TRIM(COALESCE(bpc.book_title, ''))))),
            bp.title,
            bp.year_,
            bp.doi
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year_ AS year,
        doi,
        isbn,
        book_title,
        publishing_company,
        organizers,
        start_page,
        end_page,
        all_authors_raw,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(book_title, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(publishing_company, '') || ' ' || coalesce(organizers, '')), 'C')
            || setweight(to_tsvector('pt_unaccent', coalesce(isbn, '')), 'D')
        ) AS search_vector
    FROM deduplicated;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_chapters_pk '
        'ON mv_canonical_book_chapters (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_isbn '
        'ON mv_canonical_book_chapters (isbn);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_year '
        'ON mv_canonical_book_chapters (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_researchers '
        'ON mv_canonical_book_chapters USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_institutions '
        'ON mv_canonical_book_chapters USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_programs '
        'ON mv_canonical_book_chapters USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_collection_slugs '
        'ON mv_canonical_book_chapters USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_prods '
        'ON mv_canonical_book_chapters USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_chapters_vector '
        'ON mv_canonical_book_chapters USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_software AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(sw.id ORDER BY sw.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT sw.id) AS production_ids,
            ARRAY_AGG(DISTINCT sw.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            sw.title,
            sw.year,
            MAX(sw.platform) AS platform,
            MAX(sw.environment) AS environment,
            MAX(sw.code) AS code,
            MAX(sw.availability) AS availability,
            MAX(sw.financing_institutionc) AS financing
        FROM software sw
        LEFT JOIN researcher r ON r.id = sw.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = sw.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = sw.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = sw.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        GROUP BY 
            COALESCE(NULLIF(LOWER(TRIM(sw.code)), ''), LOWER(UNACCENT(TRIM(sw.title))) || '_' || COALESCE(sw.year::text, '')),
            sw.title,
            sw.year
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year,
        platform,
        environment,
        code,
        availability,
        financing,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(platform, '') || ' ' || coalesce(environment, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(code, '')), 'C')
        ) AS search_vector
    FROM deduplicated;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_software_pk '
        'ON mv_canonical_software (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_code '
        'ON mv_canonical_software (code);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_year '
        'ON mv_canonical_software (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_researchers '
        'ON mv_canonical_software USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_institutions '
        'ON mv_canonical_software USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_programs '
        'ON mv_canonical_software USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_collection_slugs '
        'ON mv_canonical_software USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_prods '
        'ON mv_canonical_software USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_software_vector '
        'ON mv_canonical_software USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_patents AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(p.id ORDER BY p.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT p.id) AS production_ids,
            ARRAY_AGG(DISTINCT p.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            p.title,
            COALESCE(MAX(NULLIF(p.development_year, '')::int), EXTRACT(YEAR FROM MAX(p.grant_date))::int) AS year,
            MAX(p.grant_date) AS grant_date,
            MAX(p.deposit_date) AS deposit_date,
            MAX(p.category) AS category,
            MAX(p.code) AS code,
            MAX(p.details) AS details
        FROM patent p
        LEFT JOIN researcher r ON r.id = p.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = p.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = p.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = p.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        GROUP BY 
            COALESCE(NULLIF(LOWER(TRIM(p.code)), ''), LOWER(UNACCENT(TRIM(p.title)))),
            p.title
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year,
        grant_date,
        deposit_date,
        category,
        code,
        details,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(category, '') || ' ' || coalesce(details, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(code, '')), 'C')
        ) AS search_vector
    FROM deduplicated;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_patents_pk '
        'ON mv_canonical_patents (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_code '
        'ON mv_canonical_patents (code);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_year '
        'ON mv_canonical_patents (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_researchers '
        'ON mv_canonical_patents USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_institutions '
        'ON mv_canonical_patents USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_programs '
        'ON mv_canonical_patents USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_collection_slugs '
        'ON mv_canonical_patents USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_prods '
        'ON mv_canonical_patents USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_patents_vector '
        'ON mv_canonical_patents USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_events AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(pe.id ORDER BY pe.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT pe.id) AS production_ids,
            ARRAY_AGG(DISTINCT pe.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            pe.title,
            pe.event_name,
            pe.year,
            MAX(pe.nature) AS nature,
            MAX(pe.type_participation) AS type_participation,
            MAX(pe.form_participation) AS form_participation
        FROM participation_events pe
        LEFT JOIN researcher r ON r.id = pe.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = pe.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = pe.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = pe.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        GROUP BY 
            COALESCE(NULLIF(LOWER(TRIM(pe.title)), ''), LOWER(UNACCENT(TRIM(pe.event_name)))) || '_' || COALESCE(pe.year::text, ''),
            pe.title,
            pe.event_name,
            pe.year
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        event_name,
        year,
        nature,
        type_participation,
        form_participation,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(event_name, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(nature, '') || ' ' || coalesce(type_participation, '')), 'C')
        ) AS search_vector
    FROM deduplicated;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_events_pk '
        'ON mv_canonical_events (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_year '
        'ON mv_canonical_events (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_researchers '
        'ON mv_canonical_events USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_institutions '
        'ON mv_canonical_events USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_programs '
        'ON mv_canonical_events USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_collection_slugs '
        'ON mv_canonical_events USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_prods '
        'ON mv_canonical_events USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_events_vector '
        'ON mv_canonical_events USING GIN (search_vector);'
    ),
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_research_projects AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(rp.id ORDER BY rp.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT rp.id) AS production_ids,
            ARRAY_AGG(DISTINCT rp.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object(
                'id', r.id,
                'name', r.name,
                'lattes_id', r.lattes_id
            )) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            MAX(rp.project_name) AS title,
            rp.start_year,
            MAX(rp.end_year) AS end_year,
            MAX(rp.status) AS status,
            MAX(rp.nature) AS nature,
            MAX(rp.agency_name) AS agency_name,
            MAX(rp.agency_code) AS agency_code,
            MAX(rp.description) AS description,
            MAX(rp.number_undergraduates) AS number_undergraduates,
            MAX(rp.number_specialists) AS number_specialists,
            MAX(rp.number_academic_masters) AS number_academic_masters,
            MAX(rp.number_phd) AS number_phd
        FROM research_project rp
        LEFT JOIN researcher r ON r.id = rp.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = rp.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = rp.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = rp.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        WHERE NULLIF(TRIM(rp.project_name), '') IS NOT NULL
        GROUP BY
            LOWER(UNACCENT(TRIM(rp.project_name))),
            rp.start_year
    )
    SELECT
        d.canonical_id,
        d.production_ids,
        d.researcher_ids,
        d.institution_ids,
        d.graduate_program_ids,
        COALESCE(d.collection_slugs, '{}') AS collection_slugs,
        d.platform_authors,
        d.title,
        d.start_year AS year,
        d.start_year,
        d.end_year,
        d.status,
        d.nature,
        d.agency_name,
        d.agency_code,
        d.description,
        d.number_undergraduates,
        d.number_specialists,
        d.number_academic_masters,
        d.number_phd,
        (
            SELECT jsonb_agg(DISTINCT jsonb_build_object(
                'agency_name', f.agency_name,
                'agency_code', f.agency_code,
                'nature', f.nature
            ))
            FROM research_project_foment f
            WHERE f.project_id = ANY(d.production_ids)
        ) AS foment,
        (
            SELECT jsonb_agg(DISTINCT jsonb_build_object(
                'name', c.name,
                'lattes_id', c.lattes_id,
                'citations', c.citations,
                'coordinator', c.coordinator
            ))
            FROM research_project_components c
            WHERE c.project_id = ANY(d.production_ids)
        ) AS components,
        (
            SELECT jsonb_agg(DISTINCT jsonb_build_object(
                'title', p.title,
                'type', p.type
            ))
            FROM research_project_production p
            WHERE p.project_id = ANY(d.production_ids)
        ) AS productions,
        (
            setweight(to_tsvector('pt_unaccent', coalesce(d.title, '')), 'A')
            || setweight(to_tsvector('pt_unaccent', coalesce(d.description, '')), 'B')
            || setweight(to_tsvector('pt_unaccent', coalesce(d.agency_name, '') || ' ' || coalesce(d.nature, '')), 'C')
        ) AS search_vector
    FROM deduplicated d;
    """,
    (
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_projects_pk '
        'ON mv_canonical_research_projects (canonical_id);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_year '
        'ON mv_canonical_research_projects (year DESC);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_researchers '
        'ON mv_canonical_research_projects USING GIN (researcher_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_institutions '
        'ON mv_canonical_research_projects USING GIN (institution_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_programs '
        'ON mv_canonical_research_projects USING GIN (graduate_program_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_collection_slugs '
        'ON mv_canonical_research_projects USING GIN (collection_slugs);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_prods '
        'ON mv_canonical_research_projects USING GIN (production_ids);'
    ),
    (
        'CREATE INDEX IF NOT EXISTS idx_mv_canonical_projects_vector '
        'ON mv_canonical_research_projects USING GIN (search_vector);'
    ),
    """
    CREATE TABLE IF NOT EXISTS mv_refresh_metadata (
        view_name TEXT PRIMARY KEY,
        refreshed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        duration_ms INTEGER
    );
    """,
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_brands AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(p.id ORDER BY p.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT p.id) AS production_ids,
            ARRAY_AGG(DISTINCT p.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            COALESCE(MAX(p.title), '') AS title,
            p.year,
            MAX(p.nature) AS nature,
            MAX(p.goal) AS goal
        FROM brand p
        LEFT JOIN researcher r ON r.id = p.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = p.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = p.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = p.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        GROUP BY LOWER(UNACCENT(TRIM(COALESCE(p.title, '')))), p.year
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year,
        nature,
        goal,
        (setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A') || setweight(to_tsvector('pt_unaccent', coalesce(goal, '')), 'B')) AS search_vector
    FROM deduplicated;
    """,
    'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_brands_pk ON mv_canonical_brands (canonical_id);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_year ON mv_canonical_brands (year DESC);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_researcher_ids ON mv_canonical_brands USING GIN (researcher_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_institution_ids ON mv_canonical_brands USING GIN (institution_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_graduate_program_ids ON mv_canonical_brands USING GIN (graduate_program_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_collection_slugs ON mv_canonical_brands USING GIN (collection_slugs);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_production_ids ON mv_canonical_brands USING GIN (production_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_brands_search_vector ON mv_canonical_brands USING GIN (search_vector);',
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_guidance AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(p.id ORDER BY p.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT p.id) AS production_ids,
            ARRAY_AGG(DISTINCT p.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            COALESCE(MAX(p.title), '') AS title,
            p.year,
            MAX(p.nature) AS nature,
            MAX(p.type) AS type,
            MAX(p.status) AS status,
            MAX(p.oriented) AS oriented
        FROM guidance p
        LEFT JOIN researcher r ON r.id = p.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = p.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = p.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = p.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        GROUP BY LOWER(UNACCENT(TRIM(COALESCE(p.title, '')))), LOWER(UNACCENT(TRIM(COALESCE(p.oriented, '')))), p.year
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year,
        nature,
        type,
        status,
        oriented,
        (setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A') || setweight(to_tsvector('pt_unaccent', coalesce(oriented, '')), 'B')) AS search_vector
    FROM deduplicated;
    """,
    'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_guidance_pk ON mv_canonical_guidance (canonical_id);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_year ON mv_canonical_guidance (year DESC);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_researcher_ids ON mv_canonical_guidance USING GIN (researcher_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_institution_ids ON mv_canonical_guidance USING GIN (institution_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_graduate_program_ids ON mv_canonical_guidance USING GIN (graduate_program_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_collection_slugs ON mv_canonical_guidance USING GIN (collection_slugs);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_production_ids ON mv_canonical_guidance USING GIN (production_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_guidance_search_vector ON mv_canonical_guidance USING GIN (search_vector);',
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_reports AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(p.id ORDER BY p.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT p.id) AS production_ids,
            ARRAY_AGG(DISTINCT p.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            COALESCE(MAX(p.title), '') AS title,
            p.year,
            MAX(p.project_name) AS project_name,
            MAX(p.financing_institutionc) AS financing
        FROM research_report p
        LEFT JOIN researcher r ON r.id = p.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = p.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = p.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = p.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        GROUP BY LOWER(UNACCENT(TRIM(COALESCE(p.title, '')))), p.year
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        year,
        project_name,
        financing,
        (setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A') || setweight(to_tsvector('pt_unaccent', coalesce(project_name, '')), 'B')) AS search_vector
    FROM deduplicated;
    """,
    'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_reports_pk ON mv_canonical_reports (canonical_id);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_year ON mv_canonical_reports (year DESC);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_researcher_ids ON mv_canonical_reports USING GIN (researcher_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_institution_ids ON mv_canonical_reports USING GIN (institution_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_graduate_program_ids ON mv_canonical_reports USING GIN (graduate_program_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_collection_slugs ON mv_canonical_reports USING GIN (collection_slugs);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_production_ids ON mv_canonical_reports USING GIN (production_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_reports_search_vector ON mv_canonical_reports USING GIN (search_vector);',
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_magazine_texts AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(bp.id ORDER BY bp.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT bp.id) AS production_ids,
            ARRAY_AGG(DISTINCT bp.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            COALESCE(MAX(bp.title), '') AS title,
            MAX(bp.title_en) AS title_en,
            bp.year_ AS year,
            MAX(bp.nature) AS nature,
            MAX(bp.language) AS language,
            MAX(bp.means_divulgation) AS means_divulgation,
            MAX(bp.homepage) AS homepage,
            BOOL_OR(bp.relevance) AS relevance,
            BOOL_OR(bp.scientific_divulgation) AS scientific_divulgation,
            MAX(bp.authors) AS all_authors_raw
        FROM bibliographic_production bp
        LEFT JOIN researcher r ON r.id = bp.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = bp.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = bp.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = bp.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        WHERE bp.type = 'TEXT_IN_NEWSPAPER_MAGAZINE'
        GROUP BY LOWER(UNACCENT(TRIM(COALESCE(bp.title, '')))), bp.year_
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        title_en,
        year,
        nature,
        language,
        means_divulgation,
        homepage,
        relevance,
        scientific_divulgation,
        all_authors_raw,
        (setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A') || setweight(to_tsvector('pt_unaccent', coalesce(title_en, '')), 'B')) AS search_vector
    FROM deduplicated;
    """,
    'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_pk ON mv_canonical_magazine_texts (canonical_id);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_year ON mv_canonical_magazine_texts (year DESC);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_researcher_ids ON mv_canonical_magazine_texts USING GIN (researcher_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_institution_ids ON mv_canonical_magazine_texts USING GIN (institution_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_graduate_program_ids ON mv_canonical_magazine_texts USING GIN (graduate_program_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_collection_slugs ON mv_canonical_magazine_texts USING GIN (collection_slugs);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_production_ids ON mv_canonical_magazine_texts USING GIN (production_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_magazine_texts_search_vector ON mv_canonical_magazine_texts USING GIN (search_vector);',
    """
    CREATE MATERIALIZED VIEW IF NOT EXISTS mv_canonical_event_works AS
    WITH deduplicated AS (
        SELECT
            (ARRAY_AGG(bp.id ORDER BY bp.id))[1] AS canonical_id,
            ARRAY_AGG(DISTINCT bp.id) AS production_ids,
            ARRAY_AGG(DISTINCT bp.researcher_id) AS researcher_ids,
            ARRAY_AGG(DISTINCT ri.institution_id) FILTER (WHERE ri.institution_id IS NOT NULL) AS institution_ids,
            ARRAY_AGG(DISTINCT gpr.graduate_program_id) FILTER (WHERE gpr.graduate_program_id IS NOT NULL) AS graduate_program_ids,
            ARRAY_AGG(DISTINCT c.slug) FILTER (WHERE c.slug IS NOT NULL) AS collection_slugs,
            jsonb_agg(DISTINCT jsonb_build_object('id', r.id, 'name', r.name, 'lattes_id', r.lattes_id)) FILTER (WHERE r.id IS NOT NULL) AS platform_authors,
            COALESCE(MAX(bp.title), '') AS title,
            MAX(bp.title_en) AS title_en,
            bp.year_ AS year,
            MAX(bp.nature) AS nature,
            MAX(bp.language) AS language,
            MAX(bp.means_divulgation) AS means_divulgation,
            MAX(bp.homepage) AS homepage,
            BOOL_OR(bp.relevance) AS relevance,
            BOOL_OR(bp.scientific_divulgation) AS scientific_divulgation,
            MAX(bp.authors) AS all_authors_raw,
            MAX(bpew.event_name) AS event_name,
            MAX(bpew.event_classification) AS event_classification,
            MAX(bpew.event_city) AS event_city,
            MAX(bpew.event_year) AS event_year,
            MAX(bpew.proceedings_title) AS proceedings_title,
            MAX(bpew.volume) AS volume,
            MAX(bpew.issue) AS issue,
            MAX(bpew.series) AS series,
            MAX(bpew.start_page) AS start_page,
            MAX(bpew.end_page) AS end_page,
            MAX(bpew.publisher_name) AS publisher_name,
            MAX(bpew.publisher_city) AS publisher_city,
            MAX(bpew.isbn) AS isbn
        FROM bibliographic_production bp
        LEFT JOIN bibliographic_production_work_in_event bpew ON bpew.bibliographic_production_id = bp.id
        LEFT JOIN researcher r ON r.id = bp.researcher_id
        LEFT JOIN researcher_institution ri ON ri.researcher_id = bp.researcher_id
        LEFT JOIN graduate_program_researcher gpr ON gpr.researcher_id = bp.researcher_id
        LEFT JOIN researcher_collection rc ON rc.researcher_id = bp.researcher_id
        LEFT JOIN collection c ON c.id = rc.collection_id
        WHERE bp.type = 'WORK_IN_EVENT'
        GROUP BY LOWER(UNACCENT(TRIM(COALESCE(bp.title, '')))), bp.year_
    )
    SELECT
        canonical_id,
        production_ids,
        researcher_ids,
        institution_ids,
        graduate_program_ids,
        COALESCE(collection_slugs, '{}') AS collection_slugs,
        platform_authors,
        title,
        title_en,
        year,
        nature,
        language,
        means_divulgation,
        homepage,
        relevance,
        scientific_divulgation,
        all_authors_raw,
        event_name,
        event_classification,
        event_city,
        event_year,
        proceedings_title,
        volume,
        issue,
        series,
        start_page,
        end_page,
        publisher_name,
        publisher_city,
        isbn,
        (setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A') || setweight(to_tsvector('pt_unaccent', coalesce(event_name, '')), 'B')) AS search_vector
    FROM deduplicated;
    """,
    'CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_canonical_event_works_pk ON mv_canonical_event_works (canonical_id);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_year ON mv_canonical_event_works (year DESC);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_researcher_ids ON mv_canonical_event_works USING GIN (researcher_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_institution_ids ON mv_canonical_event_works USING GIN (institution_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_graduate_program_ids ON mv_canonical_event_works USING GIN (graduate_program_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_collection_slugs ON mv_canonical_event_works USING GIN (collection_slugs);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_production_ids ON mv_canonical_event_works USING GIN (production_ids);',
    'CREATE INDEX IF NOT EXISTS idx_mv_canonical_event_works_search_vector ON mv_canonical_event_works USING GIN (search_vector);',
]

TEARDOWN_MVS_STATEMENTS = [
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_event_works CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_magazine_texts CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_reports CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_guidance CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_brands CASCADE;',
    'DROP TABLE IF EXISTS mv_refresh_metadata CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_research_projects CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_events CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_patents CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_software CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_book_chapters CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_books CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_canonical_articles CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_researcher_search CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_documents CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_areas CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_events CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_software CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_patents CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_books CASCADE;',
    'DROP MATERIALIZED VIEW IF EXISTS mv_search_articles CASCADE;',
]


async def init_test_mvs(conn: AsyncConnection) -> None:
    """Executa os comandos de criação das MVs no banco de testes."""
    for stmt in SETUP_MVS_STATEMENTS:
        cleaned = stmt.strip()
        if cleaned:
            await conn.execute(text(cleaned))


async def drop_test_mvs(conn: AsyncConnection) -> None:
    """Remove as MVs do banco de testes."""
    for stmt in TEARDOWN_MVS_STATEMENTS:
        cleaned = stmt.strip()
        if cleaned:
            await conn.execute(text(cleaned))
