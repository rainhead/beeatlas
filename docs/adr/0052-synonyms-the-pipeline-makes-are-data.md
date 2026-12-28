# 0052 — Synonyms the pipeline makes are data in the export, not a dbt seed

Date: 2026-12-28
Status: Accepted
Amends [0048](0048-inaturalist-settles-spelling-disagreements.md) on where the pipeline writes an iNaturalist rename. Work: `beeatlas-q498`.

## Context

When iNaturalist retires a taxon in favour of exactly one other, `resolve_taxon_ids.generate_inactive_remaps()` records the old name as a synonym of the new one. It wrote that row to `data/dbt/seeds/auto_synonyms.csv`, a committed file, during the nightly itself.

The nightly builds on Hostess and the Machine publishes the build only if the build receipt matches its own checkout ([0046](0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md)). The receipt hashes `data/dbt/seeds` as code, because the species redirects are rendered from it. So every new rename made the build differ from the checkout, and the Machine refused it every night until someone committed the row the nightly had written. That happened for *Lasioglossum inconditum* (2026-10-10), *Melissodes metenuus* (2026-11-30) and the wasp tribe Pemphredonini (2026-12-28).

## Decision

**`auto_synonyms.csv` is written to the export (`EXPORT_DIR`) and is not in git.** dbt reads it there through `stg_inat__auto_synonyms`, and `_data/synonyms.js` reads the same file for the redirects. The nightly already sends the export with its build, and the receipt already covers it as data.

No task in the Stelis graph may write under `data/dbt/seeds`. `stelis/beeatlas-contract-test.rkt` checks this.

## Consequences

- A rename iNaturalist makes reaches the site the same night, with nobody committing anything. Its row is no longer reviewed in a diff, but it never was before it took effect: the commit only repeated what the nightly had already done. A rename that contradicts a curated synonym still fails the build, as 0048 describes.
- `run.sh build` needs `auto_synonyms.csv` in the export, so a checkout that has never run the pipeline has to run `inactive-remap` first, which the Stelis graph does.
- The site render works without the file, with a warning, so that the first deploy after this change could render from an export that did not have it yet.

## Rejected alternatives

- **Leave the file out of the receipt's hash.** The nightly would publish, but the next deploy would render from the Machine's committed copy, and the new redirect would disappear without an error.
- **Have the Machine check the build against the seed the build sent.** The receipt would then compare the build with itself for that file, and a deploy would still render from the older copy.
- **Have the nightly commit the row.** It would need write access to the repository, and every commit to `main` deploys.
