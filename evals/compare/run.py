"""Harness comparison: the same tasks through Seymour and deepseek-harness
on the same llama-server, scored the same way.

    .venv/bin/python evals/compare/run.py --label first            # both
    .venv/bin/python evals/compare/run.py --harness seymour --only html-desktop-os

Seymour side (since 2026-09-11): each task is a CHAT RUN (POST /api/chat,
mode chat) — the executor a person actually uses: the context economy,
the 60-call budget, the verifiers and the repair guard, tool cards. The
runner consumes the SSE stream, auto-approves the write gate, answers
any ask_user_question with "proceed on your best judgement", and reads
the run's trace afterwards for tool calls, peak prompt size and how many
compactions fired. Thinking is sent ON per message for parity with dsh.
Files are placed in Seymour's real workspace (the tools are confined
there) and removed afterwards.

dsh side: the published Python SDK runs `examples/jsonrpc-agent/minimal.py`
(persistent bash + str_replace_editor, danger-full-access) in a fresh
directory, pointed at llama-server's OpenAI-compatible endpoint through
DEEPSEEK_BASE_URL. dsh's reasoning_effort/thinking fields are ignored by
llama-server, so BOTH harnesses run with the model's thinking ON — that
is the parity condition; the Inference settings' thinking switch is set
to "auto" for the duration.

Checks are programmatic (evals/compare/tasks.py). Outputs are copied to
evals/results/compare-<label>/<harness>/<task>/ so a person can open the
two solar systems side by side; the report links them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The repo root too: evals.render (the judge's renderer) and seymour.verify
# import from there (measured 2026-09-11: pytest's rootdir hid the gap
# and the first full run crashed after its first task).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tasks import TASKS, Task  # noqa: E402

# The app under test (SEYMOUR_BASE overrides; 8765 is the dev/setup port,
# 8000 the launch.json "seymour" config that loads the active model).
BASE = os.environ.get("SEYMOUR_BASE", "http://127.0.0.1:8765")
# PARITY (2026-09-15, Nick's rule): a comparison counts only when both
# harnesses hit the SAME backend — one server process, one model, one
# sampling/thinking configuration. The runner therefore reads the engine
# Seymour is actually using from /api/status (url, program, model) and
# points dsh at THAT; --dsh-base-url still exists for a deliberate
# experiment, but a row whose backend differs is marked UNUSABLE and its
# scores are not summarized. Every row records the backend facts.
ENGINE = "http://127.0.0.1:8080"      # replaced at run time by Seymour's engine url
DSH_BASE_URL = ""                     # "" = Seymour's engine (parity); set to deviate
BACKEND: dict = {}                    # the pinned facts, filled in main()
EFFORT = os.environ.get("COMPARE_EFFORT", "medium")   # the effort BOTH sides run at
WORKSPACE = Path.home() / ".seymour" / "workspace"
REPO = Path(__file__).resolve().parents[2]
RESULTS = REPO / "evals" / "results"
# The dsh SDK lives in its own venv (it pins pydantic); the checked-out
# deepseek-harness repo supplies the minimal composition.
# Recreated 2026-09-11 beside the repo (the old scratch venv was gone):
#   uv venv ../.dsh-venv --python 3.12 && uv pip install --python ../.dsh-venv/bin/python deepseek-harness-sdk
DSH_VENV = Path(os.environ.get("DSH_VENV", REPO.parent / ".dsh-venv"))
DSH_REPO = Path(os.environ.get("DSH_REPO", REPO.parent / "deepseek-harness-src"))


# ------------------------------------------------------------- scoring
def score(task: Task, workspace: Path) -> tuple[float, list[dict]]:
    rows = []
    for name, check in task.checks:
        try:
            ok, detail = check(workspace)
        except Exception as error:
            ok, detail = False, f"check crashed: {error}"
        rows.append({"name": name, "ok": bool(ok), "detail": str(detail)[:160]})
    return (sum(r["ok"] for r in rows) / len(rows) if rows else 0.0), rows


def runtime_check(task: Task, workspace: Path) -> str:
    """Open each HTML artifact in a headless browser and count load-time
    errors — the check that static scoring cannot do. Measured 2026-09-02:
    a page that passed nine static checks threw `togglePause is not
    defined` at load. Needs Playwright + Chromium; without them the answer
    is "not measured", never a silent pass. Recorded beside the score, not
    inside it, so scores stay comparable across machines."""
    pages = [workspace / rel for rel in task.artifacts if rel.endswith(".html") and (workspace / rel).exists()]
    if not pages:
        return ""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "not measured (pip install playwright && playwright install chromium)"
    notes = []
    try:
        return _runtime_check_sync(pages, sync_playwright)
    except Exception as error:
        return f"not measured ({type(error).__name__}: {str(error)[:80]})"


def _runtime_check_sync(pages, sync_playwright) -> str:
    notes = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for page_path in pages:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(page_path.as_uri(), wait_until="load")
            page.wait_for_timeout(1500)                    # let animations start
            notes.append(f"{page_path.name}: {len(errors)} errors"
                         + (f" — {errors[0][:120]}" if errors else ""))
            page.close()
        browser.close()
    return "; ".join(notes)


def keep_artifacts(task: Task, workspace: Path, dest: Path) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    kept = []
    for rel in task.artifacts:
        src = workspace / rel
        if src.exists():
            target = dest / Path(rel).name
            shutil.copy2(src, target)
            kept.append(str(target.relative_to(RESULTS)))
    return kept


def render_for_judge(task: Task, workspace: Path, dest: Path) -> dict:
    """The task's `render` field → deterministic PNGs under dest/render/
    (evals/render), plus the interaction transcript for the packet. The
    judge subagent reads these later, in one pass at the end of the run."""
    if not task.render:
        return {}
    from evals.render import render_sync
    artifact = workspace / task.render["artifact"]
    try:
        out = render_sync(artifact, dest / "render", task.render.get("steps"))
    except Exception as error:                    # a render failure must never lose a record
        return {"images": 0, "notes": [f"render crashed: {type(error).__name__}: {error}"]}
    if out.get("interaction"):
        (dest / "render" / "interaction.txt").write_text(out["interaction"], encoding="utf-8")
    return {"images": len(out.get("images", [])), "notes": out.get("notes", []),
            "interaction_ok": out.get("interaction_ok")}


def place_setup(task: Task, workspace: Path) -> None:
    for rel, text in task.setup.items():
        path = workspace / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def clean_task_files(task: Task, workspace: Path) -> None:
    """Remove what the task put there and what it was asked to make — and
    nothing else (Seymour's workspace is a person's folder)."""
    for rel in list(task.setup) + task.artifacts:
        path = workspace / rel
        if path.is_file():
            path.unlink()
    for rel in task.setup:
        parent = (workspace / rel).parent
        if parent != workspace and parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
    for junk in ("__pycache__", ".pytest_cache", "app/__pycache__"):
        shutil.rmtree(workspace / junk, ignore_errors=True)


# ------------------------------------------------------------- Seymour
def _workspace_files(workspace: Path) -> set[Path]:
    return {p for p in workspace.rglob("*") if p.is_file() and ".seymour" not in p.parts}


def remove_new_files(workspace: Path, before: set[Path]) -> int:
    """Remove what a task LEFT behind beyond its setup and artifacts — the
    model's own scripts, renders, hidden tests — so the next task starts
    clean (measured 2026-09-12: list_files showed twelve leftover files
    and a stale tests_hidden/ broke the next task's pytest). Only files
    that did not exist before the task are touched: the workspace is a
    person's folder."""
    removed = 0
    for path in _workspace_files(workspace) - before:
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    for folder in sorted((p for p in workspace.rglob("*") if p.is_dir() and ".seymour" not in p.parts), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    return removed


async def run_seymour(task: Task, model_id: str) -> dict:
    """One CHAT run through the live app (the executor a person uses)."""
    clean_task_files(task, WORKSPACE)
    pristine = _workspace_files(WORKSPACE)
    place_setup(task, WORKSPACE)
    started = time.monotonic()
    status, final, run_id, session_id = "timeout", "", "", ""
    async with httpx.AsyncClient(base_url=BASE, timeout=httpx.Timeout(60, read=task.timeout_s + 60)) as c:
        # A Standard-mode session on Seymour's own workspace folder, at
        # Full Access (unattended, as dsh's danger-full-access), with the
        # comparison's effort — the same thinking setting dsh's side gets.
        body = {"message": task.prompt, "mode": "standard", "workspace": str(WORKSPACE),
                "permission": "full", "effort": EFFORT}
        try:
            async with c.stream("POST", "/api/chat", json=body) as response:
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
                        frame = json.loads(payload)
                        if "run_id" in frame:
                            run_id = frame["run_id"]
                        if "session_id" in frame:
                            session_id = frame["session_id"]
                        if "approval" in frame:
                            # Unattended: the sandbox is the boundary, as for a task.
                            await c.post(f"/api/runs/{frame['approval']['run_id']}/approve", json={"allow": True})
                        if "question" in frame:
                            await c.post(f"/api/runs/{frame['question']['run_id']}/answer",
                                         json={"answer": "Proceed on your best judgement; do not ask again."})
                        if "delta" in frame:
                            final += frame["delta"]
                        if "error" in frame:
                            status = "failed" if frame["error"] != "stopped" else "cancelled"
                    if time.monotonic() - started > task.timeout_s:
                        status = "timeout"
                        if run_id:
                            await c.post(f"/api/runs/{run_id}/cancel")
                        break
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            status, final = "failed", f"{type(error).__name__}: {error}"
        trace = (await c.get(f"/api/runs/{run_id}")).json() if run_id else {"events": [], "stats": {}}
    seconds = round(time.monotonic() - started, 1)
    events = trace.get("events", [])
    context = (trace.get("stats") or {}).get("context") or {}
    tool_calls = sum(1 for e in events if e["type"] == "tool_call")
    compactions = sum(1 for e in events if e["type"] == "context" and e["data"].get("what") == "compact")
    # Checkers and the renderer drive Playwright/soffice through their
    # own event loops (asyncio.run) — they must not run ON this loop.
    value, rows = await asyncio.to_thread(score, task, WORKSPACE)
    runtime = await asyncio.to_thread(runtime_check, task, WORKSPACE)
    dest = RESULTS / f"compare-{LABEL}" / "seymour" / task.id
    kept = keep_artifacts(task, WORKSPACE, dest)
    rendered = await asyncio.to_thread(render_for_judge, task, WORKSPACE, dest)
    clean_task_files(task, WORKSPACE)
    remove_new_files(WORKSPACE, pristine)
    run_stats = trace.get("stats") or {}
    return {"harness": "seymour", "task": task.id, "category": task.category,
            "status": status, "seconds": seconds, "score": round(value, 3),
            "tool_calls": tool_calls, "checks": rows, "artifacts": kept, "runtime": runtime,
            "final": (final or "")[:400], "run_id": run_id, "session_id": session_id,
            "peak_prompt_tokens": context.get("peak_tokens"), "compactions": compactions,
            "spills": context.get("spills"), "prunes": context.get("prunes"), "render": rendered,
            # The instruments (Part 7): from the run's own log, never estimated here.
            "ttft_s": run_stats.get("ttft_s"), "tokens_prompt": run_stats.get("tokens_prompt"),
            "tokens_cached": run_stats.get("tokens_cached"), "tokens_generated": run_stats.get("tokens_generated"),
            "cache_hit_mean": run_stats.get("cache_hit_mean"),
            "backend": {**BACKEND, "base_url": BACKEND.get("url", ""), "effort": EFFORT, "parity": True, "usable": True}}


# ------------------------------------------------------------- dsh
def run_dsh(task: Task, model_id: str) -> dict:
    """One unattended run of dsh's minimal agent in a fresh directory."""
    root = Path(f"/tmp/seymour-compare/{LABEL}/{task.id}")
    shutil.rmtree(root, ignore_errors=True)
    workspace = root / "ws"
    workspace.mkdir(parents=True)
    place_setup(task, workspace)
    env = {**os.environ, "DSH_HOME": str(root / "dsh-home")}
    (root / "dsh-home").mkdir(parents=True, exist_ok=True)
    # The SDK runner (evals/compare/dsh_agent.py) runs with the dsh venv's
    # interpreter; the agent's own shell gets Seymour's venv first on PATH
    # so `python` there has openpyxl / python-pptx too — parity of tools.
    base_url = DSH_BASE_URL or f"{ENGINE}/v1"
    parity = base_url.rstrip("/") == f"{ENGINE}/v1".rstrip("/")
    cmd = [str(DSH_VENV / "bin" / "python"),
           str(Path(__file__).with_name("dsh_agent.py")),
           "--workspace", str(workspace), "--model", BACKEND.get("model_for_dsh") or model_id,
           "--base-url", base_url, "--session-id", f"cmp-{task.id}",
           "--effort", EFFORT,
           "--timeout", str(task.timeout_s), "--dsh-home", str(root / "dsh-home"),
           "--path", str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""),
           task.prompt]
    started = time.monotonic()
    status, final, calls = "failed", "", 0
    try:
        proc = subprocess.run(cmd, cwd=workspace, env=env, capture_output=True,
                              text=True, timeout=task.timeout_s + 60)
        try:
            record = json.loads(proc.stdout.strip().splitlines()[-1])
            status, final, calls = record["status"], record["final"], record["tool_events"]
        except (json.JSONDecodeError, IndexError, KeyError):
            final = (proc.stdout + "\n" + proc.stderr).strip()[-800:]
    except subprocess.TimeoutExpired:
        status, final = "timeout", "(timed out)"
    seconds = round(time.monotonic() - started, 1)
    value, rows = score(task, workspace)
    runtime = runtime_check(task, workspace)
    dest = RESULTS / f"compare-{LABEL}" / "dsh" / task.id
    kept = keep_artifacts(task, workspace, dest)
    rendered = render_for_judge(task, workspace, dest)
    return {"harness": "dsh", "task": task.id, "category": task.category,
            "status": status, "seconds": seconds, "score": round(value, 3),
            "tool_calls": calls, "checks": rows, "artifacts": kept, "runtime": runtime, "final": final[:400],
            "render": rendered,
            # dsh's side pins the same facts; a deviating base url makes the row unusable.
            "backend": {**BACKEND, "base_url": base_url, "effort": EFFORT, "parity": parity, "usable": parity}}


# ------------------------------------------------------------- report
ENGINE_NAME = "llama-server"           # replaced by /api/status's engine_name at run time


def _judge_scores() -> dict:
    """The judge's verdicts for this label, if the packets were judged
    (evals/judge/packet.py --collect): {task: {harness: overall}}."""
    path = RESULTS / f"judge-{LABEL}.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}
    return {task: {h: v.get("overall") for h, v in row.items() if isinstance(v, dict)}
            for task, row in (data.get("tasks") or {}).items()}


def report(records: list[dict], model_id: str, path: Path) -> str:
    by = {(r["harness"], r["task"]): r for r in records}
    harnesses = sorted({r["harness"] for r in records})
    judged = _judge_scores()
    # The judge's column is SEPARATE from the machine score — never averaged in.
    unusable = [r for r in records if not (r.get("backend") or {}).get("usable", True)]
    lines = [f"# Harness comparison — {LABEL} — {date.today()}", "",
             f"Model: `{model_id}` on {ENGINE_NAME} at {BACKEND.get('url', '?')} — ONE server process for both "
             f"harnesses, effort {EFFORT} for both (parity, 2026-09-15). "
             f"Score = fraction of programmatic checks passed (task set v2, 2026-09-11). "
             f"Judge = the blind vision subagent's 1–10 (evals/judge), shown separately."
             + (f" **{len(unusable)} row(s) hit a different backend and are marked unusable.**" if unusable else ""), "",
             "| task | category | " + " | ".join(f"{h} score" for h in harnesses)
             + " | " + " | ".join(f"{h} judge" for h in harnesses)
             + " | " + " | ".join(f"{h} time" for h in harnesses)
             + " | " + " | ".join(f"{h} tools" for h in harnesses) + " |",
             "|---|---|" + "---|" * (4 * len(harnesses))]
    for task in TASKS:
        cells = [task.id, task.category]
        for kind in ("score", "judge", "seconds", "tool_calls"):
            for h in harnesses:
                r = by.get((h, task.id))
                if kind == "judge":
                    value = (judged.get(task.id) or {}).get(h)
                    cells.append(str(value) if value is not None else "—")
                elif r is None:
                    cells.append("—")
                elif kind == "score":
                    usable = (r.get("backend") or {}).get("usable", True)
                    cells.append((f"{r['score']:.2f}" + ("" if r["status"] == "done" else f" ({r['status']})"))
                                 + ("" if usable else " UNUSABLE"))
                elif kind == "seconds":
                    cells.append(f"{r['seconds']}s")
                else:
                    cells.append(str(r["tool_calls"]))
        lines.append("| " + " | ".join(cells) + " |")
    for h in harnesses:
        rows = [r for r in records if r["harness"] == h and (r.get("backend") or {}).get("usable", True)]
        if rows:
            lines.append(f"\n**{h} mean score: {sum(r['score'] for r in rows) / len(rows):.2f}** "
                         f"over {len(rows)} tasks, {sum(r['seconds'] for r in rows):.0f}s total.")
    lines.append("\n## Per-check detail\n")
    for r in records:
        lines.append(f"### {r['harness']} · {r['task']} — {r['score']:.2f} ({r['status']}, {r['seconds']}s, {r['tool_calls']} tools)")
        for c in r["checks"]:
            lines.append(f"- {'✅' if c['ok'] else '❌'} {c['name']} — {c['detail']}")
        if r.get("runtime"):
            lines.append(f"- runtime (headless load): {r['runtime']}")
        b = r.get("backend") or {}
        if b:
            lines.append(f"- backend: {b.get('name', '?')} · {b.get('model_id', '?')} · {b.get('base_url', '?')} · effort {b.get('effort')}"
                         + (" · PARITY" if b.get("parity") else " · **DIFFERENT BACKEND — unusable**"))
        if r.get("ttft_s") is not None or r.get("tokens_generated") is not None:
            cache = r.get("cache_hit_mean")
            lines.append(f"- instruments: TTFT {r.get('ttft_s')}s · tokens in {r.get('tokens_prompt')} + cached {r.get('tokens_cached')} · out {r.get('tokens_generated')}"
                         + (f" · cache hit {round(cache * 100)}%" if cache is not None else " · cache not measured"))
        if r.get("peak_prompt_tokens") is not None:
            lines.append(f"- context economy: peak ~{r['peak_prompt_tokens']} prompt tokens · "
                         f"{r.get('compactions', 0)} compaction(s) · {r.get('spills', 0)} spill(s) · {r.get('prunes', 0)} prune(s)")
        if r.get("render"):
            lines.append(f"- rendered for the judge: {r['render'].get('images', 0)} image(s)"
                         + (f" · interaction {'ok' if r['render'].get('interaction_ok') else 'FAILED'}" if r['render'].get('interaction_ok') is not None else "")
                         + (f" · {r['render']['notes']}" if r['render'].get('notes') else ""))
        for a in r["artifacts"]:
            lines.append(f"- artifact: `results/{a}`")
        if r["final"]:
            lines.append(f"- final: {r['final'][:200].replace(chr(10), ' ')}")
        lines.append("")
    text = "\n".join(lines)
    path.write_text(text, encoding="utf-8")
    return text


LABEL = "run"


async def main() -> None:
    global LABEL, DSH_BASE_URL, ENGINE_NAME, ENGINE, BACKEND, EFFORT
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="run")
    parser.add_argument("--harness", default="seymour,dsh")
    parser.add_argument("--only", default="")
    parser.add_argument("--dsh-base-url", default="",
                        help="DEVIATE from parity: point dsh at another endpoint (rows become unusable)")
    parser.add_argument("--effort", default=EFFORT, help="off | low | medium | xhigh — for BOTH harnesses")
    args = parser.parse_args()
    LABEL = args.label
    DSH_BASE_URL = args.dsh_base_url
    EFFORT = args.effort
    harnesses = [h.strip() for h in args.harness.split(",") if h.strip()]
    tasks = [t for t in TASKS if not args.only or t.id in args.only.split(",")]

    status = httpx.get(f"{BASE}/api/status", timeout=10).json()
    ENGINE_NAME = (status.get("capabilities") or {}).get("engine_name") or ENGINE_NAME
    if not status.get("capabilities"):
        raise SystemExit("load a model first (Models tab)")
    model_id = status["capabilities"]["model_id"]
    engine = status.get("engine") or {}
    if not engine.get("url"):
        raise SystemExit("Seymour's status does not name its engine url — parity cannot be proven; refusing to run")
    ENGINE = engine["url"].rstrip("/")
    BACKEND = {"url": ENGINE, "name": engine.get("name") or ENGINE_NAME, "model_id": model_id,
               "ple_offload": engine.get("ple_offload", False),
               # What dsh must send as `model`: the exact path on an MLX
               # server (which swaps models by name otherwise), the id on llama-server.
               "model_for_dsh": engine.get("model_path") or model_id,
               "sampling": httpx.get(f"{BASE}/api/inference", timeout=10).json().get("settings", {})}
    print(f"backend (both harnesses): {BACKEND['name']} · {model_id} · {ENGINE}/v1 · effort {EFFORT}"
          + (f" · dsh DEVIATES to {DSH_BASE_URL} (unusable rows)" if DSH_BASE_URL else ""))
    print(f"power: {subprocess.run(['pmset', '-g', 'ps'], capture_output=True, text=True).stdout.splitlines()[0].strip()}")

    RESULTS.mkdir(exist_ok=True)
    records: list[dict] = []
    print(f"comparison '{LABEL}': {len(tasks)} tasks × {harnesses} on {model_id}")
    for task in tasks:
        for harness in harnesses:
            print(f"  {harness:8} {task.id:24} …", end="", flush=True)
            record = await run_seymour(task, model_id) if harness == "seymour" else \
                await asyncio.to_thread(run_dsh, task, model_id)
            records.append(record)
            print(f" {record['score']:.2f}  {record['seconds']:6.1f}s  {record['tool_calls']} tools  [{record['status']}]")
            (RESULTS / f"compare-{LABEL}-{date.today()}.json").write_text(
                json.dumps({"label": LABEL, "model": model_id, "records": records}, indent=1))
    text = report(records, model_id, RESULTS / f"compare-{LABEL}-{date.today()}.md")
    print("\n" + text.split("\n## Per-check")[0])


if __name__ == "__main__":
    asyncio.run(main())
