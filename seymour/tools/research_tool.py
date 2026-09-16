"""deep_research — Deep Research as a TOOL (it is also a mode).

The pipeline (research.py: plan → search → read → synthesize → decide →
report) used to be reachable only through the composer's Research
choice. Now any mode that carries the tool can call it: an agent in
Standard mode researches a question mid-task and then writes the report
into the workspace with its own hands, which is exactly what the
overhaul asked for. The mode keeps Seymour's report output as it was.

The tool runs the pipeline to its end (bounded by the pipeline's own
15-minute ceiling) and returns the report; the run watches it the way
the Research tab does, through the same events. The report is ALSO
saved by the pipeline (a research-*.md next to a .json sidecar in the
session's workspace, or the default folder when the session has none),
and the path is named in the result so the model can read or move it.
"""

import asyncio

from seymour.tools import context

POLL_S = 1.0


async def deep_research(question: str = "") -> str:
    question = (question or "").strip()
    if not question:
        return "Error: deep_research needs a question to research."
    from seymour import runtime
    from seymour.research import WALL_CLOCK_LIMIT, research
    if runtime.scheduler is None:
        return "Error: no model is loaded."
    job_id = research.start(question, session_id=context.session_id.get(), context="",
                            deliver_message=False)
    deadline = asyncio.get_running_loop().time() + WALL_CLOCK_LIMIT + 30
    try:
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(POLL_S)
            job = research.get(job_id)
            if job is None:
                return "Error: the research run vanished."
            if job.status != "running":
                break
    except asyncio.CancelledError:
        await research.cancel(job_id)
        raise
    job = research.get(job_id)
    if job is None:
        return "Error: the research run vanished."
    if job.status == "declined":
        return ("The question was judged not researchable as posed (nothing to search for); "
                "answer it directly instead.")
    head = (f"[deep research · {job.status} · {job.round} round(s) · {job.queries_run} searches · "
            f"{len(job.sources)} sources" + (f" · saved to {job.result_path}" if job.result_path else "") + "]")
    if job.error and not job.report:
        return f"Error: {head}\n{job.error}"
    return f"{head}\n\n{job.report.strip() or '(empty report)'}"


def _describe(args: dict) -> str:
    return f"research: {str(args.get('question', ''))[:80]}"


from seymour.tools import Tool                      # noqa: E402  (registry type)

TOOLS = [
    Tool(
        name="deep_research",
        description=("Run a DEEP RESEARCH pass on a question: several rounds of web search, "
                     "reading the best pages and synthesizing a cited Markdown report. Slow "
                     "(minutes). Use it for questions that need many sources, not for a fact "
                     "one search answers. The report is returned and saved as research-*.md."),
        args={"question": "the question to research"},
        tier="read", func=deep_research, describe=_describe,
    ),
]
