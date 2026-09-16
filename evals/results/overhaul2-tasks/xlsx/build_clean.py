"""Clean sales_export.csv into sales_clean.xlsx (data + summary + notes)."""
import re
from datetime import datetime

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SRC = "sales_export.csv"

# ---------- read raw ----------
with open(SRC, newline="") as f:
    raw = list(csv_reader := __import__("csv").reader(f))

header = raw[0]
body = raw[1:]

# ---------- repair malformed rows ----------
# A row is malformed when the amount column contained an unquoted comma
# (e.g. 1014,"04/21/2026",North,Gadget,€1,130.00,3 -> 7 fields).
# Merge the extra field back into the amount, then re-split qty.
repaired = []
malformed_count = 0
for r in body:
    if len(r) == 6:
        repaired.append(r)
    elif len(r) == 7:
        malformed_count += 1
        merged = r[:4] + [r[4] + r[5]] + [r[6]]
        repaired.append(merged)
    else:
        raise ValueError(f"unexpected row shape: {r}")

# ---------- junk trailing row ----------
junk = [r for r in repaired if r[0].startswith("---")]
repaired = [r for r in repaired if not r[0].startswith("---")]
junk_count = len(junk)

df = pd.DataFrame(repaired, columns=header)

# ---------- dates -> ISO ----------
def parse_date(s):
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%b %d %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unparseable date: {s!r}")

date_fix_count = sum(
    1 for s in df["date"] if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s.strip())
)
df["date"] = df["date"].map(parse_date)

# ---------- amount -> numeric ----------
def parse_amount(s):
    s = s.strip()
    if s == "":
        return float("nan")
    return float(re.sub(r"[$,£€\s]", "", s))

amount_fix_count = sum(
    1 for s in df["amount"] if s.strip() == "" or re.search(r"[$,£€]", s)
)
df["amount"] = df["amount"].map(parse_amount)
df["qty"] = pd.to_numeric(df["qty"])

# ---------- duplicates ----------
dup_count = df.duplicated(keep="first").sum()
df = df.drop_duplicates(keep="first").reset_index(drop=True)

# ---------- blanks ----------
blank_amounts = df["amount"].isna().sum()
blank_regions = (df["region"].str.strip() == "").sum()
blank_rows = df[df["amount"].isna() | (df["region"].str.strip() == "")]
blank_count = len(blank_rows)
blank_detail = "; ".join(
    f"order {r.order_id}: {'blank amount' if pd.isna(r.amount) else ''}"
    f"{' & ' if pd.isna(r.amount) and str(r.region).strip()=='' else ''}"
    f"{'blank region' if str(r.region).strip()=='' else ''}"
    for r in blank_rows.itertuples()
)
df = df[df["amount"].notna() & (df["region"].str.strip() != "")].reset_index(drop=True)

# ---------- month helper column ----------
df["month"] = df["date"].map(lambda d: d.strftime("%Y-%m"))

# ---------- workbook ----------
wb = Workbook()
ws = wb.active
ws.title = "data"

cols = ["order_id", "date", "region", "product", "amount", "qty", "month"]
ws.append(cols)
for row in df.itertuples(index=False):
    ws.append(list(row))

n = len(df) + 1  # last data row in sheet (header = row 1)
bold = Font(bold=True)
hdr_fill = PatternFill("solid", fgColor="DDEBF7")
for cell in ws[1]:
    cell.font = bold
    cell.fill = hdr_fill
ws.freeze_panes = "A2"

date_col = "B"; region_col = "C"; amount_col = "E"; month_col = "G"
for r in range(2, n + 1):
    ws[f"{date_col}{r}"].number_format = "yyyy-mm-dd"
    ws[f"{amount_col}{r}"].number_format = "#,##0.00"
for i, col in enumerate(cols, 1):
    ws.column_dimensions[get_column_letter(i)].width = max(12, len(col) + 4)

# ---------- summary sheet with LIVE formulas ----------
summary = wb.create_sheet("summary")
summary.append(["By region"])
summary["A1"].font = bold
summary.append(["Region", "Total", "Count", "Average"])
for cell in summary[2]:
    cell.font = bold

regions = sorted(df["region"].unique())
r0 = 3
for i, region in enumerate(regions, start=r0):
    summary[f"A{i}"] = region
    summary[f"B{i}"] = (
        f"=SUMIF(data!${region_col}$2:${region_col}${n},A{i},"
        f"data!${amount_col}$2:${amount_col}${n})"
    )
    summary[f"C{i}"] = f"=COUNTIF(data!${region_col}$2:${region_col}${n},A{i})"
    summary[f"D{i}"] = f"=IF(C{i}=0,0,B{i}/C{i})"
    for col in "BD":
        summary[f"{col}{i}"].number_format = "#,##0.00"

r_last = r0 + len(regions) - 1
tot = r_last + 1
summary[f"A{tot}"] = "Total"
summary[f"B{tot}"] = f"=SUM(B{r0}:B{r_last})"
summary[f"C{tot}"] = f"=SUM(C{r0}:C{r_last})"
summary[f"D{tot}"] = f"=IF(C{tot}=0,0,B{tot}/C{tot})"
for col in "ABCD":
    summary[f"{col}{tot}"].font = bold
summary[f"B{tot}"].number_format = "#,##0.00"
summary[f"D{tot}"].number_format = "#,##0.00"

# by month block
m0 = tot + 2
summary[f"A{m0}"] = "By month"
summary[f"A{m0}"].font = bold
for j, v in enumerate(["Month", "Total", "Count", "Average"]):
    summary.cell(row=m0 + 1, column=1 + j, value=v).font = bold
months = sorted(df["month"].unique())
m_first = m0 + 2
for i, month in enumerate(months, start=m_first):
    summary[f"A{i}"] = month
    summary[f"B{i}"] = (
        f"=SUMIFS(data!${amount_col}$2:${amount_col}${n},"
        f"data!${month_col}$2:${month_col}${n},A{i})"
    )
    summary[f"C{i}"] = (
        f"=COUNTIFS(data!${month_col}$2:${month_col}${n},A{i})"
    )
    summary[f"D{i}"] = f"=IF(C{i}=0,0,B{i}/C{i})"
    for col in "BD":
        summary[f"{col}{i}"].number_format = "#,##0.00"
m_last = m_first + len(months) - 1
mtot = m_last + 1
summary[f"A{mtot}"] = "Total"
summary[f"B{mtot}"] = f"=SUM(B{m_first}:B{m_last})"
summary[f"C{mtot}"] = f"=SUM(C{m_first}:C{m_last})"
summary[f"D{mtot}"] = f"=IF(C{mtot}=0,0,B{mtot}/C{mtot})"
for col in "ABCD":
    summary[f"{col}{mtot}"].font = bold
summary[f"B{mtot}"].number_format = "#,##0.00"
summary[f"D{mtot}"].number_format = "#,##0.00"

# conditional formatting: region totals above their mean -> green
summary.conditional_formatting.add(
    f"B{r0}:B{r_last}",
    CellIsRule(operator="greaterThan", formula=[f"AVERAGE($B${r0}:$B${r_last})"],
               fill=PatternFill("solid", fgColor="C6EFCE")),
)

# chart: total by region
chart = BarChart()
chart.title = "Total sales by region"
chart.add_data(
    Reference(summary, min_col=2, min_row=2, max_row=r_last), titles_from_data=True
)
chart.set_categories(Reference(summary, min_col=1, min_row=r0, max_row=r_last))
chart.height, chart.width = 7, 14
summary.add_chart(chart, "F2")
summary.column_dimensions["A"].width = 16

# ---------- notes sheet ----------
notes = wb.create_sheet("notes")
notes["A1"] = "Cleaning log — sales_export.csv → sales_clean.xlsx"
notes["A1"].font = bold
notes["A2"] = f"Rows in export (excl. header): {len(raw) - 1}"
notes["A3"] = (
    f"Malformed rows repaired (unquoted comma inside amount, e.g. "
    f"'€1,130.00' split across two fields): {malformed_count} "
    f"(orders 1014, 1019, 1020)"
)
notes["A5"] = (
    "Dates normalised to ISO from three formats (YYYY-MM-DD, MM/DD/YYYY, "
    "'Mon DD YYYY'): %d rows changed" % date_fix_count
)
notes["A6"] = (
    f"Amounts converted to numeric (currency symbols $/€ and thousands "
    f"separators stripped): {amount_fix_count} rows changed"
)
notes["A7"] = f"Exact duplicate rows removed: {dup_count} (orders 1002, 1007)"
notes["A8"] = (
    f"Rows dropped for blanks: {blank_count} — order 1009 (blank region and "
    f"blank amount), order 1016 (blank amount). {blank_detail}"
)
notes["A9"] = f"Clean rows kept: {len(df)} (of {len(raw) - 1} exported)"
notes["A10"] = (
    "summary sheet uses live SUMIF/COUNTIF/SUMIFS/COUNTIFS formulas over the "
    "data sheet — edit a row in data and the totals recompute."
)
notes["A11"] = "A 'month' helper column (YYYY-MM) was added to data for the by-month formulas."
notes.column_dimensions["A"].width = 100
for r in range(1, 12):
    notes[f"A{r}"].alignment = Alignment(wrap_text=True)

wb.save("sales_clean.xlsx")
print("saved sales_clean.xlsx")
print(f"malformed={malformed_count} junk={junk_count} date_fix={date_fix_count} "
      f"amount_fix={amount_fix_count} dups={dup_count} blanks={blank_count} kept={len(df)}")
print(df.to_string(index=False))
