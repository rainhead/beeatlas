"""Build wa_bee_checklist.tsv from the text of the Washington bee checklist paper.

The paper is Bartholomew, Murray, Bossert, Gardner and Looney, 2024, "An annotated
checklist of the bees of Washington state", Journal of Hymenoptera Research 97:
1007-1121 (doi:10.3897/jhr.97.129013, CC BY 4.0). Its annotated checklist numbers
every species (1 to 565) and lists the counties it has been recorded in:

    3. Andrena (Andrena) buckelli Viereck, 1924. County records: Garfield1,2,3,46,
         Kittitas1,2,11, Whitman7,11. Seasonality: May1,2,3, ...

The digits after each county are reference numbers that the text extraction left
on the line. The input of record is ``bartholomew_2024_checklist.txt`` next to
this file, the output of ``pdftotext -layout`` on the article's PDF. The text,
not the PDF, is what this script reads, because pdftotext's output changes with
the version of poppler.

Run it from the ``data`` directory:

    uv run python checklists/extract_checklist.py

It rewrites ``wa_bee_checklist.tsv`` and stops with an error, writing nothing,
when the text breaks one of the rules checked in ``check_invariants`` (for
example a county that is not one of Washington's 39, or an entry number that is
missing). ``tests/test_extract_checklist.py`` checks that the committed TSV is
what this script produces from the committed text.

What counts as a species:

- A numbered entry is a species, and "on the checklist" means having one. A
  lettered entry (303a, 125b) is a subspecies, or a second form, of the numbered
  species before it; its counties are added to that species.
- An entry that names two possible species (303a, "Agapostemon angelicus
  Cockerell, 1924/texanus Cresson, 1872", and 441a, cleomis/lippiae) is not a
  species. The authors say the records are one of the two but not which. It is
  written under the name "Agapostemon angelicus/texanus" so the paper's statement
  is kept, and the loader skips it.
- A species whose entry gives no counties gets one row with an empty county.
- A ``*`` before the name marks a species introduced to Washington. The other
  marks (a dagger, a section sign, a double dagger, an exclamation mark) are
  ignored.
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).parent
TEXT_PATH = HERE / "bartholomew_2024_checklist.txt"
TSV_PATH = HERE / "wa_bee_checklist.tsv"

# The paper's own counts: 565 numbered species, 24 lettered entries after them.
EXPECTED_NUMBERED = 565
EXPECTED_LETTERED = 24
EXPECTED_SLASH = 2
EXPECTED_INTRODUCED = 17
EXPECTED_WITHOUT_COUNTIES = 7
EXPECTED_PAIRS = 3205  # (species, county) pairs, not counting the two-species entries

COUNTIES = [
    "Adams", "Asotin", "Benton", "Chelan", "Clallam", "Clark", "Columbia",
    "Cowlitz", "Douglas", "Ferry", "Franklin", "Garfield", "Grant",
    "Grays Harbor", "Island", "Jefferson", "King", "Kitsap", "Kittitas",
    "Klickitat", "Lewis", "Lincoln", "Mason", "Okanogan", "Pacific",
    "Pend Oreille", "Pierce", "San Juan", "Skagit", "Skamania", "Snohomish",
    "Spokane", "Stevens", "Thurston", "Wahkiakum", "Walla Walla", "Whatcom",
    "Whitman", "Yakima",
]
# Longest first so that no name hides behind a shorter one that starts it.
_COUNTY_RE = re.compile("|".join(sorted(map(re.escape, COUNTIES), key=len, reverse=True)))

# The checklist runs from entry 1 to the heading that starts the list of species
# "likely to occur". The same heading is in the table of contents, so the end is
# looked for after the start.
_START_RE = re.compile(r"^1\.\s.*County records:", re.M)
_END_HEADING = "Bee species likely to occur in Washington"

# A running head: "Bees of Washington   1025" or "1008 Chanda S. Bartholomew et al. / ...".
_RUNNING_HEAD_RE = re.compile(
    r"^\s*(?:Bees of Washington\s+\d+|\d+\s+Chanda S\. Bartholomew et al\..*|\d+)\s*$"
)
# "Genus Bombus Latreille", or a run of family, subfamily and tribe names such as
# "Apidae: Anthophorinae: Anthophorini". Both start in the first column.
_HEADING_RE = re.compile(
    r"^(?:Genus [A-Z][A-Za-z-]+(?: [A-Za-z-]+)*|(?:[A-Z][a-z]+(?:idae|inae|ini)[:\s]*)+)\s*$"
)
_ENTRY_START_RE = re.compile(r"^(\d{1,3})([a-z]?)\.\s+(?=\S)")
_LABEL_RE = re.compile(r"County [Rr]ecords?:")
# The reference numbers after a county: digits, commas and (in the paper's typos) full stops.
# A space is allowed after a comma or full stop when more digits follow ("Kitsap7,23, 134").
_SUPERSCRIPT_RE = re.compile(r"\d(?:[\d,.]|(?<=[,.])\s+(?=\d))*")
# A capitalised name stuck to digits right after the county list: a county the
# list above does not know, or a misspelt one.
_UNKNOWN_COUNTY_RE = re.compile(r"[A-Z][a-z]+(?: [A-Z][a-z]+)*\d")


# What may follow a county list: the next section of the entry, a bracketed
# synonym, or the end of the entry. Anything else is a county the parser missed.
_AFTER_LIST_RE = re.compile(r"(?:Seasonality|Collections?|Floral|Conservation|Holotype|Syntypes?|Lectotype|Type|Comments|\[|\.|$)")


class ChecklistError(Exception):
    """The paper's text does not look the way this parser expects."""


@dataclass
class Entry:
    number: int
    letter: str
    species: str  # "Genus epithet", or "Genus a/b" for an entry naming two species
    introduced: bool
    counties: list[str]
    has_label: bool
    is_slash: bool = False

    @property
    def label(self) -> str:
        return f"{self.number}{self.letter}"


@dataclass
class Checklist:
    entries: list[Entry] = field(default_factory=list)
    # species -> (counties, introduced), species and their counties in paper order merged
    rows: list[tuple[str, str, bool]] = field(default_factory=list)


def checklist_body(text: str) -> list[str]:
    """The lines of the annotated checklist, without running heads or headings.

    Family, tribe and genus headings ("Apidae: Anthophorinae: Anthophorini",
    "Genus Bombus Latreille") start in the first column and are dropped. They
    must go, because an entry that ends its county list without a full stop
    would otherwise run into the heading that follows.
    """
    start = _START_RE.search(text)
    if not start:
        raise ChecklistError("cannot find entry 1 of the checklist")
    end = text.find("\n" + _END_HEADING, start.end())
    if end < 0:
        raise ChecklistError(f"cannot find the heading {_END_HEADING!r} after entry 1")
    return clean_lines(text[start.start():end].split("\n"))


def clean_lines(lines: list[str]) -> list[str]:
    """Drop blank lines, running heads, page numbers and headings.

    Only a line that looks like a heading is dropped. Any other line is content,
    even one that starts in the first column.
    """
    body: list[str] = []
    for line in lines:
        if not line.strip() or _RUNNING_HEAD_RE.match(line) or _HEADING_RE.match(line):
            continue
        body.append(line.rstrip())
    return body


def split_entries(lines: list[str], first: int = 1) -> list[tuple[int, str, str]]:
    """Group lines into (number, letter, flat text), one per numbered entry.

    A line that starts a new entry begins with its number and a full stop, and
    the number is either the next one or the same one with a letter. Any other
    line is a continuation, so a stray "20." inside a sentence cannot split one.
    """
    entries: list[tuple[int, str, list[str]]] = []
    expected = first
    for line in lines:
        m = _ENTRY_START_RE.match(line)
        if m:
            number, letter = int(m.group(1)), m.group(2)
            last = entries[-1] if entries else None
            starts_new = number == expected and not letter
            starts_letter = bool(last) and number == last[0] and bool(letter)
            if not letter and number < expected and not line[0].isspace():
                raise ChecklistError(f"entry {number} appears again after entry {expected - 1}")
            if starts_new or starts_letter:
                entries.append((number, letter, [line]))
                if starts_new:
                    expected += 1
                continue
        if not entries:
            raise ChecklistError(f"text before entry 1: {line!r}")
        entries[-1][2].append(line)
    return [(n, letter, _flatten(ls)) for n, letter, ls in entries]


def _flatten(lines: list[str]) -> str:
    """Join wrapped lines into one string, rejoining words hyphenated at a line end."""
    out = ""
    for line in lines:
        piece = line.strip()
        if out.endswith("-") and re.search(r"[A-Za-z]-$", out) and piece[:1].islower():
            out = out[:-1] + piece  # "Ad-" + "ams" -> "Adams"
        elif out:
            out += " " + piece
        else:
            out = piece
    return out


_HEADER_RE = re.compile(
    r"""^(?P<num>\d+)(?P<letter>[a-z]?)\.\s+
        (?P<marks>[*†‡§!\s]*?)
        (?P<genus>[A-Z][a-z]+)\s+
        (?:\((?P<sub>[^)]*)\)\s+)?
        (?P<epithet>[a-z][a-z-]*)
        (?P<rest>.*)$""",
    re.X,
)


def parse_entry(number: int, letter: str, flat: str) -> Entry:
    m = _HEADER_RE.match(flat)
    if not m:
        raise ChecklistError(f"entry {number}{letter}: cannot read the name in {flat[:80]!r}")
    species = f"{m['genus']} {m['epithet']}"
    introduced = "*" in m["marks"]

    label = _LABEL_RE.search(flat)
    header_tail = m["rest"] if not label else flat[m.end("epithet"):label.start()]
    # "angelicus Cockerell, 1924/texanus Cresson, 1872": two species in one entry.
    slash = re.search(r"/\s*([a-z][a-z-]*)\s+[A-Z]", header_tail)
    is_slash = slash is not None
    if is_slash:
        species = f"{species}/{slash.group(1)}"

    counties: list[str] = []
    if label:
        counties = parse_counties(f"{number}{letter}", flat[label.end():])
    return Entry(number, letter, species, introduced, counties, label is not None, is_slash)


def parse_counties(entry_label: str, segment: str) -> list[str]:
    """The counties at the start of the text after "County records:".

    Walks the text county by county. Each county name is followed by its
    reference numbers, and the names are separated by commas, spaces or, where
    the paper left one out, nothing. The list ends at the first word that is not
    a county. Parentheses around a county are skipped, because the paper puts
    a county in parentheses when a locality is on the county line.
    """
    pos = 0
    found: list[str] = []
    while True:
        skip = re.match(r"[\s,;()]*", segment[pos:])
        pos += skip.end()
        m = _COUNTY_RE.match(segment, pos)
        if not m:
            break
        pos = m.end()
        refs = _SUPERSCRIPT_RE.match(segment, pos)
        if not refs:
            # A county name with no reference numbers is a word of the next sentence.
            pos = m.start()
            break
        pos = refs.end()
        if m.group() not in found:
            found.append(m.group())
    rest = segment[pos:].lstrip(" ,;()")
    if not found:
        raise ChecklistError(f"entry {entry_label}: no county after the label in {segment[:80]!r}")
    if _UNKNOWN_COUNTY_RE.match(rest):
        raise ChecklistError(
            f"entry {entry_label}: {rest[:40]!r} follows the county list and looks like a county "
            "that is not one of Washington's 39"
        )
    if rest and not _AFTER_LIST_RE.match(rest):
        raise ChecklistError(f"entry {entry_label}: unexpected text after the county list: {rest[:40]!r}")
    return found


def build(text: str) -> Checklist:
    entries = [parse_entry(n, letter, flat) for n, letter, flat in split_entries(checklist_body(text))]
    result = Checklist(entries=entries)

    by_number: dict[int, Entry] = {}
    merged: dict[str, tuple[list[str], bool]] = {}
    for e in entries:
        if e.letter == "":
            if e.number in by_number:
                raise ChecklistError(f"entry {e.number} appears twice")
            by_number[e.number] = e
        elif not e.is_slash:
            base = by_number.get(e.number)
            if base is None or base.species != e.species:
                raise ChecklistError(
                    f"entry {e.label} is {e.species!r} but entry {e.number} is "
                    f"{base.species if base else None!r}"
                )
        counties, introduced = merged.setdefault(e.species, ([], False))
        for c in e.counties:
            if c not in counties:
                counties.append(c)
        merged[e.species] = (counties, introduced or e.introduced)

    for species in sorted(merged):
        counties, introduced = merged[species]
        if not counties:
            result.rows.append((species, "", introduced))
        for county in sorted(counties):
            result.rows.append((species, county, introduced))
    check_invariants(result)
    return result


def check_invariants(result: Checklist) -> None:
    """Stop if the parse differs from what the paper says it contains."""
    entries = result.entries
    numbered = [e for e in entries if e.letter == ""]
    lettered = [e for e in entries if e.letter]
    slash = [e for e in entries if e.is_slash]
    problems: list[str] = []

    numbers = [e.number for e in numbered]
    if numbers != list(range(1, EXPECTED_NUMBERED + 1)):
        problems.append(f"entry numbers are not 1..{EXPECTED_NUMBERED} once each ({len(numbers)} found)")
    if len(lettered) != EXPECTED_LETTERED:
        problems.append(f"{len(lettered)} lettered entries, expected {EXPECTED_LETTERED}")
    if len(slash) != EXPECTED_SLASH:
        problems.append(f"{len(slash)} entries naming two species, expected {EXPECTED_SLASH}")
    for e in numbered:
        if e.is_slash:
            problems.append(f"entry {e.label} names two species but is not lettered")
    species = {r[0] for r in result.rows}
    real = {s for s in species if "/" not in s}
    if len(real) != EXPECTED_NUMBERED:
        problems.append(f"{len(real)} species, expected {EXPECTED_NUMBERED}")
    without = {s for s, c, _ in result.rows if "/" not in s and c == ""}
    if len(without) != EXPECTED_WITHOUT_COUNTIES:
        problems.append(f"{len(without)} species without counties, expected {EXPECTED_WITHOUT_COUNTIES}")
    introduced = {s for s, _, i in result.rows if i}
    if len(introduced) != EXPECTED_INTRODUCED:
        problems.append(f"{len(introduced)} introduced species, expected {EXPECTED_INTRODUCED}")
    pairs = {(s, c) for s, c, _ in result.rows if c and "/" not in s}
    if len(pairs) != EXPECTED_PAIRS:
        problems.append(f"{len(pairs)} (species, county) pairs, expected {EXPECTED_PAIRS}")
    bad = {c for _, c, _ in result.rows if c and c not in COUNTIES}
    if bad:
        problems.append(f"counties that are not Washington's: {sorted(bad)}")
    flags: dict[str, set[bool]] = {}
    for s, _, i in result.rows:
        flags.setdefault(s, set()).add(i)
    if any(len(v) > 1 for v in flags.values()):
        problems.append("a species has rows both introduced and not")
    if problems:
        raise ChecklistError("; ".join(problems))


def write_tsv(result: Checklist, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["species", "county", "introduced"])
        for species, county, introduced in result.rows:
            w.writerow([species, county, "true" if introduced else "false"])


def main() -> int:
    try:
        result = build(TEXT_PATH.read_text(encoding="utf-8"))
    except ChecklistError as e:
        print(f"extract_checklist: {e}", file=sys.stderr)  # noqa: T201
        return 1
    write_tsv(result, TSV_PATH)
    # Rows of an entry naming two species are kept in the file but are not
    # pairs of a checklist species, so they are counted apart.
    pairs = sum(1 for s, c, _ in result.rows if c and "/" not in s)
    two_species = sum(1 for s, c, _ in result.rows if c and "/" in s)
    species = {s for s, _, _ in result.rows if "/" not in s}
    print(  # noqa: T201
        f"wrote {TSV_PATH.name}: {len(species)} species, {pairs} (species, county) pairs, "
        f"and {two_species} county rows of entries naming two species"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
