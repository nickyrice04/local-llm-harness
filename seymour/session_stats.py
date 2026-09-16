"""Session statistics: a pure fold over the run logs of one conversation.

dsh's `session-stats` and `token-meter` projections, re-expressed over
Seymour's append-only RunEvents (credited in ACKNOWLEDGMENTS.md). The
four instruments the status strip and the two popovers show — and the
numbers that decide between Flash-Next and the 27B — are computed HERE
from what the executor logged, never estimated in the UI:

    turns       runs of this session (one per user message)
    steps       model calls (every round, tool rounds included)
    llm_s       Σ model_result.seconds — wall time inside the model
    tool_s      Σ tool_result.seconds — wall time inside tools
    ttft_s      mean of model_result.ttft_s over rounds that recorded one
    tps         Σ generated tokens / Σ decode seconds (from first token)
    tokens      uncached input (what the engine prefilled), cached input
                (what its prompt cache reused), output; cache hit =
                cached / (cached + uncached). llama-server reports
                cache_n / prompt_n per request; mlx-vlm reports
                cached_tokens when APC is on; an engine that reports
                nothing shows "not measured", never 0 %.
    context     the LAST round's breakdown against the loaded window:
                system prompt, tool definitions, messages (estimated at
                4 chars/token, the same rule the economy uses, marked
                "estimated" unless the profile counted the system prompt
                with the tokenizer) plus what compaction has taken away.

`fold_events` takes the events of ONE run; `fold` sums runs. Both are
plain functions over dicts so a test can feed them a hand-written log.
"""

from __future__ import annotations


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def empty() -> dict:
    return {"turns": 0, "steps": 0, "llm_s": 0.0, "tool_s": 0.0,
            "ttft_s": None, "ttft_rounds": 0, "ttft_sum": 0.0,
            "decode_s": 0.0, "output_tokens": 0, "tps": None,
            # The engine's own decode rate per round, weighted by the tokens
            # of that round (the honest tok/s when thinking is on: the wall
            # clock before the first VISIBLE token is decode time too).
            "engine_tps_sum": 0.0, "engine_tps_weight": 0.0,
            "tokens": {"total": 0, "uncached_input": 0, "cached_input": 0, "output": 0,
                       "cache_hit": None, "measured_rounds": 0},
            "context": None}


def fold_events(events: list[dict]) -> dict:
    """One run's events → its share of the figures (same shape as `fold`)."""
    out = empty()
    out["turns"] = 1 if any(e.get("type") == "run_start" for e in events) else 0
    tokens = out["tokens"]
    last_start = next((e["data"] for e in events if e.get("type") == "run_start"), {}) or {}
    last_round: dict = {}
    compacted_away = 0
    for event in events:
        kind, data = event.get("type"), event.get("data") or {}
        if kind == "model_call":
            out["steps"] += 1
        elif kind == "model_result":
            out["llm_s"] += _num(data.get("seconds"))
            stats = data.get("stats") or {}
            ttft = data.get("ttft_s")
            if ttft is not None:
                out["ttft_sum"] += _num(ttft)
                out["ttft_rounds"] += 1
                generated = _num(stats.get("generated_tokens"))
                if generated:
                    out["decode_s"] += max(_num(data.get("seconds")) - _num(ttft), 0.0)
                    out["output_tokens"] += generated
                    if _num(stats.get("decode_tps")) > 0:
                        out["engine_tps_sum"] += _num(stats["decode_tps"]) * generated
                        out["engine_tps_weight"] += generated
            fresh = stats.get("prompt_tokens")
            cached = stats.get("cached_tokens")
            if fresh is not None or cached is not None:
                tokens["uncached_input"] += int(_num(fresh))
                tokens["cached_input"] += int(_num(cached))
                tokens["measured_rounds"] += 1
            tokens["output"] += int(_num(stats.get("generated_tokens")))
            last_round = data
        elif kind == "tool_result":
            out["tool_s"] += _num(data.get("seconds"))
        elif kind == "context" and data.get("what") == "compact":
            compacted_away += max(int(_num(data.get("before_tokens")) - _num(data.get("after_tokens"))), 0)
    tokens["total"] = tokens["uncached_input"] + tokens["cached_input"] + tokens["output"]
    if last_start or last_round:
        window = int(_num(last_start.get("context_window")))
        system = int(_num(last_start.get("system_tokens")))
        tools = int(_num(last_start.get("tools_tokens")))
        messages = max(int(_num(last_round.get("messages_tokens_est"))) - system - tools, 0)
        out["context"] = {"window": window, "system": system, "tools": tools, "messages": messages,
                          "used": system + tools + messages, "compacted_away": compacted_away,
                          "system_measured": bool(last_start.get("system_tokens_measured")),
                          "mode": last_start.get("mode"), "model_id": last_start.get("model_id")}
    return out


def fold(runs: list[list[dict]]) -> dict:
    """Several runs' events (oldest first) → the session's figures."""
    total = empty()
    for events in runs:
        part = fold_events(events)
        for key in ("turns", "steps", "llm_s", "tool_s", "ttft_sum", "ttft_rounds", "decode_s", "output_tokens",
                    "engine_tps_sum", "engine_tps_weight"):
            total[key] += part[key]
        for key in ("total", "uncached_input", "cached_input", "output", "measured_rounds"):
            total["tokens"][key] += part["tokens"][key]
        if part["context"] is not None:
            total["context"] = part["context"]          # the newest run's breakdown
    return finish(total)


def finish(total: dict) -> dict:
    """Derive the averages once the sums are in."""
    total["ttft_s"] = round(total["ttft_sum"] / total["ttft_rounds"], 2) if total["ttft_rounds"] else None
    # Prefer the engine's measured decode rate (weighted by tokens); the
    # tokens-over-wall-after-first-visible-token estimate is the fallback
    # for engines that report none — and it lies when thinking is on
    # (measured 2026-09-16: "606.9 tok/s" on a run whose rounds thought for
    # 30–230 s before their first visible token).
    if total["engine_tps_weight"] > 0:
        total["tps"] = round(total["engine_tps_sum"] / total["engine_tps_weight"], 1)
    else:
        total["tps"] = round(total["output_tokens"] / total["decode_s"], 1) if total["decode_s"] > 0 else None
    tokens = total["tokens"]
    denominator = tokens["uncached_input"] + tokens["cached_input"]
    tokens["cache_hit"] = (round(tokens["cached_input"] / denominator, 3)
                           if tokens["measured_rounds"] and denominator else None)
    total["llm_s"] = round(total["llm_s"], 2)
    total["tool_s"] = round(total["tool_s"], 2)
    return total
