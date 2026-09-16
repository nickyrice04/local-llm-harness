"""Tests for stats.py.  Run with:  python -m pytest -q"""

from __future__ import annotations

import math
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

import stats

SCRIPT = Path(__file__).parent / "stats.py"

SAMPLE = """name,price,qty
widget,10.0,3
sprocket,20.0,7
gizmo,30.0,14
"""


# ---------------------------------------------------------------- parse_number
def test_parse_number_plain():
    assert stats.parse_number("3.5") == 3.5
    assert stats.parse_number("  -2 ") == -2.0


def test_parse_number_rejects_blanks_and_text():
    assert stats.parse_number("") is None
    assert stats.parse_number("   ") is None
    assert stats.parse_number("abc") is None
    assert stats.parse_number(None) is None


def test_parse_number_tolerates_currency_and_thousands():
    assert stats.parse_number("$1,234.5") == 1234.5
    assert stats.parse_number('"2.5"') == 2.5


def test_is_number():
    assert stats.is_number("1e3")
    assert not stats.is_number("1e")


def test_numeric_values_skips_non_numbers():
    assert stats.numeric_values(["1", "x", "", "2"]) == [1.0, 2.0]


# --------------------------------------------------------------- column_stats
def test_column_stats_known_values():
    stats_obj = stats.column_stats("x", ["1", "2", "3", "4"])
    assert stats_obj is not None
    assert stats_obj.n == 4
    assert stats_obj.mean == pytest.approx(2.5)
    assert stats_obj.median == pytest.approx(2.5)
    assert stats_obj.stdev == pytest.approx(statistics.stdev([1, 2, 3, 4]))


def test_column_stats_matches_statistics_module():
    values = ["12.5", "7", "100", "3.25", "44", "44", "8"]
    stats_obj = stats.column_stats("x", values)
    numbers = [float(v) for v in values]
    assert stats_obj.mean == pytest.approx(statistics.fmean(numbers))
    assert stats_obj.median == pytest.approx(statistics.median(numbers))
    assert stats_obj.stdev == pytest.approx(statistics.stdev(numbers))


def test_column_stats_counts_skipped_cells():
    stats_obj = stats.column_stats("x", ["1", "2", "n/a", "", "3"])
    assert (stats_obj.n, stats_obj.skipped) == (3, 1)


def test_column_stats_single_value_has_no_stdev():
    stats_obj = stats.column_stats("x", ["5"])
    assert stats_obj.n == 1
    assert stats_obj.mean == 5.0
    assert stats_obj.stdev is None


def test_column_stats_non_numeric_column_returns_none():
    assert stats.column_stats("label", ["red", "blue"]) is None


def test_as_row_formats_and_flags_missing_stdev():
    stats_obj = stats.column_stats("x", ["1", "2"])
    assert stats_obj.as_row(2) == ("x", "2", "1.50", "1.50", "0.71")
    assert stats.column_stats("x", ["1"]).as_row(4)[-1] == "n/a"


# -------------------------------------------------------------------- read_csv
def test_read_csv_columns_and_missing_cells():
    columns = stats.read_csv(io_string(SAMPLE))
    assert set(columns) == {"name", "price", "qty"}
    assert columns["price"] == ["10.0", "20.0", "30.0"]


def test_read_csv_handles_ragged_rows():
    columns = stats.read_csv(io_string("a,b\n1,2\n3\n"))
    assert columns["a"] == ["1", "3"]
    assert columns["b"] == ["2", None]


def test_read_csv_skips_blank_lines():
    columns = stats.read_csv(io_string("a,b\n1,2\n\n3,4\n"))
    assert columns["b"] == ["2", "4"]


def test_read_csv_empty_file():
    assert stats.read_csv(io_string("")) == {}


def io_string(text: str):
    import io

    return io.StringIO(text)


# -------------------------------------------------------------------- summarize
def test_summarize_sample(tmp_path):
    csv_path = tmp_path / "sample.csv"
    csv_path.write_text(SAMPLE, encoding="utf-8")
    rows = stats.summarize(csv_path)
    names = [name for name, _, _ in rows]
    assert names == ["price", "qty"]  # the text column is dropped
    price = dict((name, (s, skipped)) for name, s, skipped in rows)["price"]
    assert price[0].mean == pytest.approx(20.0)
    assert price[0].median == pytest.approx(20.0)
    assert price[1] == 0


def test_summarize_accepts_path_and_str(tmp_path):
    csv_path = tmp_path / "sample.csv"
    csv_path.write_text(SAMPLE, encoding="utf-8")
    assert len(stats.summarize(str(csv_path))) == 2


def test_summarize_tsv(tmp_path):
    csv_path = tmp_path / "sample.tsv"
    csv_path.write_text("price\tqty\n1\t2\n3\t4\n", encoding="utf-8")
    rows = stats.summarize(csv_path, delimiter="\t")
    assert [name for name, _, _ in rows] == ["price", "qty"]


def test_format_table_alignment(tmp_path):
    text = stats.format_table(stats.summarize(_write_sample(tmp_path)))
    lines = text.splitlines()
    assert lines[0].startswith("column")
    assert set(lines[0].split()) == {"column", "n", "mean", "median", "stdev"}
    assert "price" in text and "qty" in text
    assert len(lines) == 4  # header + rule + two numeric columns


def test_format_table_empty():
    assert stats.format_table([]) == "No numeric columns found."


def _write_sample(tmp_path) -> str:
    path = Path(tmp_path) / "sample.csv"
    path.write_text(SAMPLE, encoding="utf-8")
    return str(path)


# -------------------------------------------------------------------------- CLI
def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(SCRIPT.parent),
    )


def test_cli_prints_table(tmp_path):
    csv_path = tmp_path / "sample.csv"
    csv_path.write_text(SAMPLE, encoding="utf-8")
    result = run_cli(str(csv_path))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0].startswith("column")
    assert "price" in result.stdout and "qty" in result.stdout


def test_cli_missing_file_exits_2(tmp_path):
    result = run_cli(str(tmp_path / "nope.csv"))
    assert result.returncode == 2
    assert "no such file" in result.stderr


def test_cli_non_numeric_file_exits_1(tmp_path):
    csv_path = tmp_path / "text.csv"
    csv_path.write_text("label\nred\nblue\n", encoding="utf-8")
    result = run_cli(str(csv_path))
    assert result.returncode == 1
    assert "No numeric columns" in result.stdout


def test_main_accepts_relative_path(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sample.csv").write_text(SAMPLE, encoding="utf-8")
    assert stats.main(["sample.csv"]) == 0
    assert "price" in capsys.readouterr().out


def test_cli_reads_stdin():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "-"],
        input=SAMPLE,
        capture_output=True,
        text=True,
        cwd=str(SCRIPT.parent),
    )
    assert result.returncode == 0, result.stderr
    assert "price" in result.stdout


def test_cli_precision_flag(tmp_path):
    csv_path = tmp_path / "sample.csv"
    csv_path.write_text(SAMPLE, encoding="utf-8")
    result = run_cli(str(csv_path), "--precision", "2")
    assert result.returncode == 0, result.stderr
    assert "20.00" in result.stdout
