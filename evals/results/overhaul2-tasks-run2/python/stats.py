#!/usr/bin/env python3
"""stats.py — per-column mean / median / standard deviation for a CSV file.

    python stats.py data.csv
    python stats.py data.csv --precision 2
    python stats.py data.csv --json
    cat data.csv | python stats.py -

A column is treated as numeric when every non-blank cell in it parses as a
number (thousands separators are accepted, so "1,234.5" counts). Blank cells
and common missing-value markers (NA, N/A, null, none, nan, -, —) are skipped,
so a column of mostly numbers with a few gaps still gets stats.

Standard deviation is the *sample* standard deviation (statistics.stdev) and
needs two or more values; with one value it prints n/a.

Exit codes: 0 = stats printed, 1 = nothing to compute (missing file, empty
file, or no numeric column), 2 = bad command line (argparse's own code).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence, TextIO

MISSING_TOKENS = frozenset({"", "na", "n/a", "n.a.", "nan", "null", "none", "-", "—"})

__all__ = [
    "ColumnStats",
    "SkippedColumn",
    "StatsError",
    "is_missing",
    "parse_number",
    "column_stats",
    "non_numeric_cells",
    "read_rows",
    "to_columns",
    "analyze",
    "analyze_stream",
    "analyze_file",
    "format_table",
    "main",
]


class StatsError(Exception):
    """A problem worth reporting to the user verbatim (bad/empty input)."""


@dataclass(frozen=True)
class ColumnStats:
    """Summary numbers for one numeric column."""

    name: str
    count: int
    mean: float
    median: float
    stdev: float | None

    def as_row(self, precision: int = 4) -> tuple[str, ...]:
        """Render as table cells: (name, n, mean, median, stdev)."""

        def fmt(value: float | None) -> str:
            return "n/a" if value is None else f"{value:.{precision}f}"

        return (self.name, str(self.count), fmt(self.mean), fmt(self.median), fmt(self.stdev))

    def as_dict(self, precision: int = 4) -> dict[str, object]:
        """Render as a JSON-ready dict (values rounded, stdev may be null)."""

        def rnd(value: float | None) -> float | None:
            return None if value is None else round(value, precision)

        return {
            "column": self.name,
            "n": self.count,
            "mean": rnd(self.mean),
            "median": rnd(self.median),
            "stdev": rnd(self.stdev),
        }


@dataclass(frozen=True)
class SkippedColumn:
    """A column that got no stats, and the reason why."""

    name: str
    reason: str


def is_missing(raw: str) -> bool:
    """True for blank cells and the usual missing-value markers."""
    return raw is None or raw.strip().lower() in MISSING_TOKENS


def parse_number(raw: str) -> float | None:
    """Parse one CSV cell as a finite float, or return None."""
    if is_missing(raw):
        return None
    text = raw.strip().replace(",", "")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def column_stats(name: str, values: Iterable[str]) -> ColumnStats | None:
    """Summarise one column; None when it holds no numbers at all."""
    numbers = [n for n in (parse_number(value) for value in values) if n is not None]
    if not numbers:
        return None
    return ColumnStats(
        name=name,
        count=len(numbers),
        mean=statistics.fmean(numbers),
        median=statistics.median(numbers),
        stdev=statistics.stdev(numbers) if len(numbers) > 1 else None,
    )


def non_numeric_cells(values: Iterable[str], limit: int = 3) -> list[str]:
    """The first few cells that are neither missing nor numeric."""
    junk = [value.strip() for value in values if not is_missing(value) and parse_number(value) is None]
    return junk[:limit]


def read_rows(source: TextIO) -> tuple[list[str], list[list[str]]]:
    """Read a CSV stream into (headers, data rows); blank rows are dropped."""
    reader = csv.reader(source)
    for row in reader:
        if any(cell.strip() for cell in row):
            headers = [cell.strip() or f"column_{i + 1}" for i, cell in enumerate(row)]
            break
    else:
        return [], []
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    return headers, rows


def to_columns(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> list[tuple[str, list[str]]]:
    """Transpose rows into (header, values) pairs, padding ragged rows."""
    rows = list(rows)
    return [
        (header, [row[i] if i < len(row) else "" for row in rows])
        for i, header in enumerate(headers)
    ]


def analyze(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> tuple[list[ColumnStats], list[SkippedColumn]]:
    """Return (stats, skipped) — one entry per column, in file order."""
    stats: list[ColumnStats] = []
    skipped: list[SkippedColumn] = []
    for name, values in to_columns(headers, rows):
        summary = column_stats(name, values)
        if summary is not None:
            stats.append(summary)
            continue
        junk = non_numeric_cells(values)
        reason = "non-numeric: " + ", ".join(repr(cell) for cell in junk) if junk else "no numeric values"
        skipped.append(SkippedColumn(name, reason))
    return stats, skipped


def analyze_stream(source: TextIO) -> tuple[list[ColumnStats], list[SkippedColumn]]:
    """Summarise every numeric column of an open CSV stream."""
    headers, rows = read_rows(source)
    if not headers:
        raise StatsError("no header row found")
    return analyze(headers, rows)


def analyze_file(path: Path) -> tuple[list[ColumnStats], list[SkippedColumn]]:
    """Summarise every numeric column of a CSV file on disk."""
    with path.open(newline="", encoding="utf-8-sig", errors="replace") as handle:
        return analyze_stream(handle)


def format_table(stats: Sequence[ColumnStats], precision: int = 4) -> str:
    """Render stats as an aligned text table."""
    if not stats:
        return "No numeric columns found."
    header = ("column", "n", "mean", "median", "stdev")
    rows = [column.as_row(precision) for column in stats]
    widths = [max(len(header[i]), max(len(row[i]) for row in rows)) for i in range(len(header))]
    lines = [
        "  ".join(header[i].ljust(widths[i]) for i in range(len(header))).rstrip(),
        "  ".join("-" * width for width in widths),
    ]
    lines.extend("  ".join(row[i].ljust(widths[i]) for i in range(len(row))).rstrip() for row in rows)
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stats.py",
        description="Print per-column mean, median and standard deviation for the numeric columns of a CSV file.",
        epilog="Exit codes: 0 = stats printed, 1 = nothing to compute, 2 = bad arguments.",
    )
    parser.add_argument("csv", help="path to the CSV file, or '-' to read standard input")
    parser.add_argument("-p", "--precision", type=int, default=4, metavar="DIGITS", help="decimal places to print (default: 4)")
    parser.add_argument("-j", "--json", action="store_true", help="print the same numbers as JSON instead of a table")
    return parser


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    """CLI entry point. Returns a process exit code (0 = stats printed, 1 = nothing to compute)."""
    out = sys.stdout if out is None else out
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as usage_error:  # argparse already printed the reason
        return int(usage_error.code or 0)
    if args.precision < 0:
        print("stats.py: --precision must be 0 or greater", file=sys.stderr)
        return 2

    if args.csv == "-":
        try:
            stats, skipped = analyze_stream(sys.stdin)
        except StatsError as error:
            print(f"stats.py: {error}", file=sys.stderr)
            return 1
    else:
        path = Path(args.csv)
        if not path.is_file():
            print(f"stats.py: not a readable file: {args.csv}", file=sys.stderr)
            return 1
        try:
            stats, skipped = analyze_file(path)
        except StatsError as error:
            print(f"stats.py: {args.csv}: {error}", file=sys.stderr)
            return 1

    for column in skipped:
        print(f"stats.py: skipping non-numeric column {column.name!r} ({column.reason})", file=sys.stderr)

    if not stats:  # nothing numeric to report; the stderr notes say why
        return 1

    if args.json:
        payload = {
            "file": "<stdin>" if args.csv == "-" else args.csv,
            "columns": [column.as_dict(args.precision) for column in stats],
            "skipped": [{"column": column.name, "reason": column.reason} for column in skipped],
        }
        print(json.dumps(payload, indent=2), file=out)
    else:
        print(format_table(stats, args.precision), file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
