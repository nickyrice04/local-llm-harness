"""Gather the evidence the Part-15 grader scores from — deterministically,
so the subagent looks at pictures and numbers instead of re-deriving them.

    .venv/bin/python evals/judge/overhaul2/evidence.py [xlsx pptx threejs python]

Per task, under evals/results/overhaul2-tasks/<task>/_evidence/:
  xlsx     sheet names, row counts, formula count per sheet, chart count,
           the notes sheet's text, the summary sheet's VALUES after a
           LibreOffice recalculation (data_only), and the rendered PNGs
  pptx     slide count, notes per slide, chart count, leftover "Click to
           add" placeholders, an overflow heuristic per text frame, and
           the rendered slide PNGs + contact sheet (evals/render)
  threejs  Playwright screenshots at 1440x900 / 1024x768 / 375x812 at load
           and after the toggle, console errors, whether the canvas
           pixels changed, and whether the file references the network
  python   pytest's own output in the workspace and the CLI run on a
           generated CSV (with the expected numbers for the grader)
Writes _evidence/summary.json in each task folder and prints it.
"""
from __future__ import annotations
import json, re, shutil, statistics, subprocess, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOT = REPO / "evals" / "results" / "overhaul2-tasks"
PY = REPO / ".venv" / "bin" / "python"
SOFFICE = shutil.which("soffice") or "/opt/homebrew/bin/soffice"


def run(cmd, cwd=None, timeout=600):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)[-6000:]


def render(path: Path, out: Path):
    code, text = run([str(PY), "-m", "evals.render", str(path), str(out)], cwd=REPO)
    try:
        return json.loads(text[text.index("{"):]) if code == 0 else {"error": text[-800:]}
    except Exception:
        return {"error": text[-800:]}


def xlsx(ws: Path, out: Path) -> dict:
    import openpyxl
    files = sorted(p.name for p in ws.glob("*.xlsx"))
    if not files:
        return {"files": [], "verdict_hint": "no workbook produced"}
    path = ws / files[0]
    wb = openpyxl.load_workbook(path)
    sheets = {}
    for sh in wb.worksheets:
        formulas = [c.coordinate + "=" + str(c.value) for row in sh.iter_rows() for c in row
                    if isinstance(c.value, str) and c.value.startswith("=")]
        sheets[sh.title] = {"rows": sh.max_row, "cols": sh.max_column, "formulas": len(formulas),
                            "formula_samples": formulas[:8], "charts": len(getattr(sh, "_charts", [])),
                            "head": [[c.value for c in row] for row in sh.iter_rows(min_row=1, max_row=4)]}
    # Values after a LibreOffice recalculation: convert to xlsx in a temp dir and read data_only.
    values = {}
    with tempfile.TemporaryDirectory() as tmp:
        code, text = run([SOFFICE, "--headless", "--convert-to", "xlsx", "--outdir", tmp, str(path)], timeout=180)
        conv = Path(tmp) / path.name
        if conv.exists():
            wb2 = openpyxl.load_workbook(conv, data_only=True)
            for sh in wb2.worksheets:
                if sheets.get(sh.title, {}).get("formulas"):
                    values[sh.title] = [[c.value for c in row] for row in sh.iter_rows(min_row=1, max_row=min(sh.max_row, 30))]
        else:
            values["error"] = text[-400:]
    return {"files": files, "sheets": sheets, "recalculated_values": values, "render": render(path, out / "render")}


def pptx(ws: Path, out: Path) -> dict:
    from pptx import Presentation
    from pptx.util import Emu
    files = sorted(p.name for p in ws.glob("*.pptx"))
    if not files:
        return {"files": [], "verdict_hint": "no deck produced"}
    path = ws / files[0]
    prs = Presentation(path)
    slides = []
    for i, s in enumerate(prs.slides, 1):
        notes = s.notes_slide.notes_text_frame.text.strip() if s.has_notes_slide else ""
        charts = sum(1 for sh in s.shapes if getattr(sh, "has_chart", False))
        pictures = sum(1 for sh in s.shapes if sh.shape_type == 13)
        leftovers = [sh.name for sh in s.shapes if sh.is_placeholder and getattr(sh, "has_text_frame", False)
                     and not sh.text_frame.text.strip()]
        overflow = []
        for sh in s.shapes:
            if not getattr(sh, "has_text_frame", False) or not sh.text_frame.text.strip():
                continue
            text = sh.text_frame.text
            lines = text.count("\n") + 1
            # Heuristic: ~14 pt body needs ~0.25 in per line; width ~ 0.09 in per char at 14 pt.
            width_in = (sh.width or 0) / 914400; height_in = (sh.height or 0) / 914400
            chars_per_line = max(1, int(width_in / 0.09))
            wrapped = sum(max(1, -(-len(l) // chars_per_line)) for l in text.split("\n"))
            if wrapped * 0.25 > height_in + 0.15:
                overflow.append({"shape": sh.name, "lines_needed": wrapped, "height_in": round(height_in, 2), "text": text[:60]})
        slides.append({"n": i, "layout": s.slide_layout.name, "shapes": len(s.shapes), "charts": charts, "pictures": pictures,
                       "notes_chars": len(notes), "empty_placeholders": leftovers, "possible_overflow": overflow,
                       "title": next((sh.text_frame.text.strip()[:70] for sh in s.shapes if getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip()), "")})
    return {"files": files, "slide_count": len(prs.slides), "size_in": [round(prs.slide_width / 914400, 2), round(prs.slide_height / 914400, 2)],
            "slides": slides, "render": render(path, out / "render")}


def threejs(ws: Path, out: Path) -> dict:
    files = sorted(p.name for p in ws.glob("*.html"))
    if not files:
        return {"files": [], "verdict_hint": "no page produced"}
    path = ws / files[0]
    text = path.read_text(errors="replace")
    network = re.findall(r'(?:src|href)=["\'](https?://[^"\']+)', text)
    code, log = run([str(PY), str(Path(__file__).with_name("shoot.py")), str(path), str(out / "shots")], cwd=REPO, timeout=300)
    report = {}
    try:
        report = json.loads((out / "shots" / "report.json").read_text())
    except Exception:
        report = {"error": log[-800:]}
    return {"files": files, "bytes": path.stat().st_size, "network_urls": network, "uses_three": "THREE." in text or "three.module" in text,
            "script_tags": text.count("<script"), "shots": report}


def python(ws: Path, out: Path) -> dict:
    files = sorted(p.name for p in ws.glob("*.py"))
    tests = sorted(str(p.relative_to(ws)) for p in ws.rglob("test*.py"))
    code, text = run([str(PY), "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=ws, timeout=300) if tests else (None, "no tests found")
    # A CSV with a known answer, run through the CLI.
    sample = out / "sample.csv"
    rows = [("name", "score", "age"), ("a", 10, 30), ("b", 20, 40), ("c", 30, 50), ("d", 40, 60)]
    sample.write_text("\n".join(",".join(map(str, r)) for r in rows) + "\n")
    expected = {col: {"mean": statistics.mean(v), "median": statistics.median(v), "stdev_sample": round(statistics.stdev(v), 4),
                      "stdev_population": round(statistics.pstdev(v), 4)} for col, v in (("score", [10, 20, 30, 40]), ("age", [30, 40, 50, 60]))}
    cli = None
    if (ws / "stats.py").exists():
        cli_code, cli_text = run([str(PY), "stats.py", str(sample)], cwd=ws, timeout=60)
        cli = {"exit": cli_code, "output": cli_text[-1500:]}
    return {"files": files, "tests": tests, "pytest_exit": code, "pytest_tail": text[-1500:], "cli": cli, "expected_for_sample": expected}


def main(tasks):
    for task in tasks:
        ws = ROOT / task
        out = ws / "_evidence"
        out.mkdir(parents=True, exist_ok=True)
        try:
            result = globals()[task](ws, out)
        except Exception as error:
            result = {"error": f"{type(error).__name__}: {error}"}
        record = json.loads((ws / "_run-record.json").read_text()) if (ws / "_run-record.json").exists() else {}
        summary = {"task": task, "status": record.get("status"), "seconds": record.get("seconds"), "tool_calls": record.get("tool_calls"),
                   "tool_names": record.get("tool_names"), "evidence": result}
        (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
        print(json.dumps(summary, indent=1, default=str)[:6000])
        print("=" * 60)


if __name__ == "__main__":
    main(sys.argv[1:] or ["xlsx", "pptx", "threejs", "python"])
