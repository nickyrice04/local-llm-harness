"""Tests for stats.py — run with: python -m pytest -q"""

from __future__ import annotations

import io
import json
import statistics

import pytest

import stats


def rows(*lines: str) -> list[list[str]]:
    """Split literal CSV lines into cells (helper for the pure functions)."""
    return [line.split(",") for line in lines]


def write_csv(tmp_path, text: str, name: str = "data.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- number parsing -------------------------------------------------------


@pytest.mark.parametrize(
    "cell,expected",
    [
        ("7", 7.0),
        (" 3.5 ", 3.5),
        ("-2", -2.0),
        ("1e3", 1000.0),
        ("1,234.5", 1234.5),
        ("", None),
        ("NA", None),
        ("n/a", None),
        ("null", None),
        ("-", None),
        ("abc", None),
        ("inf", None),
        ("NaN", None),
    ],
)
def test_parse_number(cell, expected):
    assert stats.parse_number(cell) == expected


def test_column_stats_skips_missing_cells():
    summary = stats.column_stats("x", ["1", "", "NA", "3"])
    assert summary is not None
    assert summary.count == 2
    assert summary.mean == pytest.approx(2.0)


def test_column_stats_returns_none_for_text_column():
    assert stats.column_stats("city", ["Lisbon", "Porto"]) is None


# --- statistics -----------------------------------------------------------
def test_median_and_stdev_match_statistics_module():
    values = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]
    summary = stats.column_stats("x", [str(v) for v in values])
    assert summary is not None
    assert summary.count == 8
    assert summary.mean == pytest.approx(statistics.fmean(values))
    assert summary.median == pytest.approx(4.5)
    assert summary.stdev == pytest.approx(statistics.stdev(values))


def test_single_value_has_no_stdev():
    summary = stats.column_stats("x", ["5"])
    assert summary is not None
    assert summary.mean == 5.0
    assert summary.stdev is None


def test_constant_column_has_zero_stdev():
    summary = stats.column_stats("x", ["2", "2", "2"])
    assert summary is not None
    assert summary.stdev == pytest.approx(0.0)


# --- analysis -------------------------------------------------------------


def test_analyze_handles_ragged_rows_and_blanks():
    headers = ["temp", "city"]
    data = rows("20.0,Lisbon", "21.5", "22.0,Porto,extra")
    summary, skipped = stats.analyze(headers, data)
    assert [c.name for c in summary] == ["temp"]
    assert summary[0].count == 3
    assert summary[0].mean == pytest.approx((20.0 + 21.5 + 22.0) / 3)
    assert [c.name for c in skipped] == ["city"]


def test_analyze_reports_non_numeric_reason():
    summary, skipped = stats.analyze(["code"], rows("abc", "def"))
    assert summary == []
    assert skipped[0].reason.startswith("non-numeric:")
    assert "'abc'" in skipped[0].reason


def test_analyze_stream_on_empty_input():
    with pytest.raises(stats.StatsError):
        stats.analyze_stream(io.StringIO("\n\n"))


# --- formatting -----------------------------------------------------------


def test_format_table_is_aligned_and_labeled():
    summary = stats.column_stats("temp", ["1", "2", "3"])
    table = stats.format_table([summary], precision=2)
    lines = table.splitlines()
    assert lines[0].split() == ["column", "n", "mean", "median", "stdev"]
    assert lines[2].split() == ["temp", "3", "2.00", "2.00", "1.00"]


def test_format_table_with_no_columns():
    assert stats.format_table([]) == "No numeric columns found."


def test_as_dict_rounds_and_keeps_null_stdev():
    summary = stats.column_stats("x", ["5"])
    assert summary.as_dict(2) == {"column": "x", "n": 1, "mean": 5.0, "median": 5.0, "stdev": None}


# --- CLI ------------------------------------------------------------------


def test_cli_prints_table(tmp_path, capsys):
    path = write_csv(tmp_path, "temp,humidity\n20,50\n22,60\n24,45\n")
    assert stats.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].split() == ["column", "n", "mean", "median", "stdev"]
    assert [line.split()[0] for line in out.splitlines()[2:]] == ["temp", "humidity"]


def test_cli_precision_flag(tmp_path, capsys):
    path = write_csv(tmp_path, "x\n1.23456\n2.34567\n")
    assert stats.main([str(path), "--precision", "2"]) == 0
    assert "1.79" in capsys.readouterr().out  # mean/median 1.790115 -> 1.79


def test_cli_json_output(tmp_path, capsys):
    path = write_csv(tmp_path, "temp,city\n20.0,Lisbon\n21.5,Porto\n")
    assert stats.main([str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [c["column"] for c in payload["columns"]] == ["temp"]
    assert payload["columns"][0]["n"] == 2
    assert payload["skipped"][0]["column"] == "city"


def test_cli_rejects_missing_file(tmp_path, capsys):
    assert stats.main([str(tmp_path / "nope.csv")]) == 1
    assert "not a readable file" in capsys.readouterr().err


def test_cli_rejects_empty_file(tmp_path, capsys):
    path = write_csv(tmp_path, "\n")
    assert stats.main([str(path)]) == 1
    assert "no header row" in capsys.readouterr().err


def test_cli_rejects_negative_precision(tmp_path, capsys):
    path = write_csv(tmp_path, "x\n1\n")
    assert stats.main([str(path), "--precision", "-1"]) == 2
    assert "precision" in capsys.readouterr().err


def test_cli_warns_about_non_numeric_columns(tmp_path, capsys):
    path = write_csv(tmp_path, "city\nLisbon\n")
    assert stats.main([str(path)]) == 1
    captured = capsys.readouterr()
    assert "skipping non-numeric column 'city'" in captured.err
    assert captured.out == ""


def test_cli_reads_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("temp\n20\n22\n"))
    assert stats.main(["-"]) == 0
    assert "temp" in capsys.readouterr().out


def test_cli_handles_real_csv_file(tmp_path, capsys):
    """End-to-end: a messy file with blanks, thousands separators and text."""
    path = write_csv(tmp_path, "city,temp_f,temp_c\nLisbon,75.2,24.0\nPorto,68.1,\nMadrid,,25.5\n")
    assert stats.main([str(path)]) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines()[2].split()[0] == "temp_f"
    assert "temp_c" in captured.out
    assert "city" not in captured.out
