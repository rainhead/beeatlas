# 0049 — A species trait is a set of sourced assertions, read by Stelis's taxon reasoning

Date: 2026-12-19
Status: Proposed
Work: `beeatlas-f2wd`. The engine half is Stelis [ADR 0021](https://github.com/rainhead/stelis/blob/main/docs/adr/0021-taxon-assertions-carry-their-source.md).

## Context

A species page's Traits section has two inputs today.

- **The `species_traits` mart** gives one value per species for each trait (`nesting`, `sociality`, `diet_breadth`, …), each with a `*_source` column. Its seeds are USGS Bee-Gap 2017, a genus table derived from Bee-Gap, Fowler & Droege's list of western pollen specialists, and Bee-Gap's list of cleptoparasite hosts. `bee_traits_corrections.csv` replaces or retracts values a source gets wrong (Stelis ADR 0009).
- **Stelis's taxon reasoning** reads curated **trait assertions** from `taxon-traits.rktd` (in the Stelis repo). Each says that a trait holds for a taxon at some rank (family down to species) and everything below it. It passes them down the rank tree and publishes `species_reasoning.json`, which the page renders as sentences such as "Biastes is cleptoparasitic, inherited from the subfamily Nomadinae". Every value has a definition in the file's glossary (Stelis ADRs 0008 and 0011).

We now want traits from the published literature, and they need more than either input gives.

- **What a nest is built from.** Bee-Gap's `nesting` says only where a bee nests. Cane, Griswold & Parker 2007 (*Ann. Entomol. Soc. Am.* 100:350–358), Table 1, gives nest site and the material of cell partitions and nest plugs for 40 of our 68 checklist *Osmia*. In its codes, "L+M" means leaf pulp and mud used together, while "L, M" means different observers reported different materials.
- **Statements about groups, with exceptions.** Michener, *The Bees of the World* (2nd ed., 2007), says that *Megachile* of his "Group 1", a set of subgenera, "normally use leaf pieces for constructing cells". *M.* (*Chelostomoides*) partitions its nests with resin. He then notes that *M. montivaga*, one of our species, lacks the cutting edges on its mandibles and uses petals instead.
- **Sources disagree.** Cane et al. report mud surface nests for *O. integra* from one observer and leaf-pulp soil nests from another, and do not choose between them.
- **Flight season.** Our records show when a species flies, but many species have very few. A published season is evidence from outside the atlas, and where it disagrees with the records, the disagreement is worth seeing: a misidentification, a regional difference, or a gap in collecting. A season describes a place, and often one sex or caste: Hurd & Michener 1955 describe California, Tepedino & Griswold 1995 the Columbia Basin, and *Bumble Bees of North America* reports queens, workers and males separately.
- **A source's taxa are not always ours.** Cane et al. predate the lumping of *Osmia* subgenera, and in our taxonomy 59 of 70 *Osmia* are *Melanosmia*. A name in a 1955 paper may be a synonym, or may cover what is now two species.

Other traits we expect to record later: how pollen is carried, tongue length, body size, the life stage that overwinters, conservation status, native or introduced, unusual foraging such as oil collecting, and nest associates.

## Decision

**A species' traits are the trait assertions that reach it, each naming its source.** Literature assertions are written in the same form as `taxon-traits.rktd`, extended with the fields below. Stelis's taxon reasoning reads them, so there is one mechanism and one Traits section.

1. **One file per source, in this repo.** Assertions live in `content/trait-assertions/<source>.rktd`, beside `content/places.toml`, because they are BeeAtlas's data rather than Stelis's. The atlas's own assertions, today's `taxon-traits.rktd`, move here as the file whose source is the atlas. A file opens with its source: a key, the full citation, a URL or DOI, and the terms of use.

2. **An assertion keeps the source's own structure.** One assertion is one thing the source reports about one taxon. Cane's "L, M" becomes two assertions, each citing its observer; "L+M" becomes one assertion listing both materials. Nest site, material and the part of the nest (cell, partition, plug) sit together in one `nest` assertion, so a material stays with the site it was reported from. Optional fields: `qualifier` (`uncertain`, for the source's "?"), `cited` (the primary reference behind a compiled claim), `locator` (`Table 1`, a page), `verbatim` (the source's wording, when the glossary term replaces it), `region`, and `sex` or `caste`. A flight season is a first and last month; a species with two generations gets two assertions.

   ```racket
   (species "Osmia integra"
     (nest (site surface) (material mud) (part partition plug)
           (qualifier uncertain) (cited "Hicks 1926") (locator "Table 1"))
     (nest (site soil) (material leaf-pulp) (part partition plug)
           (cited "Gordon 2003") (locator "Table 1")))
   ```

3. **Every value is defined once, in a shared glossary.** One glossary file in the same directory defines each value (`leaf-pulp`, `resin`, `soil`…) and each region. A source's term that fits no existing value adds one, in the same change. It is not filed under the nearest value, and the source's wording stays in `verbatim`. Each region is listed with its relation to Washington (within it, overlapping it, adjacent, or elsewhere), and the page orders and labels assertions by that relation. An assertion without a region says nothing about where; one that covers a species' whole range says so explicitly.

4. **An assertion names a taxon the way the source prints it.** It joins our taxonomy by rank and name. Where the printed name differs from ours, an `atlas-name` field gives the curator's reading of which atlas taxon it means. Where the printed name covered what are now several species, and the curator cannot say which the source observed, `atlas-name` lists them all. The assertion is then shown on each of those species with a remark that the source's name covered them all, and it is never effective (decision 6). This never adds a row to `occurrence_synonyms.csv`, whose rows also create page redirects (ADR 0048). A source's subgenus or group joins ours by name only when it means the same set of species. Otherwise, as for Michener's Group 1 or Cane's older *Osmia* subgenera, the file defines the group and lists its members in our taxonomy. A group counts as one step coarser than its coarsest member. We transcribe assertions only about taxa in the atlas, so an assertion that joins nothing is a mistake and is reported.

5. **Every assertion that reaches a species is shown, most specific first.** The page lists each with its source, its region and the taxon it came from: "*Megachile* Group 1 (Michener 2007): leaf pieces". Where sources disagree, all are shown; we do not choose for the reader.

6. **The most specific rank decides the value used for filtering.** A filter, such as "nests built with mud", or a single trait chip needs one answer per species. That answer is decided separately for each property and each sex or caste:
   - **Per property.** A structured trait's properties are decided one at a time. For nest material, the effective assertions are those that state a material, at the most specific rank that has any: *M. montivaga*'s species assertion (petals) outranks Group 1's (leaf pieces). A species assertion that states only a site does not hide a genus assertion about material. Within one assertion, a site and its materials stay together on the page.
   - **Per sex or caste.** An assertion about one sex or caste outranks only assertions about the same sex or caste, or about no stated sex, and only for that sex or caste. A species assertion about females leaves a genus assertion about males effective.
   - **Not per region.** Region does not change which assertions are effective; it changes how the page orders and labels them.

   A filter matches when any effective assertion has the value. A chip shows a value only when every effective assertion agrees, and otherwise shows nothing.

7. **Corrections outrank assertions, as Stelis ADR 0009 decides.** There are three cases, handled differently:
   - **We transcribed it wrongly.** Fix the row in the source's file.
   - **The source is wrong.** Write a correction in the atlas's file naming the assertion it overrules, with `replace` or `retract` and the reason. It names the source, taxon and trait, plus whichever further fields (value, `cited`, region, sex) it takes to match exactly one assertion; Stelis refuses a correction that matches more than one. The overruled assertion is not published.
   - **Sources genuinely disagree.** Change nothing; both are shown.

8. **A file is published only after a curator has checked it.** Each file carries a status, `draft` or `checked`. Stelis reads only `checked` files. A transcription made by an agent lands as `draft`, and becomes `checked` when a curator has compared every assertion with the source. These are the credibility-critical curated data ADR 0010 means, and commit review alone does not compare a table with its PDF.

9. **A published flight season is compared with the records, and the comparison never blocks.** At build time, outside the reasoning node (a bounded join, which Stelis ADR 0008 leaves to dbt), we count the species' records that fall outside each published season, by month. Only records that the season describes are compared:
   - **Region.** Only seasons whose region is within or overlapping Washington are compared. Where we hold the region's boundary, only records inside it count; otherwise all of the species' records count, and the page says so.
   - **Sex or caste.** A season for one sex or caste is compared only with records of that sex or caste. Records whose sex is unknown are counted separately, not mixed in.

   The page states the counts beside the season: "3 of 41 records fall outside the season Tepedino & Griswold give for the Columbia Basin: 2 in March, 1 in August." Records outside a published window are the direction that carries information when records are few. This is an editorial flag in the sense of Stelis ADR 0006: never a gate and never a new category, just counts.

10. **The existing per-species traits join the same section without moving.** The reasoning node already reads `species_traits.parquet`. It presents those values as assertions from Bee-Gap and Fowler, at species rank, with their sources. Their vocabulary keeps its own glossary entries. Bee-Gap's "Cavity" is a different term from Cane's "wood" or "stem", and is not translated into them. Corrections in `bee_traits_corrections.csv` keep applying in the mart, as now. The seeds stay where they are.

The first sources are Cane et al. 2007 for *Osmia* and Michener 2007 for *Megachile*, then flight seasons.

## Consequences

- Stelis's fact-file parser and inheritance gain the fields, the source header, the directory of files, groups, `atlas-name`, the status, and corrections. A conflict between sources stops being an error and becomes ordinary data. Stelis ADR 0021 records that half.
- The published output stays in `species_reasoning.json`, keyed by species; `species.json` gets no new trait fields. The Traits section in `_pages/species-detail.njk` renders the assertions in place of its separate per-column rows and reasoning sentences.
- Michener's statements need page numbers in `locator`, and his Group 1 needs its member list, both taken from the book.
- Coverage will be uneven. An absent assertion means only that no source we have transcribed states it.

## Rejected alternatives

- **One CSV row per claim, as dbt seeds.** It was this ADR's first draft. A flat row cannot keep Cane's "+" apart from his ",", keep a material with its site, or hold a season's two ends without extra columns that stand in for nesting. It would also have been a third trait mechanism beside the mart and the reasoning node.
- **Add a column to `species_traits` for each new trait.** It cannot hold two sources that disagree, a claim about a region, or a claim made about a group.
- **Choose one value when sources conflict.** It hides what the literature says, and it puts our judgement where a reader expects a citation. The filter rule (decision 6) chooses only which *rank* speaks, never which source.
- **Derive flight season only from our records.** Many species have too few records to show a season, and the comparison is the point.
- **Copy a group's assertion down as a species value.** The page would then present Michener's Group 1 statement as if he had said it of *M. montivaga*. Showing an assertion at its own rank is what Stelis's inheritance already does.
- **Map old names through `int_synonyms`.** That map also creates page redirects and is settled by iNaturalist (ADR 0048). It cannot say that a name in an old paper covered what is now two species.
