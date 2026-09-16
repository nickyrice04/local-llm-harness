"""run_code — PTC mode's one tool: the catalog as a typed Python SDK.

dsh's PTC ("program the tools, call") mode exposes every tool through a
TypeScript SDK so the model can combine multi-step operations in ONE
program instead of one call per reply. Seymour's version is Python (the
language the rest of the harness speaks and the one a local Qwen writes
most reliably): the model sends a program; it runs in this process
against an `sdk` object whose methods are the registry's tools — the
same implementations, the same sandbox, the same permission level —
and whatever the program prints comes back as the result.

    result = sdk.read_file("app.py")
    if "TODO" in result:
        sdk.edit_lines("app.py", tag=..., start=3, end=3, text="...")
    print(sdk.run_command("python -m pytest -q"))

Every sdk call is a real tool call: it is logged as one in the run's
trace (nested under this run_code call), and refused by the permission
level exactly as a direct call would be. The program runs on a worker
thread with a wall-clock bound; the tools themselves are async and are
driven on the event loop through run_coroutine_threadsafe, so a slow
tool never blocks the server.

What the SDK deliberately lacks: `task` (no agent spawns agents) and
`run_code` itself (no recursion).
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import textwrap
import time
import traceback

from seymour.tools import context

MAX_SECONDS = 300
MAX_OUTPUT_CHARS = 60_000
MAX_CALLS = 200
# Tools the SDK never exposes, whatever the catalog says.
_HIDDEN = frozenset({"run_code", "task", "tasks", "ask_user_question", "todo_write"})


def sdk_names() -> list[str]:
    """The tool names the SDK carries for the current mode."""
    from seymour import modes as _modes, tools
    mode = _modes.get(context.mode.get())
    if mode.id == "ptc":
        names = set(_modes.MODES["standard"].tools)
    else:
        names = set(mode.tools)
    names |= {n for n in tools.TOOLS if n.startswith("mcp__")} if mode.mcp else set()
    return sorted(n for n in names if n in tools.TOOLS and n not in _HIDDEN)


def render_sdk(permission: str) -> str:
    """The SDK's reference as it appears in the PTC system prompt: one
    line per method, the arguments in call order, optional ones marked —
    byte-identical for a (mode, permission) pair, so the prompt cache
    holds."""
    from seymour import modes as _modes, tools
    lines = []
    for name in sdk_names():
        tool = tools.TOOLS[name]
        if not _modes.tier_allowed(permission, tool.tier):
            continue
        params = ", ".join(f"{a}" + ("=None" if a in tool.optional else "") for a in tool.args)
        lines.append(f"sdk.{name}({params}) -> str  # {tool.description[:160]}")
    return "\n".join(lines)


class _Sdk:
    """The object the program sees. Each method runs one registry tool on
    the event loop and returns its result text."""

    def __init__(self, loop: asyncio.AbstractEventLoop, calls: list[dict]) -> None:
        self._loop = loop
        self._calls = calls
        self._names = set(sdk_names())

    def __getattr__(self, name: str):
        if name.startswith("_") or name not in self._names:
            raise AttributeError(f"sdk has no tool named {name!r}; available: {', '.join(sorted(self._names))}")

        def call(*args, **kwargs) -> str:
            from seymour import tools
            if len(self._calls) >= MAX_CALLS:
                raise RuntimeError(f"run_code made {MAX_CALLS} tool calls — split the work across programs")
            tool = tools.TOOLS[name]
            arg_names = list(tool.args)
            payload = dict(zip(arg_names, args))
            payload.update(kwargs)
            t0 = time.monotonic()
            future = asyncio.run_coroutine_threadsafe(tools.execute(name, payload), self._loop)
            result = future.result(timeout=MAX_SECONDS)
            self._calls.append({"tool": name, "args": {k: (str(v)[:200]) for k, v in payload.items()},
                                "seconds": round(time.monotonic() - t0, 2),
                                "ok": not tools.is_error(name, result), "head": result[:300]})
            return result
        return call

    def __dir__(self):
        return sorted(self._names)


async def run_code(code: str = "", timeout_s: str | int = "") -> str:
    """Tool entry: run a Python program against the SDK."""
    program = textwrap.dedent(code or "").strip()
    if not program:
        return "Error: run_code needs a Python program that uses `sdk` (see the SDK reference)."
    try:
        limit = max(5, min(int(str(timeout_s).strip() or MAX_SECONDS), MAX_SECONDS))
    except ValueError:
        limit = MAX_SECONDS
    loop = asyncio.get_running_loop()
    calls: list[dict] = []
    sdk = _Sdk(loop, calls)
    output = io.StringIO()
    # The program's globals: the sdk, print, and json for convenience.
    import json as _json
    env = {"sdk": sdk, "json": _json, "__name__": "__ptc__"}
    # Context (run id, root, permission) is copied into the thread so the
    # nested tool calls belong to this run and this sandbox.
    ctx = __import__("contextvars").copy_context()

    def execute() -> str | None:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                exec(compile(program, "<run_code>", "exec"), env)   # noqa: S102 - the point of PTC
                return None
            except Exception:
                return traceback.format_exc(limit=6)
    started = time.monotonic()
    try:
        error = await asyncio.wait_for(asyncio.to_thread(ctx.run, execute), timeout=limit)
    except asyncio.TimeoutError:
        error = f"the program ran past {limit}s and was abandoned (its tool calls so far still happened)"
    text = output.getvalue()
    if len(text) > MAX_OUTPUT_CHARS:
        text = text[:MAX_OUTPUT_CHARS] + f"\n[output cut at {MAX_OUTPUT_CHARS} chars]"
    context.attach_calls(calls)
    head = f"[run_code: {len(calls)} tool call(s), {round(time.monotonic() - started, 1)}s]"
    body = text.rstrip() or "(the program printed nothing — print() what you want to see)"
    if error:
        return f"Error: {head}\n{body}\n\n{error}".rstrip()
    return f"{head}\n{body}"


def _describe(args: dict) -> str:
    first = str(args.get("code", "")).strip().splitlines()
    return f"run a program: {first[0][:70] if first else '…'}"


from seymour.tools import Tool                      # noqa: E402  (registry type)

TOOLS = [
    Tool(
        name="run_code",
        description=("Run a Python program that drives the tools through `sdk.<tool>(...)` — "
                     "read, search, edit, run tests, fetch pages — in ONE step instead of one "
                     "call per reply. print() what you need to see; the output is your result. "
                     "The SDK reference is in your system prompt."),
        args={"code": "the Python program (uses sdk.*; print() results)",
              "timeout_s": f"seconds before it is abandoned (default {MAX_SECONDS})"},
        optional=frozenset({"timeout_s"}),
        tier="exec", func=run_code, describe=_describe,
    ),
]
