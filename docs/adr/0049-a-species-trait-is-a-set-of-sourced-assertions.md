# 0049 — A species trait is a set of sourced assertions, read by Stelis's taxon reasoning

Date: 2026-12-19
Status: Accepted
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

**A species' traits are the trait assertions that reach it, each naming its source.** Literature assertions are written in the same form as `taxon-traits.rktd`, extended with the fields below, and Stelis's taxon reasoning reads them beside the curated assertions it reads now. Stelis ADR 0021 decides the engine side.

**The beeatlas Stelis graph moves into this repo first.** `beeatlas.rkt` and `taxon-derive.rkt`, the module that reads our marts for taxon reasoning, move here, as Stelis ADR 0020 intends and as salishsea-io already keeps its graph. Only then does the rest begin. Otherwise the fact files would live here while the code that reads them beside our marts lived in Stelis, and every change to either would take two pull requests and a pin move.

1. **One file per source, in this repo.** Assertions live in `content/trait-assertions/<source>.rktd`, beside `content/places.toml`, because they are BeeAtlas's data rather than Stelis's. The atlas's own assertions, today's `taxon-traits.rktd`, move here as the file whose source is the atlas, and its glossary moves into the shared one (decision 3). A file opens with its source's key in the publications register.

   **Publications are recorded once, in `content/publications.toml`.** Today a citation is free text wherever it is used: a constant in `checklist_pipeline.py`, the `source` column of `occurrence_synonyms.csv`, and short codes such as `fowler` that four templates each turn into a display name. The register holds each publication BeeAtlas cites, under a short key (`cane-2007`), with the full citation, a DOI or URL, and its terms of use. The atlas's own file uses the key `beeatlas`. TOML is already the format of our hand-curated content (`places.toml`, `species-photos.toml`). Stelis does not read the register, since Racket has no TOML reader in its standard library; it passes source keys through, the page looks each one up, and the site build fails on a key the register lacks.

2. **An assertion keeps the source's own structure.** One assertion is one thing the source reports about one taxon. Cane's "L, M" becomes two assertions, each citing its observer; "L+M" becomes one assertion listing both materials. Nest site, material and the part of the nest (cell, partition, plug) sit together in one `nest` assertion, so a material stays with the site it was reported from. Optional fields: `qualifier` (`uncertain`, for the source's "?"), `cited` (the primary reference behind a compiled assertion), `locator` (`Table 1`, a page), `verbatim` (the source's wording, when the glossary term replaces it), `region`, and `sex` or `caste`. A flight season is one assertion holding one or more month ranges, one for each generation the source reports. The grammar for every form (the source header, groups, corrections, flight seasons, `atlas-name`, the glossary) is written down with the parser change, before the first file is transcribed.

   ```racket
   (species "Osmia integra"
     (nest (site surface) (material mud) (part partition plug)
           (qualifier uncertain) (cited "Hicks 1926") (locator "Table 1"))
     (nest (site soil) (material leaf-pulp) (part partition plug)
           (cited "Gordon 2003") (locator "Table 1")))
   ```

3. **Every value is defined once, in a shared glossary.** One glossary file in the same directory defines each value for the trait and property it belongs to, so `nest/site/wood` and `nest/material/wood-chips` are different entries. It also defines each region. A source's term that fits no existing value adds one, in the same change. It is not filed under the nearest value, and the source's wording stays in `verbatim`. Each region is listed with its relation to Washington (within it, overlapping it, adjacent, or elsewhere), and the page labels assertions by that relation. An assertion without a region says nothing about where; one that covers a species' whole range says so explicitly.

4. **An assertion names a taxon the way the source prints it.** A species joins our taxonomy by its binomial, ignoring case; a higher rank joins by rank and name. Where the printed name differs from ours, an `atlas-name` field gives the curator's reading of which atlas taxon it means. Where the printed name covered what are now several species, and the curator cannot say which the source observed, `atlas-name` lists them all. The assertion is then shown on each of those species with a remark that the source's name covered them all. This never adds a row to `occurrence_synonyms.csv`, whose rows also create page redirects (ADR 0048). A source's subgenus or group joins ours by name only when it means the same set of species. Otherwise, as for Michener's Group 1 or Cane's older *Osmia* subgenera, the file defines the group and lists its members in our taxonomy. We transcribe assertions only about taxa in the atlas, so an assertion that joins nothing is a typo. In a `checked` file it fails the build, and a parse-only check that this repo's CI runs on any pull request touching `content/trait-assertions/` catches it there first.

5. **Every assertion that reaches a species is shown, fewest species first.** The Traits section lists literature assertions in a list of their own, beside the rows it shows today. Each comes with its source, its region and the taxon or group it came from, ordered by how many atlas species that taxon or group covers, so a species assertion comes first and a genus assertion last: "*Megachile* Group 1 (Michener 2007): leaf pieces". Where sources disagree, all are shown; we do not choose for the reader.

6. **Corrections outrank assertions, as Stelis ADR 0009 decides.** There are three cases, handled differently:
   - **We transcribed it wrongly.** Fix the row in the source's file.
   - **The source is wrong.** Write a correction in the atlas's file naming the assertion it overrules, with `replace` or `retract` and the reason. It names the source, taxon and trait, plus whichever further fields (`cited`, `locator`, region, sex) it takes to match exactly one assertion, and it always states the overruled value; Stelis refuses a correction that matches more than one. A `replace` is shown as the atlas's assertion, with its reason and the assertion it overruled. A `retract` shows the source and the reason in place of the value. Either way a reader sees that the source was corrected. These corrections are only for literature assertions; values in the `species_traits` mart are still corrected in `bee_traits_corrections.csv`.
   - **Sources genuinely disagree.** Change nothing; both are shown.

7. **A file is published only after a curator has checked it.** Each file carries a status, `draft` or `checked`. Stelis publishes only `checked` files. It parses `draft` files on every build too, and reports their errors without failing, so mistakes surface before a curator checks the file. A transcription made by an agent lands as `draft`, and becomes `checked` when a curator has compared every assertion with the source. An assertion added to a `checked` file, or an existing one edited, including to fix a transcription error, carries its own `draft` status until a curator has compared it with the source, so the rest of the file stays published. These are the credibility-critical curated data ADR 0010 means, and commit review alone does not compare a table with its PDF.

8. **Flight seasons are recorded now and compared with the records later.** A season is transcribed with its region and its sex or caste. The comparison with our records, counting the records that fall outside a published season, is designed when seasons are transcribed, and these constraints are already known:
   - **No sex or caste on records.** Our occurrence data has neither, so a season for one sex can't yet be compared.
   - **Region boundaries.** Limiting the count to a season's region needs each glossary region to name a geography we hold.
   - **Not in dbt.** dbt can't read the fact files, so the comparison is a task after taxon reasoning and needs an artifact of its own.

   Whatever its form, it is an editorial flag in the sense of Stelis ADR 0006: counts beside the season, never a gate.

9. **The existing per-species traits stay as they are, for now.** The rows the page shows from the `species_traits` mart, and its sentences from taxon reasoning, are unchanged. Literature assertions are a separate list beside them. Turning the mart's values into assertions would put a second `nesting` vocabulary into the input of Stelis's cuckoo-bee dependency edges. It would also cite Bee-Gap for the one value a correction replaced, and present the genus table we inferred from Bee-Gap as if Bee-Gap had stated it. Bringing the two together is a later decision.

**Not decided here: one value per species.** A filter such as "nests built with mud", or a single trait chip, needs one answer per species when assertions from different ranks, or about different sexes, disagree. Nothing needs that yet: there are no trait filters, and the chips read the mart's per-species columns. It gets an ADR of its own when trait filtering is built, decided from the assertions transcribed by then, as Stelis ADR 0008 decides overrides "from a real lineage, not in the abstract". Reviews of this ADR's drafts found the cases it must handle: a group inside a genus (*M. montivaga*, Group 1 and *Megachile*), a nest's site and material decided separately, assertions about one sex or caste, and a name that covered several species.

The first sources are Cane et al. 2007 for *Osmia* and Michener 2007 for *Megachile*, then flight seasons.

## Consequences

- The work goes in this order: the graph and its seam move here; Stelis's parser, theory and check command change; this repo moves its Stelis pin and adds `content/trait-assertions/`, the glossary, the atlas's file and the CI check in one pull request; literature files follow as `draft`.
- Stelis's theory changes more than its fields: each assertion gets an identity, so two identical assertions from two sources, or Cane's two *O. integra* nests, stay separate (Stelis ADR 0021 decision 6).
- `species_reasoning.json` gains new keys and keeps its old ones for one release, because a deploy renders against the previous nightly's file. The page treats a file without the new keys as having no literature assertions, so the first deploy after the change renders before the nightly has produced them. `species.json` gets no new trait fields.
- Michener's statements need page numbers in `locator`, and his Group 1 needs its member list, both taken from the book.
- The register starts with the trait sources. Moving the checklist's citation, the synonym sources and the trait-source codes onto it is separate later work; it would also replace the four copied blocks that turn a source code into a name.
- Coverage will be uneven. An absent assertion means only that no source we have transcribed states it.

## Rejected alternatives

- **One CSV row per assertion, as dbt seeds.** It was this ADR's first draft. A flat row cannot keep Cane's "+" apart from his ",", keep a material with its site, or hold a season's two ends without extra columns that stand in for nesting. It would also have been a third trait mechanism beside the mart and the reasoning node.
- **Add a column to `species_traits` for each new trait.** It cannot hold two sources that disagree, an assertion about a region, or one made about a group.
- **Choose one value when sources conflict.** It hides what the literature says, and it puts our judgement where a reader expects a citation.
- **Derive flight season only from our records.** Many species have too few records to show a season, and comparing the two is the point once the comparison is built.
- **Copy a group's assertion down as a species value.** The page would then present Michener's Group 1 statement as if he had said it of *M. montivaga*. Showing an assertion at its own rank is what Stelis's inheritance already does.
- **Map old names through `int_synonyms`.** That map also creates page redirects and is settled by iNaturalist (ADR 0048). It cannot say that a name in an old paper covered what is now two species.
