# WA Bee Checklist

Provenance and format of `wa_bee_checklist.tsv`, the list of species on the Washington checklist and the counties the paper records them in. [ADR 0050](../../docs/adr/0050-the-washington-checklist-is-generated-from-the-papers-text.md) records the decisions.

## Source

Bartholomew, C. S., E. A. Murray, S. Bossert, J. Gardner and C. Looney. 2024. "An annotated checklist of the bees of Washington state." *Journal of Hymenoptera Research* 97: 1007–1121. [https://doi.org/10.3897/jhr.97.129013](https://doi.org/10.3897/jhr.97.129013). Open access under CC BY 4.0.

## How the file is made

The TSV is generated, not edited by hand:

```bash
cd data && uv run python checklists/extract_checklist.py
```

[`extract_checklist.py`](extract_checklist.py) reads [`bartholomew_2024_checklist.txt`](bartholomew_2024_checklist.txt) and writes `wa_bee_checklist.tsv`. That text is the article's PDF run through `pdftotext -layout` (poppler 26.01.0), and it is the input of record: the PDF is not committed, because the text pdftotext writes changes with the poppler version. The article is CC BY 4.0, so the text is committed with this note as its attribution. The PDF the text came from has the SHA-256 `aad9f290da55452049fe019d182c4c81565c6cba75cb3e48920aabcd54181f93` and is the article at the DOI above.

The parser stops without writing when a county is not one of Washington's 39, when entry numbers are missing, or when its counts differ from those below. [`tests/test_extract_checklist.py`](../tests/test_extract_checklist.py) covers each way the paper's text is irregular (words hyphenated across lines, page breaks inside a county list, typos in the reference numbers) and checks that the committed TSV is what the parser writes from the committed text. To adopt a new edition of the paper, replace the text, run the parser, change the counts it expects, and review the diff.

## What is on the checklist

A species is on the checklist when the paper gives it a numbered entry:

| Count | Value |
|-------|-------|
| Numbered species | 565 (entries 1 to 565) |
| With county records | 558 |
| With no county records | 7 (*Andrena chalybioides*, *Ashmeadiella timberlakei*, four *Nomada*, *Perdita albipennis*) |
| Lettered entries (125b, 303a …) | 24 |
| Introduced species (marked `*`) | 17 |
| (species, county) pairs | 3,205, for the 565 species |

- A lettered entry, and a trinomial, is a subspecies. Its counties are added to its species.
- An entry that names two possible species is not a species. There are two, 303a (*Agapostemon angelicus/texanus*) and 441a (*Megachile cleomis/lippiae*). The TSV keeps them under the name with the slash, so the paper's statement is not lost, and the loader skips them. Neither species is on the checklist because of them.
- A species with no counties has one row with an empty `county`.

## File format

| Property | Value |
|----------|-------|
| Filename | `wa_bee_checklist.tsv` |
| Encoding | UTF-8 |
| Delimiter | tab |
| Header row | `species`, `county`, `introduced` |
| Rows | one per (species, county) pair, sorted by species then county |

- **`species`** — bare binomial, such as `Andrena cressonii`, or two names joined by a slash for an entry naming two species.
- **`county`** — Washington county name without the `County` suffix, or empty for a species the paper gives no county.
- **`introduced`** — `true` for a species the paper marks `*` (a likely native range that does not include Washington), else `false`. The loader does not read it. 16 of the 17 are asserted as introduced (see ADR 0050) in [`content/trait-assertions/bartholomew-2024.rktd`](../../content/trait-assertions/bartholomew-2024.rktd).

## Loaded by

[`checklist_pipeline.load_checklist()`](../checklist_pipeline.py) reads the file and writes `checklist_data.species` (one row for each distinct species) and `checklist_data.species_counties` (the `(scientificName, county)` rows). It skips the slash names and logs them.

## Status convention

Every species the loader writes has `status='verified'`. For the 558 species with counties that means the paper records them in Washington. For the 7 with none it means only that the paper numbers them. The `'likely-to-occur'` value is reserved for a curated "expected but not yet found" set. The paper's own list of such species ("Bee species likely to occur in Washington") is not read.
