Done — **sales_clean.xlsx** is built and verified. 22 exported rows → **17 clean rows**, all checks passing.

**What was fixed (row counts):**

| Fix | Rows touched |
|---|---|
| Malformed rows — unquoted comma inside amount (`€1,130.00` split across two CSV fields: orders 1014, 1019, 1020) | 3 repaired |
| Junk trailing row (`--- end of export ---`) | 1 dropped |
| Dates normalized to ISO from three formats (`YYYY-MM-DD`, `MM/DD/YYYY`, `Mon DD YYYY`) | 14 changed |
| Amounts made numeric ($/€ symbols + thousands separators stripped) | 21 changed |
| Exact duplicates (orders 1002, 1007) | 2 dropped |
| Blanks (order 1009 blank region **and** amount; order 1016 blank amount) | 3 dropped |

**Workbook layout:**
- **data** — 17 clean rows, ISO dates, numeric amounts, plus a `month` helper column (YYYY-MM) for the by-month formulas. Frozen header, formatted.
- **summary** — two blocks of *live formulas*, no pasted values: by region (`SUMIF`/`COUNTIF` + average) and by month (`SUMIFS`/`COUNTIFS` + average), each with a total row, a bar chart of total sales by region, and conditional formatting on region totals. Edit any row in `data` and every total recomputes.
- **notes** — the full cleaning log above, written into the sheet.

**Verification:** `verify_file` recalculated all 36 formulas in LibreOffice — PASS, no errors, no empty formulas. Spot-checks match an independent pandas recompute: East total **6025.50**, North **5634.75** (and the formula ranges correctly cover only data rows 2–18, no header bleed). Grand total across regions and months agrees: **23,090.25**.

One judgment call to flag: I dropped the blank-amount rows (1009, 1016) rather than zero-filling them, and dropped 1009's blank region — a region guess would have polluted the by-region totals. If you'd rather keep them with imputed values, say the word and I'll regenerate.

The builder script is saved as `build_clean.py` alongside the workbook, so the whole pipeline is rerunnable if the export changes.Verified — **sales_clean.xlsx** is complete and passes the final check: 3 sheets (data / summary / notes), 36 live formulas, all recalculated correctly in LibreOffice (e.g. East total 6025.50, North 5634.75 — matching the independent pandas recompute). 22 exported rows cleaned to 17; the workbook is ready to open in Excel.