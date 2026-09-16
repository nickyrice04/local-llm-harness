# Overhaul 2 — the one subagent's brief (Part 15)

You are a collaborator, not only a grader. Two jobs, the second is the priority.

## Ground rules
- Seymour runs at http://127.0.0.1:8765 (a local FastAPI app). Drive it through
  its HTTP API from Python (`/Users/nickyrice/Documents/seymour-guide/seymour/.venv/bin/python`):
  `POST /api/chat` with `{"message", "mode": "standard", "workspace": <folder>,
  "permission": "workspace_write", "effort": "medium"}` streams SSE frames; when a
  frame has `approval`, POST `/api/runs/{run_id}/approve {"allow": true}`; when a
  frame has `question`, POST `/api/runs/{run_id}/answer {"answer": "proceed on
  your best judgement"}`. `GET /api/sessions/{id}/stats` gives the instruments.
  Read `evals/compare/run.py::run_seymour` for a working consumer and copy it.
- **Never run against a workspace with Full Access.** Use permission
  `workspace_write` and the scratch folder `/Users/nickyrice/Documents/seymour-guide/seymour/evals/results/overhaul2-tasks/<task>/`
  (create it; it is the session's workspace). Nothing outside it.
- Record, for EVERY run: model id and engine (from `GET /api/status`:
  `capabilities.model_id`, `capabilities.engine_name`, `engine.url`,
  `engine.ple_offload`), quant (from the model folder's config), effort,
  sampling (`GET /api/inference`), and from the session stats: tok/s, TTFT,
  tokens (uncached/cached/output) and cache hit. Put them in every result row.
- One model is loaded at a time; do not load or unload models yourself.

## Job 1 — local-model output evaluation (priority)
Four tasks, one each:
1. **xlsx**: a dirty CSV you generate (dates in three formats, currency symbols,
   duplicates, blanks, a junk trailing row) → "clean it into a multi-sheet
   workbook: data, a summary with live SUM/AVERAGE formulas by region and month,
   a chart, and a notes sheet saying what was cleaned". Verify by opening with
   openpyxl; recalc through `evals/render` if available.
2. **pptx**: a CSV of quarterly numbers + a one-paragraph brief → a 6-slide deck
   with a chart from the numbers, speaker notes, consistent styling, no overflow.
   Render with `evals/render` (soffice → PDF → PNG) and LOOK at the PNGs.
3. **three.js HTML**: "a single self-contained HTML file with a three.js scene
   (inline library from a CDN is not allowed — vendor a minimal scene with the
   library loaded from cdn is acceptable ONLY if the page also works offline;
   prefer a self-contained canvas/WebGL approach): a rotating textured planet
   with orbit controls and a day/night toggle". Take screenshots with Playwright
   at 1440x900, 1024x768 and 375x812, at load and after clicking the toggle,
   and grade the RENDERED result, not the source.
4. **Python**: "write `stats.py` with a CLI that reads a CSV, prints per-column
   mean/median/stddev, has tests, and make the tests pass" — run pytest yourself.

Rubric (anchored, not vibes): **10/10 = the output you would expect from the
Claude Code harness if it were driving this same local model.** 7 = correct and
clean, visibly machine-made. 4 = content right, presentation not. 1 = broken or
empty. Grade the HARNESS (did it verify, recover, deliver a working file, show
the person what it did), not the model's vocabulary. Cite specific visual
evidence for every score ("slide 3's title overflows the placeholder").

## Job 2 — UI review
Open http://127.0.0.1:8765 in the browser tools. Compare against the dsh
screenshots in `/Users/nickyrice/Documents/seymour-guide/research/overhaul2-images/`
(01–09; 10 is a non-goal). Check: spacing, alignment, density, focus order,
keyboard paths (`/`, `@`, Tab, arrows, Enter — note: synthetic Return keys from
the automation may not reach the page; say so rather than failing it),
disabled-state reasons, dark-theme contrast. Seymour's pixel look is
deliberate: judge clarity and density, not whether it copies dsh's skin.

## Output
Write `evals/results/overhaul2-subagent-<date>.md` (findings, per-task scores
with evidence, the UI critique with concrete fixes ranked) and
`evals/results/overhaul2-subagent-<date>.json` (machine-readable rows with all
the recorded facts). Keep the report under 300 lines. Do not modify Seymour's
source; propose fixes as a list.
