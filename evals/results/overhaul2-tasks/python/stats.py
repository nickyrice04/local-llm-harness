"""stats.py — per-column mean, median and standard deviation for a CSV file.

Library use:

    from stats import column_stats, summarize
    summarize("data.csv")            # -> list of (column, stats, skipped)

Command line:

    python stats.py data.csv [--delimiter ,] [--precision N] [--all]

Standard deviation is the *sample* stdev (denominator n-1), so a column with
fewer than two numeric values has no stdev and prints as "n/a".
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, TextIO

__all__ = [
    "ColumnStats",
    "is_number",
    "parse_number",
    "numeric_values",
    "column_stats",
    "read_csv",
    "summarize",
    "format_table",
    "main",
]


# --------------------------------------------------------------------------
# parsing single values
# --------------------------------------------------------------------------
def parse_number(text: str) -> float | None:
    """Return text as a float, or None if it is blank / not a number.

    Thousands separators and a leading currency sign are tolerated, so
    "1,234.5" and "$1,234.5" both parse.
    """
    if text is None:
        return None
    cleaned = str(text).strip().strip("\"").strip("'")
    if not cleaned:
        return None
    if cleaned[0] in "$\u00a3\u20ac":
        cleaned = cleaned[1:]
    cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def is_number(text: str) -> bool:
    """True when parse_number() would succeed on text."""
    return parse_number(text) is not None


def numeric_values(texts: Iterable[str]) -> list[float]:
    """Parse every entry of texts, dropping the ones that are not numbers."""
    return [value for value in (parse_number(text) for text in texts) if value is not None]


# --------------------------------------------------------------------------
# per-column statistics
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ColumnStats:
    """Mean, median and sample stdev of one column's numeric values."""

    name: str
    n: int
    mean: float
    median: float
    stdev: float | None
    skipped: int = 0

    def as_row(self, precision: int = 4) -> tuple[str, ...]:
        """Format as (name, n, mean, median, stdev) for printing."""
        fmt = f"{{:.{precision}f}}"

        def show(value: float | None) -> str:
            # NaN marks a column that was listed with --all but has no numbers.
            return "n/a" if value is None or value != value else fmt.format(value)

        return (self.name, str(self.n), show(self.mean), show(self.median), show(self.stdev))


def column_stats(name: str, texts: Iterable[str]) -> ColumnStats | None:
    """Stats for one column, or None if it holds no numeric values at all.

    `skipped` counts the non-blank cells that were not numbers, so a column
    that is mostly text still shows how much of it was thrown away.
    """
    cells = [text for text in texts if text is not None and str(text).strip() != ""]
    values = numeric_values(cells)
    if not values:
        return None
    stdev = statistics.stdev(values) if len(values) > 1 else None
    return ColumnStats(
        name=name,
        n=len(values),
        mean=statistics.fmean(values),
        median=statistics.median(values),
        stdev=stdev,
        skipped=len(cells) - len(values),
    )


def read_csv(source: TextIO, delimiter: str = ",") -> dict[str, list[str | None]]:
    """Read source as delimited text -> {column name: values}.

    A value of None marks a cell that was missing from that row (short row or
    ragged CSV), which keeps the column's n honest.
    """
    reader = csv.reader(source, delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        return {}
    names = [name.strip() or f"column_{i + 1}" for i, name in enumerate(header)]
    columns: dict[str, list[str | None]] = {name: [] for name in names}
    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            continue  # blank line
        for name, cell in zip(names, row):
            columns[name].append(cell)
        for name in names[len(row):]:
            columns[name].append(None)
    return columns


# --------------------------------------------------------------------------
# whole-file summary
# --------------------------------------------------------------------------
def summarize(path: str | Path, delimiter: str = ",") -> list[tuple[str, ColumnStats, int]]:
    """Summarise every column of the CSV at path.

    Returns [(column name, stats, skipped)] for the columns that carry
    numbers; a column of text has no meaningful mean, so it is dropped.
    """
    with open(path, newline="", encoding="utf-8-sig") as handle:
        columns = read_csv(handle, delimiter=delimiter)
    return summarise_columns(columns)


def summarise_columns(columns: dict[str, list[str | None]], numeric_only: bool = True) -> list[tuple[str, ColumnStats, int]]:
    """Turn {column: values} into rows; with numeric_only=False, text columns are kept as n/a rows."""
    rows: list[tuple[str, ColumnStats, int]] = []
    for name, cells in columns.items():
        stats = column_stats(name, cells)
        if stats is not None:
            rows.append((name, stats, stats.skipped))
        elif not numeric_only:
            placeholder = ColumnStats(name=name, n=0, mean=float("nan"), median=float("nan"), stdev=None)
            rows.append((name, placeholder, len([cell for cell in cells if cell and str(cell).strip()])))
    return rows


def format_table(rows: Iterable[tuple[str, ColumnStats, int]], precision: int = 4) -> str:
    """Render summarize() output as an aligned text table."""
    rows = list(rows)
    if not rows:
        return "No numeric columns found."
    header = ("column", "n", "mean", "median", "stdev")
    body = [stats.as_row(precision) for _, stats, _ in rows]
    widths = [max(len(header[i]), max(len(row[i]) for row in body)) for i in range(5)]
    lines = [
        "  ".join(header[i].ljust(widths[i]) for i in range(5)).rstrip(),
        "  ".join("-" * width for width in widths),
    ]
    lines += ["  ".join(value.ljust(widths[i]) for i, value in enumerate(row)).rstrip() for row in body]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns a process exit code (0 = summary printed)."""
    parser = argparse.ArgumentParser(
        prog="stats.py",
        description="Print per-column mean, median and standard deviation for a CSV file.",
    )
    parser.add_argument("csv", nargs="?", help="CSV file to summarise (use - for stdin)")
    parser.add_argument("--delimiter", "-d", default=",", help="field delimiter (default: ,)")
    parser.add_argument("--precision", "-p", type=int, default=4, help="decimal places to print (default: 4)")
    parser.add_argument("--all", "-a", action="store_true", help="also list columns with no numeric values")
    args = parser.parse_args(argv)

    if not args.csv:
        parser.error("a CSV file is required (or - to read stdin)")

    if args.csv == "-":
        columns = read_csv(sys.stdin, delimiter=args.delimiter)
    else:
        path = Path(args.csv)
        if not path.exists():
            print(f"stats.py: no such file: {path}", file=sys.stderr)
            return 2
        with open(path, newline="", encoding="utf-8-sig") as handle:
            columns = read_csv(handle, delimiter=args.delimiter)

    rows = summarise_columns(columns, numeric_only=not args.all)
    if not rows:
        print("No numeric columns found.")
        return 1
    print(format_table(rows, precision=args.precision))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
