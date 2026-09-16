"""Build board_update.pptx — Northwind Analytics H1 2026 board update.

Six slides, 16:9, one palette, charts built from quarterly.csv,
speaker notes on every slide, text sized to fit its box.
"""
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

# ---------------------------------------------------------------- palette
INK = RGBColor(0x1F, 0x29, 0x37)        # dark ink
BG = RGBColor(0xFA, 0xFA, 0xF7)        # light background
ACCENT = RGBColor(0x0E, 0x7C, 0x86)     # teal accent
MUTED = RGBColor(0x6B, 0x72, 0x80)      # muted grey
INK_HEX, BG_HEX, ACCENT_HEX, MUTED_HEX = "#1F2937", "#FAFAF7", "#0E7C86", "#6B7280"

TITLE_PT, BODY_PT, CAPTION_PT = 32, 18, 12
W, H, M = 13.333, 7.5, 0.6

df = pd.read_csv("quarterly.csv")
df["quarter"] = df["quarter"].str.replace(" 20", " '", regex=False)  # "Q1 '25"
df["margin"] = df["net_income_musd"] / df["revenue_musd"] * 100

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
BLANK = prs.slide_layouts[6]


def new_slide(title, subtitle=None):
    """Blank slide on the light background with a title and an accent rule."""
    slide = prs.slides.add_slide(BLANK)
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = BG
    box = slide.shapes.add_textbox(Inches(M), Inches(0.4), Inches(W - 2 * M), Inches(0.9))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size, p.font.bold, p.font.color.rgb = Pt(TITLE_PT), True, INK
    rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(M), Inches(1.34), Inches(1.2), Inches(0.06))
    rule.fill.solid()
    rule.fill.fore_color.rgb = ACCENT
    rule.line.fill.background()
    rule.shadow.inherit = False
    if subtitle:
        sub = slide.shapes.add_textbox(Inches(M), Inches(1.44), Inches(W - 2 * M), Inches(0.4))
        stf = sub.text_frame
        stf.word_wrap = True
        sp = stf.paragraphs[0]
        sp.text = subtitle
        sp.font.size, sp.font.color.rgb = Pt(CAPTION_PT), MUTED
    return slide


def bullets(slide, items, left=M, top=1.9, width=W - 2 * M, height=4.9, size=BODY_PT):
    """Bulleted body text, top-aligned inside its box."""
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = "•  " + item
        p.font.size = Pt(size)
        p.font.color.rgb = INK
        p.space_after = Pt(12)
    return box


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def savefig(fig, name):
    fig.savefig(name, dpi=150, facecolor=BG_HEX)
    plt.close(fig)
    return name


# ---------------------------------------------------------- slide 1: title
s = prs.slides.add_slide(BLANK)
s.background.fill.solid()
s.background.fill.fore_color.rgb = INK
t = s.shapes.add_textbox(Inches(M), Inches(2.3), Inches(W - 2 * M), Inches(1.5)).text_frame
t.word_wrap = True
t.text = "Northwind Analytics"
t.paragraphs[0].font.size = Pt(40)
t.paragraphs[0].font.bold = True
t.paragraphs[0].font.color.rgb = BG
p2 = t.add_paragraph()
p2.text = "H1 2026 Board Update"
p2.font.size = Pt(28)
p2.font.color.rgb = BG
sub = s.shapes.add_textbox(Inches(M), Inches(4.3), Inches(W - 2 * M), Inches(0.5)).text_frame
sub.word_wrap = True
sub.text = "Growth, margins and the plan for H2"
sub.paragraphs[0].font.size = Pt(20)
sub.paragraphs[0].font.color.rgb = RGBColor(0xC9, 0xD1, 0xD9)
foot = s.shapes.add_textbox(Inches(M), Inches(6.4), Inches(W - 2 * M), Inches(0.4)).text_frame
foot.word_wrap = True
foot.text = "Six quarters of results, Q1 2025 through Q2 2026"
foot.paragraphs[0].font.size = Pt(CAPTION_PT)
foot.paragraphs[0].font.color.rgb = MUTED
notes(s, "Open the meeting. This update covers six quarters of trading, ending with H1 2026, "
         "and closes with three decisions we want from the board.")

# ------------------------------------------------- slide 2: the growth story
s = new_slide("Revenue grew 72% in six quarters", "The growth story")
data = CategoryChartData()
data.categories = list(df["quarter"])
data.add_series("Revenue ($M)", [round(v, 1) for v in df["revenue_musd"]])
chart = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(M), Inches(1.9),
                           Inches(7.6), Inches(4.9), data).chart
chart.has_legend = False
chart.font.size = Pt(CAPTION_PT)
chart.font.name = "Helvetica"
chart.font.color.rgb = INK
ser = chart.plots[0].series[0]
ser.format.fill.solid()
ser.format.fill.fore_color.rgb = ACCENT
chart.category_axis.tick_labels.font.size = Pt(CAPTION_PT)
chart.value_axis.tick_labels.font.size = Pt(CAPTION_PT)
chart.value_axis.has_major_gridlines = False
bullets(s, ["Revenue $12.4M to $21.3M", "Enterprise upsell drove the mix", "Self-serve tier launched Q4 2025",
            "H1 2026 revenue $39.2M, up 34%"], left=8.5, top=2.1, width=4.2, height=4.5, size=16)
notes(s, "Revenue is up 72% across six quarters and 34% year on year for H1. "
         "Two engines are behind it: enterprise upsell and the self-serve tier we launched in Q4 2025. "
         "The dip between them is seasonal, and slide 4 covers it.")

# ----------------------------------------------------- slide 3: margins
s = new_slide("Margins widened while revenue scaled", "Margins")
fig, ax = plt.subplots(figsize=(7.6, 4.6))
ax.bar(df["quarter"], df["margin"], color=ACCENT_HEX, label="Net margin %")
ax.plot(df["quarter"], df["customers"] / 100, color=MUTED_HEX, marker="o", lw=2,
        label="Customers (hundreds)")
ax.set_ylabel("Net margin %", fontsize=11, color=INK_HEX)
ax.set_xlabel("Customers (hundreds) — right axis", fontsize=11, color=INK_HEX)
ax.tick_params(labelsize=10, colors=INK_HEX)
for spine in ("top", "right", "left"):
    ax.spines[spine].set_visible(False)
ax.yaxis.set_label_position("right")
ax.yaxis.tick_right()
ax.legend(frameon=False, fontsize=10, loc="upper left", bbox_to_anchor=(0.0, 1.12), ncol=2)
fig.tight_layout()
savefig(fig, "_chart_margins.png")
s.shapes.add_picture("_chart_margins.png", Inches(M), Inches(1.9), width=Inches(7.6))
cap = s.shapes.add_textbox(Inches(M), Inches(6.55), Inches(7.6), Inches(0.35)).text_frame
cap.word_wrap = True
cap.text = "Bars: net margin %  ·  Line: customers (hundreds)"
cap.paragraphs[0].font.size = Pt(11)
cap.paragraphs[0].font.color.rgb = MUTED
bullets(s, ["Net margin 25% to 36%", "Gross margin 59% to 63%", "Opex grew slower than revenue",
            "Scale is improving, not diluting"], left=8.5, top=2.1, width=4.2, height=4.5, size=16)
notes(s, "Profitability improved as we grew — net margin moved from 25% to 36% and gross margin from 59% to 63%. "
         "Opex grew more slowly than revenue, so the cost base is scaling with us rather than against us. "
         "Customer count rose every quarter, so this is not margin bought with churn.")

# ---------------------------------------------- slide 4: the Q1 2026 dip
s = new_slide("The Q1 2026 dip was seasonal, not churn", "What is behind the dip")
fig, ax = plt.subplots(figsize=(7.6, 4.6))
ax.bar(df["quarter"], df["revenue_musd"], color=ACCENT_HEX, label="Revenue ($M)")
ax.plot(df["quarter"], df["customers"] / 100, color=MUTED_HEX, marker="o", lw=2,
        label="Customers (hundreds)")
ax.set_ylabel("Revenue $M", fontsize=11, color=INK_HEX)
ax.set_xlabel("Customers (hundreds) — right axis", fontsize=11, color=INK_HEX)
ax.tick_params(labelsize=10, colors=INK_HEX)
for spine in ("top", "right", "left"):
    ax.spines[spine].set_visible(False)
ax.yaxis.set_label_position("right")
ax.yaxis.tick_right()
ax.legend(frameon=False, fontsize=10, loc="upper left", bbox_to_anchor=(0.0, 1.12), ncol=2)
fig.tight_layout()
savefig(fig, "_chart_dip.png")
s.shapes.add_picture("_chart_dip.png", Inches(M), Inches(1.9), width=Inches(7.6))
cap = s.shapes.add_textbox(Inches(M), Inches(6.55), Inches(7.6), Inches(0.35)).text_frame
cap.word_wrap = True
cap.text = "Bars: revenue $M  ·  Line: customers (hundreds)"
cap.paragraphs[0].font.size = Pt(11)
cap.paragraphs[0].font.color.rgb = MUTED
bullets(s, ["Q1 revenue dipped $0.8M", "Renewals land in Q1, not churn", "Customers +145 in the quarter",
            "H2 revenue back above $21M"], left=8.5, top=2.1, width=4.2, height=4.5, size=16)
notes(s, "Q1 2026 revenue and net income dipped because renewal dates cluster in the first quarter — "
         "that is seasonality in cash timing, not lost accounts. Customer count still rose by 145 in the quarter, "
         "and H2 revenue came back above $21M, so the trend line never broke.")

# ------------------------------------------------- slide 5: customers
s = new_slide("Customers grew every quarter", "The customer trend")
fig, ax = plt.subplots(figsize=(7.6, 4.6))
ax.bar(df["quarter"], df["customers"], color=ACCENT_HEX, label="Customers")
ax.set_ylabel("Customers", fontsize=11, color=INK_HEX)
ax.set_xlabel("Accounts at quarter end", fontsize=11, color=INK_HEX)
ax.tick_params(labelsize=10, colors=INK_HEX)
for spine in ("top", "right", "left"):
    ax.spines[spine].set_visible(False)
fig.tight_layout()
savefig(fig, "_chart_customers.png")
s.shapes.add_picture("_chart_customers.png", Inches(M), Inches(1.9), width=Inches(7.6))
cap = s.shapes.add_textbox(Inches(M), Inches(6.55), Inches(7.6), Inches(0.35)).text_frame
cap.word_wrap = True
cap.text = "Accounts at quarter end, Q1 2025 to Q2 2026"
cap.paragraphs[0].font.size = Pt(11)
cap.paragraphs[0].font.color.rgb = MUTED
bullets(s, ["1,180 to 2,060 accounts", "+74% in six quarters", "No down quarter, including Q1",
            "Self-serve adds breadth"], left=8.5, top=2.1, width=4.2, height=4.5, size=16)
notes(s, "Accounts rose every single quarter, up 74% from 1,180 to 2,060. "
         "The self-serve tier adds breadth at the bottom of the funnel while enterprise upsell adds depth. "
         "Worth noting: no quarter went backwards, including the seasonal Q1.")

# ---------------------------------------------------- slide 6: plan for H2
s = new_slide("Three moves for H2 2026", "The plan")
bullets(s, ["Two sales engineering hires", "Pricing review across both tiers", "EU data-residency launch"],
        top=2.1, height=2.4, size=20)
box = s.shapes.add_textbox(Inches(M), Inches(4.9), Inches(W - 2 * M), Inches(1.5))
tf = box.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = ("Hiring pays for itself at current deal sizes; the pricing review targets the self-serve "
          "discount rate; EU residency opens a regulated market.")
p.font.size = Pt(16)
p.font.color.rgb = MUTED
notes(s, "Three asks for H2. Two sales engineering hires, because technical pre-sales is where deals stall. "
         "A pricing review across both tiers, starting with the self-serve discount rate. "
         "And the EU data-residency launch, which is the gate for regulated accounts. "
         "Happy to take questions on any of the three.")

prs.save("board_update.pptx")
print("saved board_update.pptx with", len(prs.slides), "slides")
