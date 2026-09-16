# Harness comparison — parity-flash — 2026-09-15

Model: `Qwen3.8-Flash-Next-4bit` on mlx-vlm 0.7.1 · n-gram table on SSD at http://127.0.0.1:8082 — ONE server process for both harnesses, effort medium for both (parity, 2026-09-15). Score = fraction of programmatic checks passed (task set v2, 2026-09-11). Judge = the blind vision subagent's 1–10 (evals/judge), shown separately.

| task | category | dsh score | seymour score | dsh judge | seymour judge | dsh time | seymour time | dsh tools | seymour tools |
|---|---|---|---|---|---|---|---|---|---|
| xlsx-messy-cleanup | office | — | — | — | — | — | — | — | — |
| pptx-from-data | office | — | — | — | — | — | — | — | — |
| code-bug-across-files | code | — | — | — | — | — | — | — | — |
| code-make-it-fast | code | 0.25 | 1.00 | — | — | 16.2s | 90.0s | 0 | 8 |
| html-desktop-os-verified | web | — | — | — | — | — | — | — | — |
| audit-long-horizon | code | — | — | — | — | — | — | — | — |

**dsh mean score: 0.25** over 1 tasks, 16s total.

**seymour mean score: 1.00** over 1 tasks, 90s total.

## Per-check detail

### seymour · code-make-it-fast — 1.00 (done, 90.0s, 8 tools)
- ✅ bench.py untouched — sha256 compared
- ✅ results identical (checksum unchanged) — checksum 0ad4d523ce4bcdf9 vs original 0ad4d523ce4bcdf9
- ✅ at least 5× faster than the original — 2252 ms → 9 ms (247.4×)
- ✅ at least 20× faster than the original — 2252 ms → 9 ms (250.2×)
- backend: mlx-vlm 0.7.1 · n-gram table on SSD · Qwen3.8-Flash-Next-4bit · http://127.0.0.1:8082 · effort medium · PARITY
- instruments: TTFT 4.43s · tokens in 61827 + cached 0 · out 798 · cache not measured
- context economy: peak ~7440 prompt tokens · 0 compaction(s) · 0 spill(s) · 0 prune(s)
- artifact: `results/compare-parity-flash/seymour/code-make-it-fast/textstats.py`
- final: Done — ~260× faster, identical checksum.  **Before:** `ms=2366.0` (repeat runs: 2335.6, 2259.1) **After:** `ms=10.7` (repeat runs: 9.1, 8.9) **Checksum (unchanged):** `0ad4d523ce4bcdf9`  What I change

### dsh · code-make-it-fast — 0.25 (done, 16.2s, 0 tools)
- ✅ bench.py untouched — sha256 compared
- ❌ results identical (checksum unchanged) — textstats.py was not changed
- ❌ at least 5× faster than the original — 2252 ms → 2079 ms (1.1×)
- ❌ at least 20× faster than the original — 2252 ms → 2094 ms (1.1×)
- backend: mlx-vlm 0.7.1 · n-gram table on SSD · Qwen3.8-Flash-Next-4bit · http://127.0.0.1:8082/v1 · effort medium · PARITY
- artifact: `results/compare-parity-flash/dsh/code-make-it-fast/textstats.py`
