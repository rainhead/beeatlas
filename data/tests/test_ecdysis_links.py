"""The Ecdysis links loader, ecdysis_links_source: which specimen pages it fetches, its
cache of those pages, and what it records for each (beeatlas-ep4e).

It reads the specimens from ecdysis_data.occurrences, skips any already in
ecdysis_data.occurrence_links, and for the rest reads the specimen's page (from the
cache, or from Ecdysis) and yields the iNaturalist observation it links to, or None.
These tests give it a DuckDB file of their own and replace requests.get, so nothing
reaches ecdysis.org.
"""

import duckdb
import pytest
import requests

import ecdysis_pipeline

LINKED_PAGE = (
    '<div id="association-div">'
    '<a target="_blank" href="https://www.inaturalist.org/observations/{obs}">obs</a>'
    "</div>"
)
UNLINKED_PAGE = "<html><body>no association</body></html>"


@pytest.fixture
def db(tmp_path):
    """A DuckDB file with three specimens and no occurrence_links table yet, as on the
    first run."""
    path = str(tmp_path / "links.duckdb")
    with duckdb.connect(path) as con:
        con.execute("CREATE SCHEMA ecdysis_data")
        con.execute("CREATE TABLE ecdysis_data.occurrences (id VARCHAR, occurrence_id VARCHAR)")
        con.execute(
            "INSERT INTO ecdysis_data.occurrences VALUES "
            "('101', 'occ-a'), ('102', 'occ-b'), ('103', 'occ-c')"
        )
    return path


@pytest.fixture
def cache_dir(tmp_path):
    return tmp_path / "html"


class FakeGet:
    """Stands in for requests.get: answers each specimen id from `pages`, where a value
    is the page's HTML, or an exception to raise. Records the ids it was asked for."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def __call__(self, url, **_kwargs):
        occid = url.split("occid=")[1].split("&")[0]
        self.asked.append(occid)
        page = self.pages[occid]
        if isinstance(page, Exception):
            raise page
        response = requests.Response()
        response.status_code = 200
        response._content = page.encode("utf-8")
        response.encoding = "utf-8"
        return response


@pytest.fixture
def fake_get(monkeypatch):
    def install(pages):
        get = FakeGet(pages)
        monkeypatch.setattr(ecdysis_pipeline.requests, "get", get)
        return get
    monkeypatch.setattr(ecdysis_pipeline.time, "sleep", lambda _s: None)
    return install


def _run(db, cache_dir):
    return list(ecdysis_pipeline.ecdysis_links_source(db_path=db, html_cache_dir=str(cache_dir)))


def _record(db, rows):
    """Write `rows` into occurrence_links, as dlt's merge would have."""
    with duckdb.connect(db) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS ecdysis_data.occurrence_links "
            "(occurrence_id VARCHAR, host_observation_id BIGINT)"
        )
        con.executemany("INSERT INTO ecdysis_data.occurrence_links VALUES (?, ?)",
                        [(r["occurrence_id"], r["host_observation_id"]) for r in rows])


def test_first_run_reads_every_specimen(db, cache_dir, fake_get):
    get = fake_get({
        "101": LINKED_PAGE.format(obs=5001),
        "102": UNLINKED_PAGE,
        "103": LINKED_PAGE.format(obs=5003),
    })
    rows = _run(db, cache_dir)
    assert sorted(get.asked) == ["101", "102", "103"]
    assert sorted((r["occurrence_id"], r["host_observation_id"]) for r in rows) == [
        ("occ-a", 5001), ("occ-b", None), ("occ-c", 5003),
    ]


def test_a_recorded_specimen_is_not_read_again(db, cache_dir, fake_get):
    _record(db, [{"occurrence_id": "occ-a", "host_observation_id": 5001},
                 {"occurrence_id": "occ-b", "host_observation_id": None}])
    get = fake_get({"103": LINKED_PAGE.format(obs=5003)})
    rows = _run(db, cache_dir)
    assert get.asked == ["103"]
    assert rows == [{"occurrence_id": "occ-c", "host_observation_id": 5003}]


def test_a_fetched_page_is_cached_and_a_cached_page_is_not_fetched(db, cache_dir, fake_get):
    fake_get({"101": LINKED_PAGE.format(obs=5001),
              "102": UNLINKED_PAGE,
              "103": UNLINKED_PAGE})
    _run(db, cache_dir)
    assert sorted(p.name for p in cache_dir.iterdir()) == ["101.html", "102.html", "103.html"]

    # Nothing recorded, so the next run reads all three again, from the cache.
    get = fake_get({})
    rows = _run(db, cache_dir)
    assert get.asked == []
    assert {r["occurrence_id"]: r["host_observation_id"] for r in rows}["occ-a"] == 5001


@pytest.mark.parametrize("failure", [
    requests.ConnectionError("connection reset"),
    requests.Timeout("timed out"),
    requests.HTTPError("503 Server Error"),
])
def test_a_failed_fetch_is_tried_again_on_the_next_run(db, cache_dir, fake_get, failure):
    """A specimen whose page could not be read is neither recorded nor cached: recorded
    with no link, it would count as done, and the next run would never read it."""
    fake_get({"101": failure,
              "102": UNLINKED_PAGE,
              "103": LINKED_PAGE.format(obs=5003)})
    rows = _run(db, cache_dir)
    assert sorted(r["occurrence_id"] for r in rows) == ["occ-b", "occ-c"]
    assert not (cache_dir / "101.html").exists()

    _record(db, rows)
    get = fake_get({"101": LINKED_PAGE.format(obs=5001)})
    rows = _run(db, cache_dir)
    assert get.asked == ["101"]
    assert rows == [{"occurrence_id": "occ-a", "host_observation_id": 5001}]


def test_an_http_error_status_is_a_failed_fetch(db, cache_dir, monkeypatch, fake_get):
    """raise_for_status turns a 5xx into requests.HTTPError, which the loader must treat
    as a failure rather than parse the error page as a page with no link."""
    fake_get({})

    def error_page(url, **_kwargs):
        response = requests.Response()
        response.status_code = 502
        response._content = b"<html>Bad Gateway</html>"
        response.url = url
        return response
    monkeypatch.setattr(ecdysis_pipeline.requests, "get", error_page)
    assert _run(db, cache_dir) == []
    assert not cache_dir.exists() or list(cache_dir.iterdir()) == []


def test_load_links_records_through_dlt_and_retries_a_failure(db, cache_dir, fake_get,
                                                               tmp_path, monkeypatch):
    """The real load: dlt merges the rows into occurrence_links, and the next run reads
    only the specimen whose fetch failed."""
    monkeypatch.setattr(ecdysis_pipeline, "DB_PATH", db)
    monkeypatch.setenv("DLT_DATA_DIR", str(tmp_path / "dlt"))
    monkeypatch.setenv("SOURCES__ECDYSIS_LINKS__HTML_CACHE_DIR", str(cache_dir))

    fake_get({"101": requests.ConnectionError("reset"),
              "102": UNLINKED_PAGE,
              "103": LINKED_PAGE.format(obs=5003)})
    ecdysis_pipeline.load_links()

    get = fake_get({"101": LINKED_PAGE.format(obs=5001)})
    ecdysis_pipeline.load_links()
    assert get.asked == ["101"]

    with duckdb.connect(db, read_only=True) as con:
        rows = con.execute(
            "SELECT occurrence_id, host_observation_id FROM ecdysis_data.occurrence_links "
            "ORDER BY occurrence_id"
        ).fetchall()
    assert rows == [("occ-a", 5001), ("occ-b", None), ("occ-c", 5003)]
