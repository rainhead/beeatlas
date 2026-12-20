# CONTEXT.md — Domain Language

Shared vocabulary for BeeAtlas. Use these terms precisely — ambiguity here has caused confusion before. Update this file whenever a term is coined, sharpened, or deprecated. The deeper occurrence data model (five source arms, `tier`/`record_type` facets, `occ_id` vocabulary, identity rule) lives in [docs/domain-model.md](docs/domain-model.md).

## Core Objects

- **Specimen** — a physical bee, the real-world thing. May be represented by an iNat observation (photo posted by collector), an Ecdysis record, both, or neither for months after collection.
- **Sample** — all bees collected off one floral host, by one person, on one day, at one place. Represented by an iNat observation (usually of the plant; occasionally a blank record when bees were collected off a non-plant substrate). Carries sample ID (sequential per person per day) and bee count as metadata.
- **Sample host** (a.k.a. *floral host*) — the plant a sample was collected from, identified by the iNat observation that represents the sample. The *retrospective* host — what bees were actually collected on. Contrast **target host**.
- **Target host** — a plant volunteers are directed to *seek out* because collecting on it is likely to yield wanted bees; the *prospective* counterpart to the sample host. The set is drawn from curated project-leader lists, Washington-endemic native plants, and the hosts of specialist bees.
- **Observation** — a record on iNaturalist. Could represent a specimen (photo posted by collector), a floral host (plant ID), or a sample (collection record with sample ID + bee count metadata).
- **Occurrence record** — any data record of a bee occurrence: an iNat observation or an Ecdysis record.
- **Collection event** — a scheduled group outing; implicitly yields many samples from multiple people. No data record exists for events yet.

## People

- **Collector** — a volunteer, identified by their iNat handle (**self-identified, no auth** — the work half runs on public data). Resolved host-first: `COALESCE(specimen_inat_login, host_inat_login, user_login)` (the sample owner wins over a third-party specimen-photo poster). `display_name` = most-recent `recordedBy`.
- **Roles: reader / author / curator** (v8.0 write layer) — reading is open; authoring notes is allowlist-gated; a curator can take content down without a deploy.
- **Community note** — a free-text note contributed by an author against a species (`canonical_name`), shown on that species page. Named for who writes them, not what they contain: the content is often natural history, but nomenclature, identification tips, and local status are equally in scope. Supersedes the earlier UI label "natural history notes", which described only the commonest case. The stored entity is a **note**; "community notes" is the section as a reader sees it.
- **Expert** — a person whose identifications assert and veto determination trust ([ADR 0033](docs/adr/0033-trust-an-expert-unless-an-expert-disagrees.md)). Status lives in the curated identifier register (`data/dbt/seeds/identifier_register.csv`), which is the single authority — the expert-feed loader (`data/inat_expert_pipeline.py`) and the photo-pipeline trust gate both derive their rosters from it. Ecdysis determiners need no expert flag — determinations there are trusted by ingestion provenance.

## Identification

Trust semantics and evidence are in [ADR 0033](docs/adr/0033-trust-an-expert-unless-an-expert-disagrees.md); the rule in one line: *trust an expert, unless an expert disagrees*.

- **Identification** — a person asserting a taxon for an occurrence record. **Cross-source**: the same person identifying a bee on iNat and determining its Ecdysis specimen has made ONE identification, recorded twice. Only *current* identifications count; superseded ones never count for or against anyone.
- **Determination of record** — for an Ecdysis specimen, the occurrence record's `scientific_name` + `identified_by`, NOT the identifications table (which is attribution/supersession history; the two disagree on 544 known reconciliation rows).
- **Trusted taxon** — per record, the deepest assertion compatible with every current expert assertion (synonyms applied first; a finer-rank ID within a taxon is agreement, not conflict). A record qualifies for taxon T iff T is ancestor-or-self of its trusted taxon. An expert-vs-expert dispute blocks trust only at the disputed depth; non-expert disagreement never vetoes — it surfaces for curation. Computed by `int_trusted_taxon` (dbt).
- **Hedge target / anchor** — a hedged determination (`cf.`/`aff.`/`?`/`X group`/slash) asserts not its face name but its *target*'s **anchor**: the target species' deepest ancestor above species rank (complex → subgenus → genus). *Lasioglossum* `cf. pacatum` asserts the *L. viridatum* complex. ADR 0033 item 9.

## Provenance Facets (the social cut)

The full arm→`tier`→`record_type` mapping, symbology, and URL params live in [docs/domain-model.md](docs/domain-model.md). The vocabulary:

- **`tier`** — *whose work is this?* Two reified values: **`atlas`** (WABA's own work) and **`other`** (expert observations + published literature). Drives the map filter and symbology. **`other` is OFF by default** — it is an overlay you ask for, not the view you land in ([ADR 0041](docs/adr/0041-other-records-are-an-overlay-not-the-default-view.md)); an absent `tier=` param means that default, and show-everything says so explicitly as `tier=atlas,other`.
- **`record_type`** — the per-arm record nature (5 values). Drives the detail card. Orthogonal to `tier` in the UI, though `tier = f(record_type)` in the data.
- **The three-tier mental model** — users think *My specimens / Atlas / Other*, but only `atlas`/`other` are reified. **"Mine" is reached via the orthogonal Collector facet, never a third tier** (no auth on a static site) — this drives the whole work half.
- **`source` is retired** — the old overloaded enum that conflated social provenance, record type, and platform. Decomposed into `tier` + `record_type` (Phase 170); do not reintroduce it as a UI primitive.

## Occurrence Identity

Priority order, prefix literals, the positional-coupling rule, and the same-occurrence rule are in [docs/domain-model.md](docs/domain-model.md) and authoritative in `src/occurrence.ts`. The vocabulary:

- **`occ_id`** — synthetic per-occurrence ID, `{prefix}:N` (`ecdysis:`/`inat:`/`inat_obs:`/`checklist:`). **Same `occ_id` = same occurrence.**
- **`is_provisional`** — TRUE only for a WABA plant-images observation lacking a specimen-count OFV. Do **not** equate `!is_provisional` with "has an Ecdysis record."
- **`waba_specimen`** — an iNat-photo bee specimen catalogued in WABA but not yet in Ecdysis; transient (a standing ~2-year lag), transitions to `ecdysis` once catalogued.
- **`catalog_number`** — the full catalogued identifier as stored, e.g. `WSDA_2303966`. One prefix corpus-wide, and 1:1 with the specimen (46,090 distinct across 46,090 catalogued rows).
- **catalog suffix** — the trailing digit run of a `catalog_number` (`2303966`), which is what the pipeline joins on (`regexp_extract(catalog_number, '[0-9]+$', 0)`) and what the header's search resolves. **Not** an `ecdysis_id`: they are different numbers for the same specimen, and conflating them silently mis-resolves.
- **label number** — the user-facing name for the catalog suffix: what is printed on a physical specimen label and what a curator types to jump to that record ([ADR 0020](docs/adr/0020-catalog-lookup-selects-and-filters-yield.md)). Say "label number" to people, "catalog suffix" in code.

## Places

- **Place** (data model) vs **Region** (map-UI label) — same thing, two names. Every place is a row in `geographies.places` and gets the same machinery: bridge membership, a `/places/<slug>.html` page, an SVG map, a `place=` filter.
- **Place kind** — `site` or `ecoregion_l4`, the one axis on which places differ. A **site** is a hand-curated collecting location in `content/places.toml` with a land owner and permits (WDFW wildlife areas, WTA hike corridors — linear features → ~250m buffer — and so on). An **ecoregion_l4** is an EPA Level IV ecoregion, loaded from the EPA's per-state file and carrying no land owner: nobody owns an ecoregion. Sites are 181 small polygons; the 57 Level IV ecoregions tile the whole state, so nearly every occurrence belongs to one. See [ADR 0035](docs/adr/0035-level-iv-ecoregions-are-places.md).
- **Ecoregion Level III vs Level IV** — Level III (9 in WA, `occurrences.ecoregion_l3`) is a scalar column and its own `FilterState` dimension, multi-select. Level IV (57 in WA) is a *place*, filtered singly through the bridge like any other place. They are different mechanisms for a reason — see the ADR — so "filter by ecoregion" is ambiguous; say which level.
- **Wilderness** (no-collect overlay) — a *distinct* Regions overlay, NOT a Place: designated federal wilderness where collecting is prohibited (the semantic inverse of a permitted Place). Sourced from PAD-US, WA-scoped, Olympic Wilderness carved out (BeeAtlas has a collecting relationship with Olympic NP). Display-only red warning layer — no `FilterState` dimension, no place membership. See [ADR 0012](docs/adr/0012-wilderness-no-collect-overlay.md).
- **Many-to-many membership** — an occurrence belongs to *every* place it falls within, via the `occurrence_places` bridge on `occ_id`. One-place-per-occurrence was an implementation artifact, not domain truth (see [ADR 0006](docs/adr/0006-many-to-many-place-model.md)).

## Species Traits

- **Trait assertion** — a source's statement that a trait holds for a taxon, at the rank the source made it (family down to species), or for a **group** the source defines by listing its members in our taxonomy, and for everything below it. It names its **trait source** by its key in the **publications register** (`content/publications.toml`, one entry per publication BeeAtlas cites; the atlas itself is `beeatlas`), and may carry a region, a sex or caste, the primary reference the source compiled it from, and the source's own wording. Today the atlas's own assertions live in Stelis's `taxon-traits.rktd`; ADR 0049 moves them, with the literature's, to one file per source in `content/trait-assertions/`. Stelis's taxon reasoning passes assertions down the rank tree to species. Distinct from an *identification*, which a person asserts about one record. A trait assertion that is wrong at its source is overruled by a **correction** in the atlas's file, which is different from a row in `bee_traits_corrections.csv`, the corrections for the `species_traits` mart. See [ADR 0049](docs/adr/0049-a-species-trait-is-a-set-of-sourced-assertions.md).

## Individuals (deferred)

- **Same physical bee, two `occ_id`s** — a matched Ecdysis specimen (`ecdysis:N`) and its expert iNat observation (`inat_obs:M`) are two IDs for arguably one bee. No collision, so not a bug; a known open question deferred to a future phase.

## Upstream Sources

- **Ecdysis** — the entomological collections database; the authoritative specimen catalog (arm 1).
- **iNaturalist** — observation platform; source of samples, WABA-photo specimens, and expert observations (arms 2–4). WABA collectors photograph bees here before cataloguing.
- **Bartholomew et al. 2024** — the Washington state bee checklist (arm 5). A species is **on the checklist** when the paper gives it a numbered entry (565 species, 7 of them with no county); an entry naming two possible species is not a species. A committed TSV, generated from the paper's text by `data/checklists/extract_checklist.py` ([ADR 0050](docs/adr/0050-the-washington-checklist-is-generated-from-the-papers-text.md)).
