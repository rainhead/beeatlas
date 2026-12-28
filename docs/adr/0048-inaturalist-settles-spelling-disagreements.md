# 0048 — iNaturalist settles spelling disagreements between name sources

Date: 2026-11-30
Status: Accepted; amended by [0052](0052-synonyms-the-pipeline-makes-are-data.md): the renames the pipeline makes go to `auto_synonyms.csv` in the export, no longer to a seed
Supersedes [0043](0043-itis-settles-spelling-disagreements.md), which chose ITIS. Keeps everything else 0043 decided: one kept name per species, each other spelling a row in [`occurrence_synonyms.csv`](../../data/dbt/seeds/occurrence_synonyms.csv), old URLs redirected to the kept name's page. Work: `beeatlas-gxli`.

## Context

Under 0043, when our sources spelled one species differently, we kept the spelling ITIS marks valid. The pipeline also follows iNaturalist on its own: when iNaturalist makes a taxon inactive with one successor, `resolve_taxon_ids.generate_inactive_remaps()` writes a synonym from the old name to the successor's into the `auto_synonyms` seed at run time.

The two rules collided. iNaturalist made *Melissodes metenuus* (747205) inactive, with *M. metenua* (1030774) as its successor, so from 2026-11-28 the nightly remapped *metenuus* to *metenua*, while the curated row, citing ITIS, mapped *metenua* to *metenuus*. *M. metenua* was then both a species and a synonym, `assert_no_synonym_survives_as_species` failed the build, and three nightlies in a row published nothing.

ITIS was chosen because it gives a verdict on each spelling. But ITIS changes slowly, and iNaturalist, where most of our records come from, is generally more up to date. On 2026-11-30, of the 19 names 0043 settled, iNaturalist's active species was the name we kept for 16. For two it was the other spelling (*M. metenua*, and *Lasioglossum heterorhinum*, where iNaturalist has no *heterorhinus* at all). For one, *L. allonotus*, iNaturalist holds both spellings as active species.

## Decision

**When our sources spell one species differently, the spelling iNaturalist holds as the active species is the one we keep.** Each other spelling is a row in `occurrence_synonyms.csv` that cites the iNaturalist taxon IDs. Because the curated seed wins over `auto_synonyms` for the same synonym (`int_synonyms`), an iNaturalist remap that agrees with a curated row is dropped quietly, and one that would reverse it can no longer arise from following a different authority.

Where iNaturalist cannot settle it, because it holds both spellings as active species, ITIS's verdict decides. Today that is only *L. allonotus* (iNaturalist 1588473, with its duplicate *allonotum*, 1447898).

So *Melissodes metenua* replaces *M. metenuus*, and *Lasioglossum heterorhinum* replaces *L. heterorhinus*. Their photo-manifest entries (`content/species-photos.toml`) move to the new names.

## Consequences

- The two species pages move to the new names. The old URLs keep working: each old kept name is now a row in the synonym seed, and every such row gets a 301 to the kept name's page.
- When iNaturalist next makes one of our kept names inactive in favour of another spelling, the nightly remaps it by itself, and the curated row for the old direction then has to be reversed by hand, since a curated row wins over the remap. `assert_no_synonym_survives_as_species` fails the build when that is needed, as it did here.
- The ITIS TSNs stay in the seed's source text as a record, but no longer decide anything except a tie inside iNaturalist.

## Rejected alternatives

- **Keep ITIS, and have the inactive remap skip a remap that reverses a curated synonym.** It would have restored the nightly without changing any page, but it keeps us on the slower authority and leaves our names drifting from the iNaturalist records they are built from.
- **Follow GBIF's backbone.** As in 0043: GBIF prefers the neuter ending in *Lasioglossum* even where the epithet is a noun.
