-- Checklist parquet mart: county-range assertions from Bartholomew et al. 2024 WA checklist.
-- Architecture: checklist.parquet is a separate mart from occurrences.parquet.
-- Checklist records are county-range assertions (no point coordinates).
-- They MUST NOT appear in int_combined or occurrences.parquet (locked decision, STATE.md).
-- source='checklist' convention: all rows carry source='checklist'.
-- Future sources (GBIF, other Bee Atlas programs) should produce analogous parquet files
-- with their own source= constant and the same 12-column schema.
--
-- Row semantics: one row per individual checklist specimen record (from
-- wa_bee_checklist_records.tsv). Unmatched species+county pairs from
-- wa_bee_checklist.tsv (synonym-resolved names with no matching individual
-- record) are included as a UNION with NULL year/month so they remain visible
-- when no year filter is active. ~85% of rows have real year/month data.
{{ config(
    materialized='external',
    location='target/sandbox/checklist.parquet',
    format='parquet',
    options={'CODEC': "'SNAPPY'"}
) }}

-- One row per accepted species. Two checklist names that resolve to the same accepted
-- name would otherwise multiply the records that join to them.
WITH checklist_species AS (
    SELECT DISTINCT canonical_name, scientificName, genus, specific_epithet
    FROM {{ ref('stg_checklist__species') }}
),

-- Individual records joined to canonical species info. A record's name is resolved to
-- its accepted name first (Agapostemon texanus -> subtilior, Bombus californicus ->
-- fervidus), because the staging model has rewritten the checklist's own names the
-- same way. Joining on the raw names left those species with no records.
matched_records AS (
    SELECT
        sp.canonical_name,
        sp.scientificName,
        sp.genus,
        sp.specific_epithet,
        cr.county,
        cr.year,
        cr.month
    FROM {{ source('checklist_data', 'checklist_records') }} cr
    LEFT JOIN {{ ref('int_synonyms') }} syn
        ON syn.synonym = lower(trim(cr.scientificName))
    JOIN checklist_species sp
        ON sp.canonical_name = COALESCE(syn.accepted_name, lower(trim(cr.scientificName)))
    WHERE cr.county IS NOT NULL AND cr.county != ''
),

-- Species+county pairs that exist in species_counties but have no matching
-- individual records (synonym-resolved names — kept with NULL year/month so
-- they show when no year filter is active)
unmatched_sc AS (
    SELECT
        sp.canonical_name,
        sp.scientificName,
        sp.genus,
        sp.specific_epithet,
        sc.county,
        NULL::BIGINT AS year,
        NULL::BIGINT AS month
    FROM {{ source('checklist_data', 'species_counties') }} sc
    -- The checklist's own name: stg_checklist__species.scientificName is the accepted
    -- name, which differs from sc.scientificName for a species listed under a synonym.
    JOIN {{ ref('stg_checklist__species') }} sp
        ON sp.checklist_name = sc.scientificName
    WHERE NOT EXISTS (
        SELECT 1 FROM matched_records mr
        WHERE mr.scientificName = sp.scientificName
          AND mr.county = sc.county
    )
),

combined AS (
    SELECT * FROM matched_records
    UNION ALL
    SELECT * FROM unmatched_sc
),

-- Enrich with family via iNat lineage
with_lineage AS (
    SELECT
        c.*,
        TRIM(tle.family) AS family
    FROM combined c
    LEFT JOIN {{ ref('stg_inat__canonical_to_taxon_id') }} ctt
        ON ctt.canonical_name = c.canonical_name
    LEFT JOIN {{ ref('stg_inat__taxon_lineage_extended') }} tle
        ON tle.taxon_id = ctt.taxon_id
),

-- County centroid for ecoregion spatial join
county_centroids AS (
    SELECT county, ST_Centroid(geom) AS centroid
    FROM {{ ref('stg_geo__us_counties') }}
),
with_eco AS (
    SELECT cc.county, e.ecoregion_l3
    FROM county_centroids cc
    LEFT JOIN {{ ref('stg_geo__ecoregions') }} e ON ST_Within(cc.centroid, e.geom)
),
eco_dedup AS (
    SELECT DISTINCT ON (county) county, ecoregion_l3
    FROM with_eco
),
eco_fallback AS (
    SELECT county,
        (SELECT ecoregion_l3 FROM {{ ref('stg_geo__ecoregions') }}
         ORDER BY ST_Distance(geom,
             (SELECT centroid FROM county_centroids cc2 WHERE cc2.county = eco_dedup.county))
         LIMIT 1) AS ecoregion_l3
    FROM eco_dedup
    WHERE ecoregion_l3 IS NULL
),
final_eco AS (
    SELECT * FROM eco_dedup WHERE ecoregion_l3 IS NOT NULL
    UNION ALL SELECT * FROM eco_fallback
)
SELECT
    wl.canonical_name,
    TRIM(wl.scientificName)    AS scientificName,
    TRIM(wl.genus)             AS genus,
    TRIM(wl.specific_epithet)  AS specific_epithet,
    wl.family,
    NULL::DOUBLE               AS lat,
    NULL::DOUBLE               AS lon,
    wl.year                    AS year,
    wl.month                   AS month,
    TRIM(wl.county)            AS county,
    fe.ecoregion_l3,
    'checklist'                AS source
FROM with_lineage wl
LEFT JOIN final_eco fe ON fe.county = wl.county
-- The joins come out in thread order, so two builds of the same data wrote the
-- parquet's rows in different orders (beeatlas-3je9's determinism check). No column
-- is a key, so every column orders; rows that tie on all of them are identical.
ORDER BY ALL
