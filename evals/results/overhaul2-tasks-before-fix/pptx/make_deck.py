"""Build board_update.pptx — Northwind Analytics H1 2026 board update."""
import pandas as pd
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

INK = RGBColor(0x1F, 0x29, 0x37)
BG = RGBColor(0xFA, 0xFA, 0xF7)
ACCENT = RGBColor(0x0E, 0x7C, 0x86)
MUTED = RGBColor(0x6B, 0x72, 0x80)
TITLE_PT, BODY_PT, CAPTION_PT = 32, 18, 12
W, H, M = 13.333, 7.5, 0.6

df = pd.read_csv("quarterly.csv")
rev = df["revenue_musd"].tolist()
ni = df["net_income_musd"].tolist()
cust = df["customers"].tolist()
quarters = df["quarter"].tolist()

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
BLANK = prs.slide_layouts[6]


def new_slide(title):
    slide = prs.slides.add_slide(BLANK)
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = BG
    box = slide.shapes.add_textbox(Inches(M), Inches(0.4), Inches(W - 2 * M), Inches(0.9))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(TITLE_PT)
    p.font.bold = True
    p.font.color.rgb = INK
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(M), Inches(1.35), Inches(1.2), Inches(0.06))
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT
    bar.line.fill.background()
    bar.shadow.inherit = False
    return slide


def bullets(slide, items, left=M, top=1.6, width=W - 2 * M, height=5.2):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = "•  " + item
        p.font.size = Pt(BODY_PT)
        p.font.color.rgb = INK
        p.space_after = Pt(10)
    return box


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def chart_data(cats, name, values):
    data = CategoryChartData()
    data.categories = cats
    data.add_series(name, values)
    return data


# ---- Slide 1: title ----
s = prs.slides.add_slide(BLANK)
s.background.fill.solid()
s.background.fill.fore_color.rgb = INK
t = s.shapes.add_textbox(Inches(M), Inches(2.5), Inches(W - 2 * M), Inches(1.4)).text_frame
t.word_wrap = True
t.text = "H1 2026 Board Update"
t.paragraphs[0].font.size = Pt(44)
t.paragraphs[0].font.bold = True
t.paragraphs[0].font.color.rgb = BG
sub = s.shapes.add_textbox(Inches(M), Inches(4.0), Inches(W - 2 * M), Inches(0.8)).text_frame
sub.word_wrap = True
sub.text = "Northwind Analytics — six quarters of growth, and the plan for H2"
sub.paragraphs[0].font.size = Pt(20)
sub.paragraphs[0].font.color.rgb = RGBColor(0xC9, 0xD1, 0xD9)
notes(s, "Welcome and purpose: this is the six-quarter growth story, margins, the customer trend, "
         "an honest look at the Q1 dip, and what we plan for H2 2026. Keep questions for the end.")

# ---- Slide 2: revenue chart ----
s = new_slide("Revenue grew 72% in six quarters")
chart = s.shapes.add_chart(
    XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(M), Inches(1.6), Inches(8.0), Inches(5.2),
    chart_data(quarters, "Revenue ($M)", [round(v, 1) for v in rev])).chart
chart.has_legend = False
chart.chart_title.has_text_frame = False
ser = chart.plots[0].series[0]
ser.format.fill.solid()
ser.format.fill.fore_color.rgb = ACCENT
chart.category_axis.tick_labels.font.size = Pt(CAPTION_PT)
chart.value_axis.tick_labels.font.size = Pt(CAPTION_PT)
bullets(s, [
    "H1 2026 revenue: $39.2M vs $26.3M a year ago",
    "Enterprise upsell drove the climb",
    "Self-serve tier (Q4 2025) added volume",
    "Q1 2026 dip: seasonal renewals, not churn",
], left=9.0, top=1.8, width=3.7, height=4.8)
notes(s, "Lead with the trajectory: every quarter since Q1 2025 is up except the seasonal Q1 2026 dip. "
         "H1 2026 revenue of $39.2M is 49% ahead of H1 2025. The self-serve tier launched in Q4 2025 "
         "and enterprise upsell remain the two engines.")

# ---- Slide 3: margins ----
s = new_slide("Margins held through the dip")
chart = s.shapes.add_chart(
    XL_CHART_TYPE.LINE_MARKERS, Inches(M), Inches(1.6), Inches(8.0), Inches(5.2),
    chart_data(quarters, "Net income ($M)", [round(v, 1) for v in ni])).chart
chart.has_legend = False
chart.chart_title.has_text_frame = False
ser = chart.plots[0].series[0]
ser.format.line.color.rgb = ACCENT
ser.format.line.width = Pt(2.25)
chart.category_axis.tick_labels.font.size = Pt(CAPTION_PT)
chart.value_axis.tick_labels.font.size = Pt(CAPTION_PT)
bullets(s, [
    "Net margin: 25% (Q1 2025) to 35.7% (Q2 2026)",
    "Opex grew slower than revenue all six quarters",
    "Q1 2026 net income dipped to $5.5M",
    "Renewal timing, not lost customers",
], left=9.0, top=1.8, width=3.7, height=4.8)
notes(s, "Profitability improved even in the soft quarter: net income hit $7.6M in Q2 2026, our best "
         "quarter ever. Opex stayed between 33% and 34% of revenue throughout — we scaled without "
         "letting costs outrun growth.")

# ---- Slide 4: customers ----
s = new_slide("Customers grew every single quarter")
chart = s.shapes.add_chart(
    XL_CHART_TYPE.LINE_MARKERS, Inches(M), Inches(1.6), Inches(8.0), Inches(5.2),
    chart_data(quarters, "Customers", [int(v) for v in cust])).chart
chart.has_legend = False
chart.chart_title.has_text_frame = False
ser = chart.plots[0].series[0]
ser.format.line.color.rgb = ACCENT
ser.format.line.width = Pt(2.25)
chart.category_axis.tick_labels.font.size = Pt(CAPTION_PT)
chart.value_axis.tick_labels.font.size = Pt(CAPTION_PT)
bullets(s, [
    "1,180 to 2,060 customers — up 75%",
    "Growth in all six quarters, dip quarters too",
    "Q1 2026: +145 customers despite lower revenue",
    "Breadth is widening, not concentrating",
], left=9.0, top=1.8, width=3.7, height=4.8)
notes(s, "The key proof against the churn worry: customers rose in both dip quarters, including "
         "+145 in Q1 2026. The dip is renewal timing on existing accounts, not accounts leaving. "
         "Revenue per customer also rose, so the base is broadening and deepening.")

# ---- Slide 5: behind the dip ----
s = new_slide("What is behind the Q1 dip")
bullets(s, [
    "Seasonal renewals: contracts land in Q2, not Q1",
    "Self-serve tier skews to quarterly billing",
    "Enterprise upsell reaccelerated in Q2 2026",
    "Customers and net margin both still rose",
    "H1 close: $39.2M revenue, $13.1M net income",
], top=1.6, height=5.2)
notes(s, "Be direct: Q1 2026 revenue fell to $17.9M and net income to $5.5M, but customers grew "
         "and margin stayed above 30%. The cause is calendar timing of renewals plus the self-serve "
         "tier's quarterly billing. Q2 2026 revenue of $21.3M confirms the pattern.")

# ---- Slide 6: H2 plans ----
s = new_slide("The plan for H2 2026")
bullets(s, [
    "Two sales-engineering hires to back the upsell engine",
    "Pricing review: capture value from self-serve",
    "EU data-residency launch opens the enterprise EU market",
    "Guardrail: hold net margin above 30%",
], top=1.6, height=5.2)
notes(s, "Three asks framed as one story: capacity (two SE hires), price (the pricing review), and "
         "geography (EU data residency). Each targets the same goal — repeatable growth with margin "
         "intact. Close by inviting board questions on hiring timing and EU launch risk.")

prs.save("board_update.pptx")
print("saved board_update.pptx with", len(prs.slides), "slides")
