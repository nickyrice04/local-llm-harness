# Overhaul 2 — the Part 15 evaluation suite

Four local-model tasks (xlsx, pptx, three.js HTML, Python) driven through
Seymour's own HTTP API, graded by the one evaluation subagent against the
brief's anchored rubric (`../overhaul2-subagent.md`). Everything here is
reproducible from the repo:

- `prompts/<task>.txt` — the exact message each task sends.
- `drive.py` — one task through `POST /api/chat` (SSE): approves write
  gates, answers questions, records the run facts (`_run-record.json`,
  `_trace.json`, `_frames.json`, `_final.md`) beside the outputs in
  `evals/results/overhaul2-tasks/<task>/`. Mode standard, permission
  workspace_write, effort medium — never Full Access.
- `run_all.sh` — the four tasks in sequence (one model, one run at a
  time, so the measurements are of an uncontended engine).
- `evidence.py` — deterministic evidence for the grader: openpyxl and
  python-pptx facts, LibreOffice recalculation and rendering
  (`evals/render`), Playwright screenshots of the page at three viewports
  before and after the toggle (`shoot.py`), pytest and a CLI run with a
  known answer.
- `shoot.py` — the three.js page's screenshots + canvas-change probe.

Inputs the tasks need (`sales_export.csv`, `quarterly.csv`, `brief.txt`)
live in the task folders; the first run's pre-fix records are kept under
`evals/results/overhaul2-tasks-before-fix/` as evidence of the three
harness defects they exposed (NOTES.md, 2026-09-16).
