-- Singular dbt test: fails (returns rows) when a species the checklist lists with
-- counties has no row in the checklist mart.
--
-- stg_checklist__species rewrites a synonym to its accepted name (Agapostemon
-- texanus -> subtilior), while the checklist's county rows keep the name as the
-- paper wrote it. A join on the wrong one of the two left the renamed species
-- with no rows, so its map showed no checklist counties. The three names at the
-- end are the ones that did, so the test names them even if the general check
-- were ever loosened.
WITH listed AS (
    SELECT DISTINCT sp.canonical_name
    FROM {{ source('checklist_data', 'species_counties') }} sc
    JOIN {{ ref('stg_checklist__species') }} sp
        ON sp.checklist_name = sc.scientificName
),
expected AS (
    SELECT canonical_name FROM listed
    UNION
    SELECT unnest(['agapostemon subtilior', 'lasioglossum aspilurum', 'lasioglossum synthyridis'])
)
SELECT e.canonical_name
FROM expected e
LEFT JOIN (SELECT DISTINCT canonical_name FROM {{ ref('checklist') }}) c
    ON c.canonical_name = e.canonical_name
WHERE c.canonical_name IS NULL
