# Seymour Desk on M5 Max

**Measured December 12, 2026.** The 35B text preview now runs MLX on a
single worker. While a 1,450-token lookup ran, the longest gap between
callbacks on the web event loop fell from 1,918 ms to 11 ms. The model
still processes one request at a time. A Stop request can reach the
scheduler while an inference step runs. The worker finishes that step
and resets state before accepting the next turn. Desk also sends the first
text delta immediately and batches subsequent updates at 200 ms intervals.

## Results

M5 Max, 40 GPU cores, 128 GB, macOS 26.6.2, AC mode 2 at both ends of
each run. Python 3.12.13, MLX 0.32.2, mlx-lm 0.31.3 and the
[Eyelinux decoder](https://github.com/nickyrice04/eyelinux/tree/cbe568c3fcc184a6db834649961dbe1fd2a3e990/benchmarks/eyelinux/qwen4)
with Qwen4-35B-A3B oQ8e, SSD-backed n-grams, greedy decoding and
no drafting. Medians of three trials. Each entry gives milliseconds
to the first decoded text at the scheduler.

| Prompt | Previous | Worker, whole | Worker, split | Worker, reuse |
|---|---:|---:|---:|---:|
| Sum, 233 tokens | 312 | 317 | 329 | 347 |
| Copy, 228 tokens | 300 | 311 | 331 | 53 |
| Sequence, 234 tokens | 308 | 318 | 337 | 59 |
| Lookup, 1,450 tokens | 1,918 | 2,060 | 2,011 | 1,771 |

The first request in each reuse group pays for building the 207-token
instruction snapshot. The next three requests have different questions.
On the short copy task, time through completion fell from 361 to 84 ms
with the split held fixed. On the long lookup, whole-prompt first text
took 142 ms longer with the worker. The main default gain there is that
the event loop stayed responsive. A 5 ms timer measured each trial's
largest gap, including the beginning and end of the trial.

For the 64-token sequence the median rate after the first text was
62.1 tokens/s previously and 68.3 with the worker, counting 63 tokens
through completion. The worker removes the previous 1 ms wait after
each generated token. Separate process runs and thermal drift limit
comparisons of small differences.

All 48 timed answers matched their corresponding previous text hashes
and token counts. The sum, copy and lookup yielded `42`, `indigo` and
`323`. The sequence stops at the token cap. Different prefill partitions
can change other replies, so instruction reuse requires an explicit opt-in.
These numbers exclude model loading, browser rendering, HTTP and memory
retrieval. Native Linux performance remains unmeasured.

## Reproduce

Use the [trusted decoder and checkpoint](../omarchy/README.md#local-qwen4-35b-preview-on-macos)
with other model processes closed. The benchmark uses Seymour's scheduler,
the default persona and four synthetic prompts. It makes no API calls and
prints JSON Lines with timing, generated counts and answer hashes.

```sh
caffeinate -i .venv/bin/python -I -B scripts/bench_desk_qwen4.py \
  --decoder "$REPO/benchmarks/eyelinux/qwen4" --model "$MODEL" --compare
```

One whole-prompt group warms the model before timing. Each round rotates
the three modes. Split recomputes the same boundary on every turn. Reuse
starts fresh for each group. The earlier control ran first in its own
process using the same benchmark with the
[previous adapter](https://github.com/nickyrice04/local-llm-harness/blob/c4a9ec9af904c77ad7ac4f5b21b06b79d0cf12b9/scripts/check_desk_qwen4.py) from commit
`c4a9ec9` and no `--compare`. Compare output hashes and token counts
before interpreting timing differences.
