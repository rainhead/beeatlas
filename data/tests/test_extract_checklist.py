"""Tests for checklists/extract_checklist.py, which builds wa_bee_checklist.tsv from
the text of Bartholomew et al. 2024 (CC BY 4.0).

The excerpts below are copied from that text, so each test names the entry it
comes from. The last tests run the parser over the whole committed text.
"""

import csv
import sys
from pathlib import Path

import pytest

CHECKLISTS_DIR = Path(__file__).parent.parent / "checklists"
sys.path.insert(0, str(CHECKLISTS_DIR))

import extract_checklist as ex  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def entries(excerpt: str, first: int = 1) -> list[ex.Entry]:
    """Parse an excerpt of the checklist whose first entry has number ``first``."""
    lines = ex.clean_lines(excerpt.strip("\n").split("\n"))
    return [ex.parse_entry(n, letter, flat) for n, letter, flat in ex.split_entries(lines, first)]


def one(excerpt: str, first: int = 1) -> ex.Entry:
    [entry] = entries(excerpt, first)
    return entry


# --- the county label ---------------------------------------------------------


def test_label_hyphenated_across_lines_re_cords():
    # Entry 20: "County re-" / "cords:". Also a subgenus of several words.
    e = one(
        """
20. ‡ Andrena (Callandrena sensu lato) helianthi Robertson, 1891. County re-
     cords: Whitman8. Seasonality: (1962–19638). Collections: WSUC. Floral re-
     cords: ASTERACEAE: Helianthus annuus8, Solidago canadensis8.
""",
        first=20,
    )
    assert (e.species, e.counties) == ("Andrena helianthi", ["Whitman"])


def test_label_hyphenated_across_lines_coun_ty():
    # Entry 125b: "Coun-" / "ty records:". A lettered entry is a subspecies.
    e = entries(
        """
125. Perdita (Pygoperdita) wyomingensis Timberlake, 1956. County records: Adams1.
125b. † Perdita (Pygoperdita) wyomingensis segona Timberlake, 1956. Coun-
     ty records: Benton1,2, Spokane1,2. Seasonality: May1,2, Jun1,2, Jul1,2 (20151,2).
     Collections: BBSL
""",
        first=125,
    )[1]
    assert (e.label, e.species, e.counties) == ("125b", "Perdita wyomingensis", ["Benton", "Spokane"])


def test_label_with_capital_r():
    # Entry 447.
    e = one(
        """
447. ‡ Megachile (Megachile) lapponica Thomson, 1872. County Records: Pend
     Oreille94. Seasonality: Jul94 (193194). [= Megachile nivalis Friese, 1903]. Conserva-
     tion status: G5 – Secure globally (NatureServe 2024)
""",
        first=447,
    )
    assert e.counties == ["Pend Oreille"]


def test_label_singular_record():
    # Entry 300.
    e = one(
        """
300. Hylaeus (Prosopis) modestus citrinifrons Say, 1837. County record: Chelan1,2,3,
     Clallam3, Cowlitz1,2,3. Seasonality: Jun1,2,3 (2017136).
""",
        first=300,
    )
    assert e.counties == ["Chelan", "Clallam", "Cowlitz"]


def test_entry_without_counties():
    e = one("1. Andrena (Andrena) chalybioides Viereck, 1904. Seasonality: May1.\n")
    assert (e.species, e.counties, e.has_label) == ("Andrena chalybioides", [], False)


# --- the name -----------------------------------------------------------------


def test_species_complex_after_the_authority():
    # Entry 170.
    e = one(
        """
170. § Bombus (Thoracobombus) fervidus (Fabricius, 1798) species complex.
     County records: Adams1,2,3, Asotin1,2,3, Benton1,2,3,71. Seasonality: Apr1.
""",
        first=170,
    )
    assert (e.species, e.counties) == ("Bombus fervidus", ["Adams", "Asotin", "Benton"])


def test_subspecies_entry_takes_the_binomial():
    e = one(
        """
4. Andrena (Andrena) ceanothifloris cretata LaBerge, 1980. County records:
      Okanogan1,2,3,59. Seasonality: Jul1,2,3,59 (20041,2,3,59). Collections: BBSL.
""",
        first=4,
    )
    assert e.species == "Andrena ceanothifloris"


def test_subspecies_entry_adds_its_counties_to_the_species():
    # Entries 284 and 284a, from the paper.
    parsed = entries(
        """
284. Colletes simulans Cresson, 1868. County records: Yakima1,2.
284a. Colletes simulans nevadensis Swenk, 1908. County records: Benton1,2,3,
      Thurston133. Seasonality: Jul133, Sep1,2,3 (2017133). Collections: BBSL.
""",
        first=284,
    )
    assert [e.label for e in parsed] == ["284", "284a"]
    assert {e.species for e in parsed} == {"Colletes simulans"}
    assert parsed[1].counties == ["Benton", "Thurston"]


def test_markers_before_the_name():
    marks = {
        "*": True,
        "†": False,
        "§‡": False,
        "!": False,
        "†§": False,
    }
    for mark, introduced in marks.items():
        e = one(f"1. {mark} Apis (Apis) mellifera Linnaeus, 1758. County records: King1.\n")
        assert (e.species, e.introduced) == ("Apis mellifera", introduced), mark


def test_introduced_entry():
    # Entry 364.
    e = one(
        """
364. * Lasioglossum (Leuchalictus) leucozonium (Schrank, 1781). County records:
     Thurston119. [= Halictus similis Smith, 1853].
""",
        first=364,
    )
    assert (e.species, e.introduced, e.counties) == ("Lasioglossum leucozonium", True, ["Thurston"])


@pytest.mark.parametrize(
    "excerpt, first, species",
    [
        (
            """
303a. Agapostemon (Agapostemon) angelicus Cockerell, 1924/texanus Cresson,
     1872. County records: Asotin1,2, Benton1,2,3, Chelan1,2,3. Seasonality: Apr1.
""",
            303,
            "Agapostemon angelicus/texanus",
        ),
        (
            """
441a. Megachile (Litomegachile) cleomis Cockerell, 1900/lippiae Cockerell, 1900.
     County records: Chelan1,2, Garfield46, Walla Walla1,2,3. Seasonality: May1,2.
""",
            441,
            "Megachile cleomis/lippiae",
        ),
    ],
)
def test_entry_naming_two_species(excerpt, first, species):
    # Entries 303a and 441a.
    base = f"{first}. Genus species Author, 1900. County records: King1.\n"
    e = entries(base + excerpt, first=first)[-1]
    assert e.species == species
    assert e.is_slash
    assert e.counties


# --- the synonym in brackets --------------------------------------------------


def test_bracketed_synonym_before_the_county_list():
    # Entry 307, whose synonym wraps onto the line before "County records:".
    e = one(
        """
307. Halictus (Protohalictus) rubicundus (Christ, 1791). [= Halictus lerouxii var.
     ruborum Cockerell, 1898]. County records: Benton1,2, Chelan1,2,3, Clallam1,2,3,
     Clark1,2,3. Seasonality: Feb1,2.
""",
        first=307,
    )
    assert e.species == "Halictus rubicundus"
    assert e.counties == ["Benton", "Chelan", "Clallam", "Clark"]


def test_bracketed_synonym_after_the_county_list():
    # Entry 364 (a real one) has its synonym right after the list, with no section between.
    e = one(
        """
364. * Lasioglossum (Leuchalictus) leucozonium (Schrank, 1781). County records:
     Thurston119. [= Halictus similis Smith, 1853].
""",
        first=364,
    )
    assert e.counties == ["Thurston"]


# --- the county list ----------------------------------------------------------


def test_county_list_with_no_full_stop_ends_at_the_next_heading():
    # Entry 285 ends with "Yakima37,84" and a family heading and a genus heading follow.
    text = """
284a. Colletes simulans nevadensis Swenk, 1908. County records: Benton1,2,3,
      Thurston133. Seasonality: Jul133.
285. Colletes slevini Cockerell, 1925. County records: Yakima37,84

Hylaeinae: Hylaeini
Genus Hylaeus Fabricius

286. Hylaeus (Cephalylaeus) basalis (Smith, 1853). County records: King1,2, Kit-
     sap1,2. Seasonality: May1,2.
"""
    parsed = entries(text.replace("284a.", "284.", 1), first=284)
    assert [(e.label, e.species, e.counties) for e in parsed] == [
        ("284", "Colletes simulans", ["Benton", "Thurston"]),
        ("285", "Colletes slevini", ["Yakima"]),
        ("286", "Hylaeus basalis", ["King", "Kitsap"]),
    ]


def test_missing_comma_between_counties():
    # Entry 300: "San Juan136 Skagit3".
    e = one(
        """
300. Hylaeus (Prosopis) modestus citrinifrons Say, 1837. County record: Chelan1,2,3,
     Pierce1,2,3, San Juan136 Skagit3, Whatcom1,2,3, Yakima1,2,3. Seasonality: Jun1,2,3,
""",
        first=300,
    )
    assert e.counties == ["Chelan", "Pierce", "San Juan", "Skagit", "Whatcom", "Yakima"]


def test_bracketed_county_counts():
    # Entry 113: the paper puts Yakima in parentheses because the locality is on the
    # county line, and presents both counties.
    e = one(
        """
113. ‡ Calliopsis (Nomadopsis) xenus (Rozen, 1958). County records: Pierce123
     (Yakima1,2,3). Seasonality: Jul1,2,3,123 (19491,2,3,123). Collections: SEMC.
""",
        first=113,
    )
    assert e.counties == ["Pierce", "Yakima"]


def test_page_break_inside_the_county_list():
    # Entry 148, Bombus occidentalis: a running head and blank lines in the middle.
    text = """
148. § Bombus (Bombus) occidentalis Greene, 1858. County records: Asotin1,2,3,
     Benton1,2,3, Chelan1,2,3, Clallam1,2,3,124, Columbia1,2,3, Cowlitz1,3, Douglas1,2,
     Jefferson1,2,3,124, King1,2,3, Kitsap1,2,3, Kittitas1,2,3, Klickitat1,3, Lewis1,2,3,
1042 Chanda S. Bartholomew et al. / Journal of Hymenoptera Research 97: 1007–1121 (2024)


     Lincoln1,2,3, Mason1,2,3, Okanogan1,2,3,59, Pacific1,2,3, Pend Oreille1,2,3, Pierce1,2,3,
     San Juan1,2,3, Skagit1,2,3, Skamania1,2,3, Snohomish1,2,3,6, Spokane1,2,3, Ste-
     vens1,2,3, Thurston1,2,3,130, Wahkiakum1,2,3, Walla Walla1,2,3, Whatcom1,2,3,6,
                                       Bees of Washington                                   1043

     Whitman1,2,3,8, Yakima1,2,3. Seasonality: Jan2, Feb1,2, Mar1,2.
"""
    e = one(text, first=148)
    assert "Lincoln" in e.counties and "Yakima" in e.counties and "Stevens" in e.counties
    assert len(e.counties) == 31


def test_typo_in_the_references():
    # Entry 162: "Clallam1,2.3,47,124" has a full stop inside the reference numbers.
    e = one(
        """
162. Bombus (Pyrobombus) melanopygus Nylander, 1848. County records:
     Chelan1,2,3,124, Clallam1,2.3,47,124, Clark1,2,3, Cowlitz1,2, Douglas1,2, Ferry1,2,
     Franklin1,2. Seasonality: Apr1.
""",
        first=162,
    )
    assert e.counties == ["Chelan", "Clallam", "Clark", "Cowlitz", "Douglas", "Ferry", "Franklin"]


def test_space_inside_the_references():
    # Entry 199: "Kitsap7,23, 134," has a space after a comma in the references.
    e = one(
        """
199. Melissodes (Eumelissodes) microstictus Cockerell, 1905. County records:
     Benton7, Chelan7, Island2,7,49, King1,2,49, Kitsap7,23, 134, Kittitas1,2, Klickitat1,2,
     Okanogan1,2,59. Seasonality: Apr1,2.
""",
        first=199,
    )
    assert e.counties == ["Benton", "Chelan", "Island", "King", "Kitsap", "Kittitas", "Klickitat", "Okanogan"]


def test_county_names_hyphenated_across_lines():
    e = one(
        """
1. Andrena (Andrena) buckelli Viereck, 1924. County records: Ad-
     ams1, Kitti-
     tas1,2, Ste-
     vens3, Oka-
     nogan1. Seasonality: May1.
"""
    )
    assert e.counties == ["Adams", "Kittitas", "Stevens", "Okanogan"]


def test_unknown_county_stops_the_parse():
    with pytest.raises(ex.ChecklistError, match="not one of Washington's 39"):
        one("1. Andrena (Andrena) buckelli Viereck, 1924. County records: King1, Okanagan1,2. Seasonality: May1.\n")


def test_unexpected_text_after_the_list_stops_the_parse():
    with pytest.raises(ex.ChecklistError, match="unexpected text"):
        one("1. Andrena (Andrena) buckelli Viereck, 1924. County records: King1, Frobnitz. Seasonality: May1.\n")


# --- the shape of the whole checklist -----------------------------------------


def test_checklist_body_stops_at_the_list_of_likely_species():
    # "Bee species likely to occur in Washington" is also a line of the table of
    # contents, which comes first, and the lists after it restart at 1.
    text = """
Contents
Bee species likely to occur in Washington. ........ 1096

1. Andrena (Andrena) aculeata LaBerge, 1980. County records: Whitman11.
      Seasonality: May11 (191311).

Bee species likely to occur in Washington
Andrenidae

1. ! Andrena (Andrena) mandibularis Robertson, 1892 – Yakima2,3; Apr2,3 (19872,3);
"""
    lines = ex.checklist_body(text)
    assert len(lines) == 2
    assert [e.species for e in entries("\n".join(lines))] == ["Andrena aculeata"]


def test_checklist_body_needs_entry_1_and_the_end_heading():
    with pytest.raises(ex.ChecklistError):
        ex.checklist_body("no entries here")
    with pytest.raises(ex.ChecklistError):
        ex.checklist_body("1. Andrena (Andrena) aculeata LaBerge, 1980. County records: Whitman11.\n")


def committed_text() -> str:
    return ex.TEXT_PATH.read_text(encoding="utf-8")


def test_a_gap_in_the_numbers_stops_the_parse():
    # Entry 101 is renumbered 102, so 101 is missing.
    text = committed_text()
    assert "\n101. " in text
    with pytest.raises(ex.ChecklistError):
        ex.build(text.replace("\n101. ", "\n102. ", 1))


def test_a_repeated_entry_number_stops_the_parse():
    # Entry 101 is numbered 100 again; it must not be absorbed into entry 100.
    text = committed_text()
    with pytest.raises(ex.ChecklistError, match="appears again"):
        ex.build(text.replace("\n101. ", "\n100. ", 1))


def test_a_changed_pair_count_stops_the_parse():
    # One county added to entry 1 makes 3,206 pairs where the paper's make 3,205.
    text = committed_text()
    assert "County records: Whitman11." in text
    with pytest.raises(ex.ChecklistError, match="pairs, expected 3205"):
        ex.build(text.replace("County records: Whitman11.", "County records: Whitman11, King11.", 1))


def test_a_county_line_in_the_first_column_is_still_read():
    # A line of Bombus occidentalis (entry 148) loses its indent. It is content,
    # not a heading, so the output must not change.
    text = committed_text()
    line = "     Lincoln1,2,3, Mason1,2,3, Okanogan1,2,3,59, Pacific1,2,3, Pend Oreille1,2,3, Pierce1,2,3,"
    assert line in text
    mutated = ex.build(text.replace(line, line.lstrip(), 1))
    assert mutated.rows == ex.build(text).rows


def test_headings_are_dropped_but_other_first_column_lines_are_not():
    lines = ex.clean_lines([
        "Apidae: Anthophorinae: Anthophorini",
        "Xylocopinae  Ceratinini",
        "Genus Lasioglossum Curtis",
        "Genus Dioxys Lepeletier and Serville",
        "Lincoln1,2,3, Mason1,2,3,",
    ])
    assert lines == ["Lincoln1,2,3, Mason1,2,3,"]


# --- the whole committed text -------------------------------------------------


@pytest.fixture(scope="module")
def checklist():
    return ex.build(ex.TEXT_PATH.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def test_invariants_as_produced(checklist):
    numbered = [e for e in checklist.entries if not e.letter]
    assert [e.number for e in numbered] == list(range(1, 566))
    assert len([e for e in checklist.entries if e.letter]) == 24
    assert sorted(e.label for e in checklist.entries if e.is_slash) == ["303a", "441a"]

    rows = checklist.rows
    species = {s for s, _, _ in rows if "/" not in s}
    assert len(species) == 565
    assert len({s for s, c, _ in rows if "/" not in s and c == ""}) == 7
    assert len({s for s, c, _ in rows if "/" not in s and c}) == 558
    assert len({s for s, _, i in rows if i}) == 17
    assert len({(s, c) for s, c, _ in rows if c and "/" not in s}) == 3205
    assert {c for _, c, _ in rows if c} <= set(ex.COUNTIES)


def test_the_two_entries_naming_two_species_are_kept_apart(checklist):
    slash = {s for s, _, _ in checklist.rows if "/" in s}
    assert slash == {"Agapostemon angelicus/texanus", "Megachile cleomis/lippiae"}
    species = {s for s, _, _ in checklist.rows}
    # Neither species is on the checklist because of the slash entry ...
    assert "Agapostemon angelicus" not in species
    assert "Megachile lippiae" not in species
    # ... and the ones with their own numbered entries are.
    assert "Agapostemon texanus" in species
    assert "Megachile cleomis" in species


def test_introduced_species_are_the_seventeen_the_paper_marks(checklist):
    introduced = {s for s, _, i in checklist.rows if i}
    assert introduced == {
        "Andrena wilkella", "Anthidium manicatum", "Anthidium oblongatum", "Apis mellifera",
        "Bombus impatiens", "Hylaeus leptocephalus", "Hylaeus punctatus", "Lasioglossum buccale",
        "Lasioglossum leucozonium", "Lasioglossum villosulum", "Lasioglossum zonulus",
        "Megachile apicalis", "Megachile concinna", "Megachile rotundata", "Osmia caerulescens",
        "Osmia cornifrons", "Xylocopa virginica",
    }


def test_every_pair_of_the_hand_extracted_list_survives(checklist):
    old = read_tsv(FIXTURES_DIR / "wa_bee_checklist_hand_extracted.tsv")
    old_pairs = {(r["species"], r["county"]) for r in old}
    assert len(old_pairs) == 2861
    new_pairs = {(s, c) for s, c, _ in checklist.rows if c}
    assert old_pairs <= new_pairs
    assert len(new_pairs - old_pairs - {p for p in new_pairs if "/" in p[0]}) == 344
    new_species = {s for s, _, _ in checklist.rows if "/" not in s}
    assert len(new_species - {s for s, _ in old_pairs}) == 38


def test_the_committed_tsv_is_what_the_parser_writes(checklist, tmp_path):
    out = tmp_path / "out.tsv"
    ex.write_tsv(checklist, out)
    assert out.read_text(encoding="utf-8") == ex.TSV_PATH.read_text(encoding="utf-8")


def test_the_committed_tsv_has_the_columns_the_loader_reads():
    rows = read_tsv(ex.TSV_PATH)
    assert list(rows[0]) == ["species", "county", "introduced"]
