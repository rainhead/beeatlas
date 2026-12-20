# 0050 — The Washington checklist is generated from the paper's text

Date: 2026-12-20
Status: Accepted
Work: `beeatlas-tws9`.

## Context

`data/checklists/wa_bee_checklist.tsv` decides which species are "on the Washington checklist": the `on_checklist` flag in the species mart, and which checklist records reach `checklist.parquet`. It was copied by hand from the checklist of Bartholomew et al. 2024 (*Journal of Hymenoptera Research* 97: 1007–1121), and nobody could say what had been left out.

An audit against the paper's text found the file incomplete, though nothing in it was wrong. It lacked 344 of the paper's (species, county) pairs and 38 species:

- The 17 introduced species, which the paper marks with an asterisk.
- Species whose county list runs across a page break (*Bombus occidentalis* had 18 of its 37 counties) or ends at a typo in the paper ("Clallam1,2.3").
- Counties of a subspecies, when the paper gives a species and its subspecies separate entries.
- Seven numbered species for which the paper lists no county.

The paper's species are numbered 1 to 565, and some numbers have lettered entries after them (125 and 125b). Two lettered entries name two species at once: 303a, "*Agapostemon angelicus* Cockerell, 1924/*texanus* Cresson, 1872", and 441a, "*Megachile cleomis* Cockerell, 1900/*lippiae* Cockerell, 1900". The authors say the records belong to one of the two but not which.

## Decision

**The checklist is generated from the paper's text by a tested parser, and the text is the input of record.** `data/checklists/extract_checklist.py` reads `data/checklists/bartholomew_2024_checklist.txt`, the output of `pdftotext -layout` on the article's PDF, and writes `wa_bee_checklist.tsv` with the columns `species`, `county` and `introduced`. The text is committed (the article is CC BY 4.0) and the PDF is not, because pdftotext's output changes with the version of poppler. The generated TSV is committed too, so the nightly needs neither the paper nor pdftotext. A test checks that the committed TSV is what the parser writes from the committed text. The parser stops when a county is not one of Washington's 39, when the entry numbers are not 1 to 565 once each, or when the counts below do not hold, so a silent truncation like the old file's cannot recur.

**"On the checklist" means having a numbered entry in the paper.** That is 565 species, 558 with county records and 7 without. The seven are on the checklist with no county. The loader already adds a species whose county is empty to `checklist_data.species` and leaves it out of `species_counties`.

**An entry that names two species is not a species.** 303a and 441a are written to the TSV under the names `Agapostemon angelicus/texanus` and `Megachile cleomis/lippiae`, so the paper's statement is kept. The loader skips any name containing a slash, in both checklist tables, and logs it. Neither species is on the checklist because of it. *A. texanus* (entry 303, which the synonym seed maps to *A. subtilior*) and *M. cleomis* (entry 441) stay on the checklist through their own entries. *A. angelicus* is a valid species that has not been confirmed from Washington (Portman et al. 2024), so it goes on the checklist only if a Washington specimen is keyed out as one.

**A subspecies rolls up to its species.** A lettered entry, or a trinomial, adds its counties to the binomial. *Bombus lapponicus sylvicola* is read as *B. lapponicus*, which the synonym seeds already map.

**Introduced status is a sourced trait assertion, not a column.** The paper's asterisk, defined in its Methods as a species whose "likely native range … does not include Washington state", is written to the TSV's `introduced` column so the mark stays with the list. The loader ignores it. The marked species are asserted in `content/trait-assertions/bartholomew-2024.rktd` (ADR 0049) as `native-status introduced` for the region Washington, with the entry number as the locator. The file is a `draft` until a curator has checked it against the paper. It holds 16 of the 17 for now: the nightly's gate reads the previous build's species mart and fails on a draft that names a species the mart lacks, and *Megachile concinna* joins the mart only with this change. A comment in the file holds its assertion, to be added after the first nightly that lists it. Bee-Gap's `native_status` answers a different question (native to North America) and disagrees for some of the 17: it calls *Bombus impatiens* and *Xylocopa virginica* native.

## Consequences

- The TSV gains 38 species and 344 pairs, and loses none of the 2,861 it had (a test keeps them as a fixture). Its 3,205 pairs for 565 species are those of the paper's numbered species. The two slash entries add 24 more rows under their own names.
- The species mart has 565 species on the checklist. Records in `wa_bee_checklist_records.tsv` of the newly listed species, for example *Halictus rubicundus*, now reach `checklist.parquet`.
- `marts/checklist.sql` had a join that left out species listed under a synonym. `stg_checklist__species` rewrites a synonym to its accepted name, while the county rows kept the name as the paper wrote it, so *Agapostemon subtilior* (listed as *texanus*) and two *Lasioglossum* had no checklist rows and their maps showed no checklist counties. The staging model now carries the paper's name as `checklist_name` and the county join uses it. The records join resolves each record's name through `int_synonyms` before matching, so records filed as *Bombus californicus* reach *B. fervidus* and those filed as *A. texanus* reach *subtilior*. A dbt test, `assert_checklist_has_rows_for_every_listed_species`, fails when a listed species has no row.
- How a species page or the map shows "the checklist has records of *A. angelicus* or *A. subtilior* in these counties" is not decided. The counties stay in the TSV for that.
- The checklist records file already names 1,385 records *Agapostemon angelicus*, all in 303a's counties. They do not reach `checklist.parquet`, but the 226 of them with coordinates appear in `occurrences.parquet` as checklist points named *agapostemon angelicus*, with no species row. This predates the change and is tracked separately.
- The checklist records file (`wa_bee_checklist_records.tsv`) is not generated from the paper and is unchanged.
- A new edition of the checklist is a new text file, a run of the parser, and a review of the TSV's diff. The expected counts in the parser change with it.

## Rejected alternatives

- **Keep extracting by hand, and fix the missing rows.** Nothing would say whether the next fix was complete.
- **Run the parser in the nightly.** The nightly would then depend on the paper's text and on the parser, and a change in either would arrive unreviewed. A committed TSV with a test that it matches the parser gives the same assurance, and the diff is read by a person.
- **Commit the PDF and run pdftotext in a test.** The text pdftotext writes differs between poppler versions, so the test would fail for reasons that are not the parser's.
- **Map 303a to *A. subtilior*, since the synonym seed maps *texanus* to it.** Portman et al. 2024 keep *A. angelicus* a valid species, and the paper's entry says "or". Putting the records under *subtilior* would assert what the authors did not.
- **Add an `introduced` column to the species mart.** ADR 0049 records traits as sourced assertions, so that a source that disagrees, a region, and a citation have somewhere to go. A column would hold one unsourced value.
