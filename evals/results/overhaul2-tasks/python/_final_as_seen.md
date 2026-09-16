

Writing `stats.py` (stdlib only — `csv`, `statistics`, `argparse`).



Tests pass on the first run, but two of them are sloppy (one asserts `not math.isnan(0.0)`, and one doesn't actually feed stdin). Let me tighten them and re-run.



**Done — `stats.py` + `test_stats.py` written, 26 tests passing.**

**`stats.py`** (stdlib only: `csv`, `statistics`, `argparse`)
- `parse_number()` / `numeric_values()` — tolerant number parsing (strips quotes, currency signs, thousands separators).
- `column_stats()` — mean, median, **sample** stdev (n−1, via `statistics.stdev`); a column with one value has no stdev and prints `n/a`.
- `read_csv()` — handles blank lines, ragged rows (missing cells tracked so `n` stays honest), and BOM.
- `summarize()` / `format_table()` / `main()` — library API plus CLI.

```
$ python stats.py weather.csv
column    n  mean     median   stdev
--------  -  -------  -------  -------
temp      4  24.9375  24.9500  5.0783
humidity  4  63.7500  63.0000  20.5649
```

**CLI**
```
python stats.py data.csv                 # or "-" for stdin
python stats.py data.csv -d '\t' -p 2    # delimiter + decimal places
python stats.py data.csv --all           # also list non-numeric columns (as n/a)
```
Exit codes: `0` table printed, `1` no numeric columns, `2` file not found.

**Tests** — `python -m pytest -q` → `26 passed`. They cover number parsing, stats cross-checked against `statistics.fmean/median/stdev`, ragged/blank/empty input, and the CLI as a subprocess (stdout table, stdin mode, `--precision`, missing file → 2, text-only file → 1).

Two choices worth flagging in case you'd rather they went the other way: non-numeric columns are dropped from the default output (shown as `n/a` rows under `--all`), and stdev is the sample statistic — population stdev would need `/n`.