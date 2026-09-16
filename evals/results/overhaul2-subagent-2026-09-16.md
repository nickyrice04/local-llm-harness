# Overhaul 2 — subagent report (2026-09-16)

Third full run of the four tasks through Seymour at :8765, graded from disk (`evals/results/overhaul2-tasks/<task>/`:
outputs, `_run-record.json`, `_trace.json`, `_final_as_seen.md`, `_evidence/`). UI reviewed live at 1024x768 and 375x812.
Rubric (verbatim): 10 = what the Claude Code harness would deliver driving this same local model; 7 = correct and clean,
visibly machine-made; 4 = content right, presentation not; 1 = broken or empty. The HARNESS is graded, not the model's prose.

| Task | Score | One line |
|---|---|---|
| xlsx | **7/10** | Correct, live-formula workbook with an exemplary reply; `###` totals and a 5,100-based chart axis nobody looked at. |
| pptx | **7/10** | A consistent 6-slide deck, notes on all six, no overflow; the two dual-axis charts contradict their own captions. |
| python | **8/10** | Working CLI + 26 passing tests, correct numbers, self-tightened tests; slow (25 thinking rounds) and one dialect repair. |
| three.js | **3/10** | Self-contained WebGL page with orbit + toggle, but the sphere is visibly shattered and the person got a one-sentence reply after a 30-minute verifier loop. |

## Recorded run facts (identical for every row unless noted)

Model `Qwen3.8-Flash-Next-4bit` (mlx-community); engine "mlx-vlm 0.7.1 · n-gram table on SSD" at http://127.0.0.1:8082,
`ple_offload` true (29.8 GB table on SSD); quant mixed affine — 258 modules 4-bit g32, 192 modules 8-bit g64
(`Models/Qwen3.8-Flash-Next-4bit/config.json`); effort medium (thinking ON, unbounded on mlx-vlm — low/medium/xhigh are one
level, NOTES.md); permission workspace_write; mode standard; sampling temp 0.7 / top_p 0.8 / top_k 20 / min_p 0 /
repeat 1.0 / max_tokens 8192 / history 24000; M5 Max 128 GB on AC. Cache hit is 0% on every run (ROADMAP #9), so each
round re-prefills the whole context and TTFT includes that plus any thinking.

| Task | Status | s | Calls | Rounds | tok/s | TTFT s | Uncached in | Out | Reasoning chars | Notes/repairs |
|---|---|---|---|---|---|---|---|---|---|---|
| xlsx | done | 721.3 | 21 | 24 | 35.8 | 12.81 | 306,239 | 15,696 | 28,640 (5 rounds) | budget-spent-thinking, intent nudge, 1 approval; 0 repairs |
| pptx | done | 866.2 | 27 | 29 | 36.3 | 14.58 | 373,761 | 17,440 | 29,488 (7 rounds) | budget-spent-thinking, 1 approval; 0 repairs |
| python | done | 942.4 | 23 | 25 | 36.5 | 26.91 | 305,347 | 23,879 | 52,748 (all 25 rounds) | 1 approval; 1 repair (`<tool_call><parameter=write_file></invoke>`) |
| three.js | timeout | 1800.4 | 35 | 37 | 35.9 | 18.05 | 702,401 | 25,646 | 26,767 (1 round) | budget-spent-thinking, 1 approval, stopped by driver; 0 repairs |

## Per-task findings

### xlsx — 7/10
- Delivered `sales_clean.xlsx` (data / summary / notes) plus `build_clean.py`. 36 live `SUMIF/COUNTIF/SUMIFS` formulas
  recalculate correctly in LibreOffice: East 6,025.50, North 5,634.75, both grand totals 23,090.25 (`_evidence/summary.json`
  `recalculated_values`). `sheet-01.png`: ISO dates, `#,##0.00` amounts, tinted header, helper `month` column.
- Reply (`_final_as_seen.md`): the best of the four — a per-fix row-count table, the workbook layout, the verification
  actually run, and a flagged judgment call (dropped blank-amount rows instead of zero-filling).
- Visual misses in `sheet-02.png`: both **Total** cells render as `###` (only column A was widened, build_clean.py:196);
  the region bar chart's y-axis starts at 5,100 so East vs West looks 10x apart; the chart runs off the printed page.
- Harness: 21 calls, `verify_file` twice (recalc PASS), recovered from one capped-thinking round and one intent nudge.
- Claude Code would have rendered the summary sheet and looked, then set column widths and `y_axis.scaling.min = 0`
  before saying "verified"; here `verify_file` only recalculated.

### pptx — 7/10
- Delivered `board_update.pptx` + `make_deck.py` + three matplotlib PNGs. `contact.png`: dark title slide, one palette
  (#1F2937 / #FAFAF7 / #0E7C86), 32/18/12 pt hierarchy, blank layouts, notes on all 6 (138–298 chars), 0 overflow,
  0 empty placeholders; slide 2 is a native column chart from `quarterly.csv`; slides 3–5 are pictures.
- `slide-03.png`: the x-axis caption reads "Customers (hundreds) — right axis" while the right axis is "Net margin %"
  and the customers line has no scale at all; slide 4 repeats it with "Revenue $M". A board reader would stumble.
- The stored reply (`_final_as_seen.md`) contains no raw call; it shows two interstitial lines ("I'll start by reading the
  two source files.", "My first edit accidentally pasted the title-slide block…") before the summary. That is honest
  process prose and Claude Code shows the same kind of line before its own calls; keep it, but the summary should lead.
- The reply says "I could not eyeball the PNGs — this model has no vision" although the trace shows a `read_image`
  call on a VLM engine; the harness rendered every slide and nobody looked at them.
- Harness: 27 calls, `verify_file` twice, found and fixed a title overflow itself, recovered from one capped-thinking round.
- Claude Code would have opened the rendered slides, caught the mislabelled dual-axis charts, and led with the result.

### python — 8/10
- Delivered `stats.py` (stdlib only: argparse/csv/statistics, dataclass `ColumnStats`, `parse_number`, `read_csv`,
  `summarize`, `format_table`, `main`, exit codes 0/1/2) and `test_stats.py` with 26 tests. `pytest` exit 0,
  "26 passed in 0.19s"; CLI on the generated sample prints mean 25/45, median 25/45, sample stdev 12.9099 =
  `expected_for_sample.stdev_sample`.
- The model re-read its own tests, called two of them sloppy and tightened them before declaring done — the kind of
  self-check the rubric wants.
- Reply: two blank lines and progress prose ("Writing `stats.py`…", "Tests pass on the first run, but…") before the
  bold result; the pytest tail is summarised, not quoted.
- Harness: 23 calls, 1 repair of a malformed call, thinking on for all 25 rounds (52,748 reasoning chars, no cap hit)
  which is why this small task took 15.7 min and TTFT averaged 26.9 s.
- Claude Code would have finished in a handful of rounds, quoted the pytest line once, and shown one clean summary.

### three.js — 3/10
- Delivered `planet.html` (11,976 bytes, one inline script, zero network URLs, raw WebGL with a hand-written matrix
  library, `<meta viewport>`, HUD, `#toggle` button + `D` key, pointer drag + wheel zoom). Playwright: no page errors,
  no horizontal scroll at 1440/1024/375, the toggle flips Night ↔ Day at every width.
- `load-1024x768.png` / `load-375x812.png`: the sphere renders but its silhouette is a sawtooth and the continents are
  shattered shards — an index/winding error in the generated mesh, not a texture. `toggled-*.png`: the lighting does
  change (a cyan day-lit crescent with a jagged terminator), so the toggle is real; `load-1440x900.png` shows an empty
  canvas and `toggled-1440x900.png` is white with a broken-image glyph (the probe's CONTEXT_LOST) — 1440 is unverified.
- The stored reply is one sentence ("I'll start by checking the workspace…"): the run hit the 1800 s driver timeout
  mid-`check_page`, so the person never received a summary, a file link or a caveat.
- Harness: 35 calls of which 23 `check_page` probes, every one answering "the page never reported within the window"
  although the page loads and runs in Playwright — the verifier, not the model, held the run in a loop for 424 s of tool
  time and 702K prompt tokens. 0 repairs (the third-dialect fix held). This is a verifier defect (under diagnosis).
- Claude Code would have opened the page once, seen the torn sphere in a screenshot, fixed the index buffer, and
  stopped after one green check; with a probe that never returns it would have said so and shipped with a caveat.

## Harness recoveries and defects seen in the traces

- Recoveries that worked: "budget spent thinking — 8,192 tokens, nothing visible — retrying with thinking off" fired
  once in xlsx, pptx and three.js (ROADMAP #11: medium effort on mlx-vlm is unbounded thinking, one wasted round each);
  the intent nudge in xlsx ("the reply announced work without a tool call") produced a call; the python dialect slip
  was repaired in one round; every approval request was granted by the driver and logged as NOTE rows.
- Cost that is known, not new: 0% cache hit on all 36+ rounds per task (ROADMAP #9); full re-prefill each round is
  what makes TTFT 12–27 s and pushes 15-minute wall clocks for small tasks.
- Defects: (1) `check_page` reports "never reported within the window" for a page that runs — 23 consecutive false
  negatives ended the three.js run without a reply; (2) the timeout path stores only the first visible sentence as the
  reply — a cancelled run should still surface the last file written and the last verifier line; (3) `verify_file`
  PASS on xlsx/pptx is a recalc/geometry check, never a look at the render, so `###` cells, a 5,100 baseline and
  mislabelled axes all pass; (4) the model says it has no vision while `read_image` exists on a VLM engine — the tool
  description or the skill prompt should say what it can do with the rendered PNGs.
- Run history (for honesty): run 1 (`overhaul2-tasks-before-fix/`) ended two tasks after one round with zero tools and
  effort silently off — five harness defects fixed (NOTES.md 2026-09-16); run 2 (`overhaul2-tasks-run2/`) lost the pptx
  deck to a cap-truncated call after 26k chars of thinking — fixed (calls after prose are buffered as calls; thinking
  off after a cap cut); run 3's first three.js attempt (`overhaul2-tasks-run3-threejs-failed/`) died on a third
  dialect collision (`<function=tool_call>` around JSON) — fixed, and the re-run above produced 0 repairs. Grades are
  for the re-run outputs only.

## UI critique (folded from `overhaul2-ui-review-draft.md`)

Reviewed against dsh screenshots 01–09 while the eval runs were executing (no model traffic). Every number on the strip,
the three popovers, the ring and the message bar traced to `GET /api/sessions/fb7dfc02…/stats`.

| dsh | Seymour | Verdict | Evidence |
|---|---|---|---|
| 01 composer | mode FIRST, workspace SECOND, 📎, 🛡, model+effort, ring, ↑ (no `+`) | matches | titles explain each control; ■ Stop was also rendered on every session (fix 1) |
| 02 mode menu | six rows, ✓ on current, "Needs no workspace." on Standard Chat/Research | matches | no-workspace reason is a line under the composer (chat.ts:471), not seen rendered |
| 03 `@` menu | "Files & folders", Tab enters, Left goes up, Enter inserts, 💬 session rows | matches | Enter/Escape verified by dispatched KeyboardEvents (synthetic Return never reached the page) |
| 04 session view | copy · 👍 · 👎 · branch · usage 107K tok · ran for 3m48s · 03:47 AM; 🔒 pickers | matches | mode lock explains itself; workspace lock only showed the path (fix 7) |
| 05 Session statistics | LLM 3m44s / Tool 4.0s / TTFT 8.6s / 35.9 tok/s / Model | matches | = llm_s 224.11, tool_s 3.97, ttft_s 8.62, tps 35.9 |
| 06 Token usage | 106,929 / 0% / 102,598 / 0 / 4,331 + "12 round(s)" | matches | = tokens.* and measured_rounds |
| 07 Files panel | right code pane | partial → fixed | label stale ("seymour-guide" in the pptx session), tree hidden behind a placeholder, 12px overflow at 1024 (fix 3) |
| 08 Trajectory | Duration/Turns/Calls, Input/Model/Tools lanes, 53 typed rows, search, export | matches (richer) | lanes 1/12/8 segments, "228.1s across 1 run(s)"; clean at 375px |
| 09 context ring | 4% · ~11K / 250K · System ~4.0K (est.) · Tools ~2.9K · Messages ~4.1K | matches (honest) | = context.{used, window, system with system_measured=false, tools, messages} |

Dark contrast: body ≈ 15:1, `.muted` ≈ 5.8:1 (AA). Focus order in `main` is sensible; `/` and `@` keep focus in the textarea.

Fixes 1–7 — **applied today**: (1) `.send-btn[hidden]` rule so Stop/Send are exclusive; (2) phone layout with the code
pane open (one-row nav, 58% chat share); (3) Files tab label refresh + tree by default; (4) ARIA labels/roles on
pickers, menus, icon buttons; (5) `@` menu "Sessions" group with a cap, no "← up a level" at the root; (6) model-name
truncation and strip wrapping; (7) locked-workspace reason. Fixes 8–12 — **ROADMAP #12**: (8) mobile nav height (partly
covered by the one-row nav), (9) sidebar session search/grouping (150+ rows, duplicate titles), (10) session id in the
URL, (11) live prefers-color-scheme change not applied (theme.ts:140), (12) new session inherits the last mode (Creator)
instead of Standard. Not verified: native Return/Backspace, the no-workspace disabled state, light theme, /help and
feedback/branch clicks, live-run surfaces (approval card, streaming, Stop).

## What to fix next, ranked

1. `check_page` false negatives (three.js: 23 probes, no reply) — make the probe's "reported" handshake tolerant of
   pages that never postMessage, cap consecutive identical verifier verdicts at 2, and surface the last written file
   plus a caveat when the driver cancels.
2. Make `verify_file` look: for xlsx/pptx/html the harness already renders PNGs — pass them through `read_image` with a
   checklist (`###` cells, axis baselines, axis/legend label agreement, torn geometry) instead of a recalc/geometry PASS.
3. Thinking budget (ROADMAP #11): bound the first round (or start with thinking off and enable on demand) — one 8,192-token
   round is burned per task, and python thought for all 25 rounds.
4. Prompt cache (ROADMAP #9): 0% hit is the dominant cost — 702K uncached prompt tokens on three.js alone.
5. Reply shape: lead with the result, keep the interstitial lines but collapse them under the summary; quote the one
   verifier line (pytest tail, recalc PASS) verbatim.
6. Tell the model what it can see: the `read_image` tool description should say the engine is a VLM and that rendered
   slide/sheet PNGs exist in `.seymour/artifacts/render/`.
7. UI ROADMAP #12 items 8–12 above, in that order (sidebar search first — the list is already unusable at 150 rows).
