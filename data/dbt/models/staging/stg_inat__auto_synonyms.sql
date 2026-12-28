-- Synonyms the pipeline makes by itself: when iNaturalist retires a taxon in favour of
-- exactly one other, resolve_taxon_ids.generate_inactive_remaps() writes the old name
-- and its replacement to auto_synonyms.csv in the export. int_synonyms combines them
-- with the curated and GBIF synonyms.
--
-- In the export, not in seeds/, because the site render reads the same file and it has
-- to travel with the nightly's build (ADR 0052).
--
-- Table, not view: a view would keep the path of the export it was built from.
{{ config(materialized='table') }}

SELECT synonym, accepted_name, source
FROM read_csv(
    '{{ env_var("EXPORT_DIR") }}/auto_synonyms.csv',
    delim = ',',
    quote = '"',
    escape = '"',
    header = true,
    columns = {
        'synonym': 'VARCHAR',
        'accepted_name': 'VARCHAR',
        'source': 'VARCHAR'
    }
)
