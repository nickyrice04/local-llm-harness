"""Session modes: what a session IS decides what its tools are.

dsh's insight, adopted whole (its `agent-presets`): a mode is a tool
set with a name and a one-line description, chosen before the first
message and locked once the model has produced anything — swapping the
tool catalog mid-session would invalidate every logged call (the trace
must be rebuildable from its log, and a call to a tool that "no longer
exists" is not). Switching mode = a new session.

Six modes: dsh's four, same names, same semantics, plus two of Seymour's
own that need NO workspace at all.

    standard   the full agent: files, shell, search, skills, plan, jobs
    ptc        the same catalog exposed as a typed Python SDK the model
               drives with ONE tool (run_code); no workflow tool
    minimal    one persistent shell, a one-line system prompt, no
               compaction (the smallest harness that still works)
    creator    standard + runtime inspection + add-on authoring
    chat       Standard Chat: conversation only — no read/write/edit of
               the filesystem; web, memory and research stay; code is
               written INTO the conversation, uploads are readable
    research   Deep Research: only what deep research needs

One rule the overhaul added on top: an agent may not summon other
agents. The subagent tools (`task` / `tasks`) are in no mode's catalog;
the person fills the other serving slots, not the model.
"""

from dataclasses import dataclass

# The tools every FILE-using mode shares (standard's catalog minus the
# mode-specific additions). Names, not objects: the registry resolves
# them, and a name it does not know is simply absent (an MCP server that
# is not mounted, a tool a future version removes) rather than a crash.
_TEAM_TOOLS = frozenset({"team_directory", "team_delegate", "team_result"})
_AGENT_TOOLS = _TEAM_TOOLS | frozenset({
    "list_files", "read_file", "grep", "glob", "read_structure",
    "write_file", "append_file", "edit_lines", "replace_in_file",
    "run_command", "shell", "run_in_background", "job_output", "job_kill",
    "git_overview", "git_file_diff", "git_hunk",
    "web_search", "fetch_page", "deep_research",
    "remember_fact", "use_skill", "todo_write", "ask_user_question",
    "read_image", "check_page", "verify_file",
})
# Tools that never touch the filesystem — Standard Chat's whole catalog.
_CHAT_TOOLS = _TEAM_TOOLS | frozenset({
    "web_search", "fetch_page", "deep_research", "remember_fact", "use_skill",
    "todo_write", "ask_user_question",
})


@dataclass(frozen=True)
class Mode:
    """One mode: its name, its blurb (the menu shows exactly this — it
    states the TOOL SET, which is what actually changes), whether a
    workspace root is required, its tool names, its prompt file, and
    whether the context economy may compact its history."""

    id: str
    name: str
    description: str
    needs_workspace: bool
    tools: frozenset            # tool names; MCP tools join every file mode
    prompt: str                 # prompts/<file>.md
    compaction: bool = True
    mcp: bool = True            # may mounted MCP tools join the catalog?
    # dsh's four are "dsh modes"; the two new ones say plainly they need
    # no directory (the menu shows this line under the description).
    workspace_note: str = ""


MODES: dict[str, Mode] = {
    "standard": Mode(
        id="standard", name="Standard",
        description=("Full coding agent with file editing, shell, file and web search, "
                     "skills, planning, background jobs and deep research."),
        needs_workspace=True, tools=_AGENT_TOOLS, prompt="chat_system"),
    "ptc": Mode(
        id="ptc", name="PTC",
        description=("Full coding agent without the workflow tool; every other tool is "
                     "exposed through a typed Python SDK so the model can combine "
                     "multi-step operations in one run_code program."),
        needs_workspace=True,
        tools=frozenset({"run_code", "todo_write", "ask_user_question", "use_skill"}),
        prompt="ptc_system", mcp=False),
    "minimal": Mode(
        id="minimal", name="Minimal",
        description="Single-tool coding agent with a persistent shell.",
        needs_workspace=True, tools=frozenset({"shell"}), prompt="minimal_system",
        compaction=False, mcp=False),
    "creator": Mode(
        id="creator", name="Creator",
        description=("Built for creating add-ons: all Standard mode capabilities plus "
                     "runtime inspection, add-on authoring and rollback guidance."),
        needs_workspace=True,
        tools=_AGENT_TOOLS | {"inspect_runtime", "write_addon"}, prompt="chat_system"),
    "chat": Mode(
        id="chat", name="Standard Chat",
        description=("Conversation only: no reading, writing or editing of your files. "
                     "Web search, memory and deep research stay; code is written into "
                     "the conversation, and attached files are readable."),
        needs_workspace=False, tools=_CHAT_TOOLS, prompt="chat_only_system", mcp=False,
        workspace_note="Needs no workspace."),
    "research": Mode(
        id="research", name="Research",
        description=("Deep research and nothing else: search, read and synthesize a "
                     "cited report. Same report as before."),
        needs_workspace=False,
        tools=frozenset({"web_search", "fetch_page", "deep_research", "remember_fact"}),
        prompt="research_mode_system", mcp=False,
        workspace_note="Needs no workspace."),
}

DEFAULT_MODE = "standard"
# The menu's order: dsh's four first (the same order dsh shows), then ours.
ORDER = ("standard", "ptc", "minimal", "creator", "chat", "research")


def get(mode_id: str | None) -> Mode:
    """The mode, or the default for an unknown id (an old row, a typo in
    a request) — never a crash on a name."""
    return MODES.get((mode_id or "").strip().lower(), MODES[DEFAULT_MODE])


def listing() -> list[dict]:
    """What the composer's mode menu renders."""
    return [{"id": m.id, "name": m.name, "description": m.description,
             "needs_workspace": m.needs_workspace, "workspace_note": m.workspace_note}
            for m in (MODES[i] for i in ORDER)]


# ---- Permission levels ------------------------------------------------------
# Exactly three (dsh's presets, by Nick's instruction): what the model may
# do to the disk. Enforced in the tool layer (tools.execute refuses,
# shell.py's sandbox profile follows), never merely displayed.
PERMISSIONS: dict[str, dict] = {
    "read": {"name": "Read", "description": "Read files only. No writes, no commands."},
    "workspace_write": {"name": "Workspace Write",
                        "description": "Write and run inside the workspace, asking once per run."},
    "full": {"name": "Full Access",
             "description": "Write anywhere in your home folder (secrets excluded), network allowed, no asking."},
}
DEFAULT_PERMISSION = "workspace_write"
# The tiers each level allows (tools declare a tier: read | write | exec).
_ALLOWED_TIERS = {"read": {"read"}, "workspace_write": {"read", "write", "exec"},
                  "full": {"read", "write", "exec"}}


def permission(level: str | None) -> str:
    """A valid level, or the default."""
    level = (level or "").strip().lower()
    return level if level in PERMISSIONS else DEFAULT_PERMISSION


def tier_allowed(level: str, tier: str) -> bool:
    return tier in _ALLOWED_TIERS.get(permission(level), _ALLOWED_TIERS[DEFAULT_PERMISSION])


# ---- Effort ---------------------------------------------------------------------
# The Qwen vocabulary the model actually accepts (measured 2026-09-14:
# `high` is a Jinja TemplateError → HTTP 500; `none` disables thinking).
EFFORTS = ("off", "low", "medium", "xhigh")
DEFAULT_EFFORT = "medium"


def effort(level: str | None) -> str:
    level = (level or "").strip().lower()
    if level in ("none", "no", "false"):
        return "off"
    if level in ("on", "true", "auto", "high"):     # old names and the invalid one
        return DEFAULT_EFFORT
    return level if level in EFFORTS else DEFAULT_EFFORT
