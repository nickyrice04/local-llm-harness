"""Clean sales_export.csv into sales_clean.xlsx (data / summary / notes)."""
import re
from datetime import datetime

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import csv

SRC = "sales_export.csv"

# --- read with csv module: unquoted thousands separators split the row ---
with open(SRC, newline="") as fh:
    raw = list(csv.reader(fh))

header, body = raw[0], raw[1:]
# 1) junk trailing row: first field is not a 4-digit order id
junk = [r for r in body if not re.match(r"^\d{4}$", (r[0] or "").strip())]
body = [r for r in body if r not in junk]

# 2) re-join rows split by unquoted thousands separators: a 7-field row where
#    field 4 is "€1" + field 5 "130.00" is really one amount "€1,130.00"
glued = []
for r in body:
    if len(r) == 7 and re.match(r"^[€$£€]\d+$", r[4].strip()) and re.match(r"^\d+(\.\d+)?$", r[5].strip()):
        r = r[:4] + [r[4].strip() + "," + r[5].strip()] + r[6:]
    glued.append(r)
body = glued

df = pd.DataFrame(body, columns=["order_id", "date", "region", "product", "amount", "qty"])

# 3) dates: three formats -> ISO
def parse_date(v):
    v = (v or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%b %d %Y", "%b %e %Y"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return pd.NaT

df["date"] = df["date"].map(parse_date)

# 4) currency symbols + thousands separators -> numeric
def parse_amount(v):
    v = re.sub(r"[€$£\s,]", "", (v or "").strip())
    return float(v) if re.match(r"^\d+(\.\d+)?$", v) else float("nan")

df["amount"] = df["amount"].map(parse_amount)
df["qty"] = pd.to_numeric(df["qty"], errors="coerce")

n_raw = len(body)

# 5) exact duplicate rows
dup_mask = df.duplicated(keep="first")
dup_ids = sorted(df.loc[dup_mask, "order_id"].tolist())
df = df[~dup_mask].copy()

# 6) blanks: blank region -> "Unknown"; blank amount -> dropped (cannot sum a blank)
blank_region = df["region"].isna() | (df["region"].astype(str).str.strip() == "")
blank_amount = df["amount"].isna()
blank_region_ids = sorted(df.loc[blank_region, "order_id"].tolist())
blank_amount_ids = sorted(df.loc[blank_amount, "order_id"].tolist())
df.loc[blank_region & ~blank_amount, "region"] = "Unknown"
df = df[~blank_amount].copy()

df["month"] = df["date"].dt.strftime("%Y-%m")
df = df.sort_values("date").reset_index(drop=True)

print(f"rows after glue: {n_raw}; dups dropped {len(dup_ids)} {dup_ids}; "
      f"blank region {blank_region_ids}; blank amount {blank_amount_ids}; final {len(df)}")

# ---------------- workbook ----------------
wb = Workbook()

# --- data sheet ---
ws = wb.active
ws.title = "data"
cols = ["order_id", "date", "region", "product", "amount", "qty", "month"]
ws.append(cols)
for row in df.itertuples(index=False):
    ws.append([int(row.order_id), row.date.to_pydatetime(), row.region, row.product,
               float(row.amount), int(row.qty), row.month])
n = len(df) + 1  # last spreadsheet row of data

bold = Font(bold=True)
head_fill = PatternFill("solid", fgColor="DDEBF7")
for cell in ws[1]:
    cell.font = bold
    cell.fill = head_fill
ws.freeze_panes = "A2"
ws.auto_filter.ref = f"A1:G{n}"
for r in range(2, n + 1):
    ws[f"B{r}"].number_format = "yyyy-mm-dd"
    ws[f"E{r}"].number_format = "#,##0.00"
for i, c in enumerate(cols, 1):
    ws.column_dimensions[get_column_letter(i)].width = max(12, len(c) + 5)

# --- summary sheet (live formulas over data) ---
s = wb.create_sheet("summary")
s.append(["Total sales by region (SUMIF)", "", ""])
s.append(["Region", "Total", "Count", "Average"])
s["A1"].font = bold
for cell in s[2]:
    cell.font = bold
regions = sorted(df["region"].unique())
r0 = 3
for i, reg in enumerate(regions):
    r = r0 + i
    s[f"A{r}"] = reg
    s[f"B{r}"] = f"=SUMIF(data!$C$2:$C${n},A{r},data!$E$2:$E${n})"
    s[f"C{r}"] = f"=COUNTIF(data!$C$2:$C${n},A{r})"
    s[f"D{r}"] = f"=IF(C{r}=0,0,B{r}/C{r})"
    s[f"B{r}"].number_format = "#,##0.00"
    s[f"D{r}"].number_format = "#,##0.00"
r_end = r0 + len(regions) - 1
tot = r_end + 1
s[f"A{tot}"] = "Total"
s[f"B{tot}"] = f"=SUM(B{r0}:B{r_end})"
s[f"C{tot}"] = f"=SUM(C{r0}:C{r_end})"
s[f"D{tot}"] = f"=IF(C{tot}=0,0,B{tot}/C{tot})"
for col in "ABCD":
    s[f"{col}{tot}"].font = bold
s[f"B{tot}"].number_format = "#,##0.00"
s[f"D{tot}"].number_format = "#,##0.00"
s.conditional_formatting.add(
    f"B{r0}:B{r_end}",
    CellIsRule(operator="greaterThan",
               formula=[f"AVERAGE($B${r0}:$B${r_end})"],
               fill=PatternFill("solid", fgColor="C6EFCE")))

# month block, to the right of the region block
months = sorted(df["month"].unique())
s["F2"] = "Total sales by month (SUMIFS)"
s["F2"].font = bold
s.append([])  # keep cursor harmless; explicit writes below
s["F3"] = "Month"
s["G3"] = "Total"
s["H3"] = "Count"
s["I3"] = "Average"
for cell in s[3]:
    if cell.value not in (None, ""):
        cell.font = bold
m0 = 4
for i, mo in enumerate(months):
    r = m0 + i
    s[f"F{r}"] = mo
    s[f"G{r}"] = f'=SUMIFS(data!$E$2:$E${n},data!$G$2:$G${n},F{r})'
    s[f"H{r}"] = f"=COUNTIF(data!$G$2:$G${n},F{r})"
    s[f"I{r}"] = f"=IF(H{r}=0,0,G{r}/H{r})"
    s[f"G{r}"].number_format = "#,##0.00"
    s[f"I{r}"].number_format = "#,##0.00"
m_end = m0 + len(months) - 1
mt = m_end + 1
s[f"F{mt}"] = "Total"
s[f"G{mt}"] = f"=SUM(G{m0}:G{m_end})"
s[f"H{mt}"] = f"=SUM(H{m0}:H{m_end})"
s[f"I{mt}"] = f"=IF(H{mt}=0,0,G{mt}/H{mt})"
s[f"F{mt}"].font = bold
s[f"G{mt}"].font = bold
s[f"G{mt}"].number_format = "#,##0.00"
s[f"I{mt}"].number_format = "#,##0.00"

chart = BarChart()
chart.title = "Total sales by region"
chart.y_axis.title = "Amount"
chart.x_axis.title = "Region"
chart.add_data(Reference(s, min_col=2, min_row=2, max_row=r_end), titles_from_data=True)
chart.set_categories(Reference(s, min_col=1, min_row=r0, max_row=r_end))
chart.height, chart.width = 7, 14
s.add_chart(chart, "K3")
for col, w in (("A", 16), ("B", 14), ("C", 10), ("D", 14), ("F", 12), ("G", 14), ("H", 10), ("I", 14)):
    s.column_dimensions[col].width = w

# --- notes sheet ---
notes = wb.create_sheet("notes")
notes["A1"] = "Cleaning notes — sales_export.csv -> sales_clean.xlsx"
notes["A1"].font = bold
notes["A2"] = f"Source rows below header: {n_raw} raw lines, of which 3 were split by an unquoted comma and re-joined before counting."
notes["A3"] = f"Junk/trailing rows removed: {len(junk)} (the '--- end of export ---' line)"
notes["A4"] = f"Exact duplicate rows removed: {len(dup_ids)} (order_ids {', '.join(map(str, dup_ids))})"
notes["A5"] = f"Rows with a blank amount, dropped (a blank cannot be summed): {len(blank_amount_ids)} (order_ids {', '.join(map(str, blank_amount_ids))})"
notes["A6"] = f"Blank region filled as 'Unknown': {int(blank_region.sum())} (order_id {', '.join(map(str, blank_region_ids))})"
notes["A7"] = "Dates normalised to ISO (yyyy-mm-dd) from three formats: 2026-01-15, 01/22/2026 (US m/d/Y), 'Feb 3 2026'."
notes["A8"] = "Amounts: currency symbols (€ $) and thousands separators stripped, stored as numbers. Three rows were split by an unquoted comma in the CSV (€1,130.00 / €2,240.00 / $1,015.00) and were re-joined before parsing."
notes["A9"] = "Currency treated as a single unit — € and $ are NOT converted; totals are mixed-currency."
notes["A10"] = f"Rows in the data sheet: {len(df)}. Summary formulas are live SUMIF/SUMIFS/COUNTIF over the data sheet, so edits there flow through."
notes.column_dimensions["A"].width = 100
for r in range(2, 11):
    notes[f"A{r}"].alignment = Alignment(wrap_text=True)

wb.save("sales_clean.xlsx")
print("saved sales_clean.xlsx")
print(df.groupby("region")["amount"].agg(["sum", "count", "mean"]).round(2))
