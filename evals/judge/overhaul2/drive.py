"""Drive one Overhaul-2 task through Seymour's POST /api/chat (SSE), approving
write gates and answering questions, then record the run facts.

    .venv/bin/python drive.py <task> <prompt-file> [--timeout 900]
"""
from __future__ import annotations
import asyncio, json, sys, time, argparse
from pathlib import Path
import httpx

BASE = "http://127.0.0.1:8765"
ROOT = Path("/Users/nickyrice/Documents/seymour-guide/seymour/evals/results/overhaul2-tasks")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task"); ap.add_argument("prompt_file"); ap.add_argument("--timeout", type=float, default=900)
    a = ap.parse_args()
    ws = ROOT / a.task
    ws.mkdir(parents=True, exist_ok=True)
    prompt = Path(a.prompt_file).read_text()
    started = time.monotonic()
    status, final, run_id, session_id = "timeout", "", "", ""
    frames_log = []
    approvals = questions = 0
    ttft_wall = None
    async with httpx.AsyncClient(base_url=BASE, timeout=httpx.Timeout(60, read=a.timeout + 60)) as c:
        body = {"message": prompt, "mode": "standard", "workspace": str(ws),
                "permission": "workspace_write", "effort": "medium"}
        try:
            async with c.stream("POST", "/api/chat", json=body) as response:
                if response.status_code != 200:
                    txt = await response.aread()
                    print("HTTP", response.status_code, txt[:500]); status = "failed"; final = txt.decode()[:500]
                buffer = ""
                async for chunk in response.aiter_text():
                    buffer += chunk
                    while "\n\n" in buffer:
                        frame_text, buffer = buffer.split("\n\n", 1)
                        if not frame_text.startswith("data: "):
                            continue
                        payload = frame_text[6:]
                        if payload == "[DONE]":
                            status = "done" if status == "timeout" else status
                            break
                        try:
                            frame = json.loads(payload)
                        except json.JSONDecodeError:
                            continue
                        keys = sorted(frame.keys())
                        if keys not in (["delta"], ["thinking"]):      # per-second frames stay out of the log
                            frames_log.append({"t": round(time.monotonic() - started, 1), "keys": keys,
                                               "frame": {k: (v if k != "delta" else None) for k, v in frame.items()}})
                        if "run_id" in frame:
                            run_id = frame["run_id"]
                        if "session_id" in frame:
                            session_id = frame["session_id"]
                        if "approval" in frame:
                            approvals += 1
                            r = await c.post(f"/api/runs/{frame['approval']['run_id']}/approve", json={"allow": True})
                            print(f"[{time.monotonic()-started:6.1f}s] approved -> {r.status_code}", flush=True)
                        if "question" in frame:
                            questions += 1
                            r = await c.post(f"/api/runs/{frame['question']['run_id']}/answer",
                                             json={"answer": "Proceed on your best judgement; do not ask again."})
                            print(f"[{time.monotonic()-started:6.1f}s] answered -> {r.status_code}", flush=True)
                        if "delta" in frame:
                            if ttft_wall is None:
                                ttft_wall = round(time.monotonic() - started, 1)
                            final += frame["delta"]
                        if "replace" in frame:
                            # The executor trims a call it executed out of the
                            # visible text (and the UI honours it): _final.md
                            # must be what the person SAW, not the raw deltas.
                            final = frame["replace"]
                        if "error" in frame:
                            status = "failed" if frame["error"] != "stopped" else "cancelled"
                            print(f"[{time.monotonic()-started:6.1f}s] error frame: {frame['error']}", flush=True)
                        if "tool" in frame or "tool_call" in frame or "event" in frame:
                            print(f"[{time.monotonic()-started:6.1f}s] {json.dumps({k: v for k, v in frame.items() if k != 'delta'})[:200]}", flush=True)
                    if time.monotonic() - started > a.timeout:
                        status = "timeout"
                        if run_id:
                            r = await c.post(f"/api/runs/{run_id}/cancel")
                            print(f"cancelled -> {r.status_code}", flush=True)
                        break
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            status, final = "failed", f"{type(error).__name__}: {error}"
        seconds = round(time.monotonic() - started, 1)
        trace = (await c.get(f"/api/runs/{run_id}")).json() if run_id else {}
        stats = (await c.get(f"/api/sessions/{session_id}/stats")).json() if session_id else {}
        st = (await c.get("/api/status")).json()
        inf = (await c.get("/api/inference")).json()
    events = trace.get("events", []) if isinstance(trace, dict) else []
    tool_calls = [e for e in events if e.get("type") == "tool_call"]
    tool_names = [((e.get("data") or {}).get("name") or (e.get("data") or {}).get("tool")) for e in tool_calls]
    record = {
        "task": a.task, "status": status, "seconds": seconds, "run_id": run_id, "session_id": session_id,
        "approvals": approvals, "questions": questions, "ttft_wall_s": ttft_wall,
        "tool_calls": len(tool_calls), "tool_names": tool_names,
        "model_id": (st.get("capabilities") or {}).get("model_id"),
        "engine_name": (st.get("capabilities") or {}).get("engine_name"),
        "engine_url": (st.get("engine") or {}).get("url"),
        "ple_offload": (st.get("engine") or {}).get("ple_offload"),
        "effort": "medium", "permission": "workspace_write", "mode": "standard",
        "sampling": inf.get("settings"),
        "stats": stats, "run_stats": trace.get("stats") if isinstance(trace, dict) else None,
        "final": final,
    }
    (ws / "_run-record.json").write_text(json.dumps(record, indent=1))
    (ws / "_trace.json").write_text(json.dumps(trace, indent=1))
    (ws / "_frames.json").write_text(json.dumps(frames_log, indent=1))
    (ws / "_final.md").write_text(final)
    print(json.dumps({k: v for k, v in record.items() if k not in ("final", "stats", "run_stats", "sampling")}, indent=1))
    print("STATS:", json.dumps(stats)[:1500])
    print("FINAL (tail):", final[-1200:])


asyncio.run(main())
