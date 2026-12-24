"""Every dlt loader hands DuckDB Parquet files, not SQL (beeatlas-7n6n).

dlt's DuckDB destination writes INSERT ... VALUES statements unless it is told
otherwise. A loader that forgets still loads the right rows, so nothing else would
notice, but DuckDB 2.0 needs many times the memory to parse them.
"""
import ast
from pathlib import Path

import pytest

DATA = Path(__file__).parent.parent


def _pipeline_runs(path: Path) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "pipeline.run"
    ]


LOADERS = sorted(p.name for p in DATA.glob("*.py") if _pipeline_runs(p))


def test_the_loaders_are_found():
    assert {"ecdysis_pipeline.py", "inaturalist_pipeline.py", "waba_pipeline.py"} <= set(LOADERS)


@pytest.mark.parametrize("name", LOADERS)
def test_every_load_is_parquet(name):
    for call in _pipeline_runs(DATA / name):
        formats = [ast.literal_eval(k.value) for k in call.keywords if k.arg == "loader_file_format"]
        assert formats == ["parquet"], f"{name}:{call.lineno} does not load Parquet"
