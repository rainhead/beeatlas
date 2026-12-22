"""keep-published.sh keeps the published export and the last few sites (ADR 0051, Stage 2).

After a publish to R2, the export the site was built from is what a code publish renders
against, and the rendered site is what a rollback uploads again. These run the real
script against scratch folders.
"""

import os
import subprocess
from pathlib import Path

KEEP = Path(__file__).resolve().parents[1] / "keep-published.sh"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def site(root: Path, build: str, page: str = "<html>") -> Path:
    write(root / "index.html", page)
    write(root / "data/manifest.json", f'{{\n  "build_id": "{build}",\n  "files": {{}}\n}}\n')
    write(root / "data/occurrences-0123456789ab.db", "rows")
    return root


def keep(export: Path, site_dir: Path, var: Path, sites: Path, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(KEEP), str(export), str(site_dir), str(var), str(sites)],
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=True,
    )


def kept(sites: Path) -> list[Path]:
    return sorted(sites.iterdir())


def test_keeps_the_export_and_the_site(tmp_path):
    export = write(tmp_path / "export/occurrences.db", "rows").parent
    s = site(tmp_path / "site", "abc1234")
    keep(export, s, tmp_path / "var", tmp_path / "sites")

    assert (tmp_path / "var/published-export/occurrences.db").read_text() == "rows"
    [tree] = kept(tmp_path / "sites")
    assert tree.name.endswith("-abc1234")
    assert (tree / "index.html").read_text() == "<html>"


def test_a_new_export_replaces_the_kept_one_whole(tmp_path):
    var = tmp_path / "var"
    write(var / "published-export/gone.json", "old")
    export = write(tmp_path / "export/new.json", "new").parent
    keep(export, site(tmp_path / "site", "b"), var, tmp_path / "sites")

    assert sorted(p.name for p in (var / "published-export").iterdir()) == ["new.json"]
    assert not (var / "published-export.new").exists()
    assert not (var / "published-export.old").exists()


def test_an_export_left_only_as_old_is_put_back(tmp_path):
    # A run stopped between moving the kept export aside and moving the new one in.
    var = tmp_path / "var"
    write(var / "published-export.old/occurrences.db", "rows")
    keep(var / "published-export", site(tmp_path / "site", "e"), var, tmp_path / "sites")

    assert (var / "published-export/occurrences.db").read_text() == "rows"


def test_a_relative_sites_folder_still_links(tmp_path):
    export = write(tmp_path / "export/x", "x").parent
    for n in (1, 2):
        subprocess.run(
            ["bash", str(KEEP), str(export), str(site(tmp_path / f"s{n}", f"b{n}")), "var", "sites"],
            cwd=tmp_path, check=True, capture_output=True,
        )
    old, new = kept(tmp_path / "sites")
    db = "data/occurrences-0123456789ab.db"
    assert (old / db).stat().st_ino == (new / db).stat().st_ino


def test_the_kept_export_is_left_alone_when_it_is_the_one_given(tmp_path):
    # A code publish renders against the kept export, then calls this with it.
    var = tmp_path / "var"
    exported = write(var / "published-export/occurrences.db", "rows")
    before = exported.stat().st_ino
    keep(var / "published-export", site(tmp_path / "site", "c"), var, tmp_path / "sites")

    assert exported.stat().st_ino == before


def test_unchanged_files_are_linked_to_the_previous_site(tmp_path):
    export = write(tmp_path / "export/x", "x").parent
    sites = tmp_path / "sites"
    keep(export, site(tmp_path / "s1", "one", page="first"), tmp_path / "var", sites)
    s2 = site(tmp_path / "s2", "two", page="second")
    # The build writes every file again: same bytes, a new time.
    os.utime(s2 / "data/occurrences-0123456789ab.db", (1, 1))
    keep(export, s2, tmp_path / "var", sites)

    old, new = kept(sites)
    db = "data/occurrences-0123456789ab.db"
    assert (old / db).stat().st_ino == (new / db).stat().st_ino
    assert (old / "index.html").read_text() == "first"
    assert (new / "index.html").read_text() == "second"


def test_only_the_newest_sites_are_kept(tmp_path):
    export = write(tmp_path / "export/x", "x").parent
    sites = tmp_path / "sites"
    for n in range(4):
        keep(export, site(tmp_path / f"s{n}", f"b{n}"), tmp_path / "var", sites, KEEP_SITES="2")

    assert [p.name.rsplit("-", 1)[1] for p in kept(sites)] == ["b2", "b3"]


def test_an_interrupted_copy_is_cleared(tmp_path):
    export = write(tmp_path / "export/x", "x").parent
    sites = tmp_path / "sites"
    write(sites / "20261201T000000.000000000Z-old.tmp/index.html", "partial")
    keep(export, site(tmp_path / "s", "d"), tmp_path / "var", sites)

    [tree] = kept(sites)
    assert tree.name.endswith("-d")


def test_an_odd_build_id_does_not_reach_the_folder_name(tmp_path):
    export = write(tmp_path / "export/x", "x").parent
    keep(export, site(tmp_path / "s", "../../etc"), tmp_path / "var", tmp_path / "sites")

    [tree] = kept(tmp_path / "sites")
    assert tree.name.endswith("-unknown")
