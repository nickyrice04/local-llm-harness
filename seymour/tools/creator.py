"""Creator mode's two extra tools: see the runtime, author an add-on.

Creator = Standard + runtime inspection + add-on authoring (dsh's Creator
preset, adapted). The philosophy is Ubuntu, not Arch: Seymour is a
working system with batteries included, and an add-on is a FOLDER under
~/.seymour/addons/<name>/ — skills, an MCP server config, a preset — that
a person can delete in Finder and be back to a working app. There is no
plugin kernel; nothing here can replace a built-in. seymour/addons.py
loads what these tools write.

`inspect_runtime` answers "what is actually running": engine
capabilities, the model profile, scheduler state, modes, the tool
catalog, skills, MCP servers, add-ons, snapshots. It is a read.

`write_addon` writes ONE file into an add-on folder. It is a write
OUTSIDE the workspace, so the executor always asks the person first
(even at Full Access) and it only exists in Creator mode. The file kinds
are an allowlist — addon.json, README.md, skills/<name>/SKILL.md (+
companion files), mcp.json, preset.json — because an add-on that can
write arbitrary files is a plugin kernel by another name. Every write
takes a snapshot first (addons.snapshot) so `seymour revert` can undo it.
"""

import json
import re
from pathlib import Path

from seymour.tools import context

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_ALLOWED = (
    re.compile(r"^addon\.json$"), re.compile(r"^README\.md$"), re.compile(r"^mcp\.json$"),
    re.compile(r"^preset\.json$"),
    re.compile(r"^skills/[a-z0-9][a-z0-9-]{0,63}/SKILL\.md$"),
    re.compile(r"^skills/[a-z0-9][a-z0-9-]{0,63}/[A-Za-z0-9_./-]{1,120}$"),
)
MAX_FILE_CHARS = 200_000


async def inspect_runtime(what: str = "") -> str:
    """Tool entry: the runtime's facts as JSON (all, or one section)."""
    from seymour import addons, modes, runtime, skills, tools
    from seymour.mcp import manager as mcp_manager
    sections: dict = {}
    caps = runtime.caps
    sections["engine"] = caps.__dict__ if caps else None
    sections["profile"] = ({**runtime.profile.__dict__, "summary": runtime.profile.summary()}
                           if runtime.profile else None)
    sections["scheduler"] = runtime.scheduler.snapshot() if runtime.scheduler else None
    sections["modes"] = modes.listing()
    sections["session"] = {"mode": context.mode.get(), "permission": context.permission.get(),
                           "run_id": context.run_id.get()}
    sections["tools"] = [{"name": t.name, "tier": t.tier, "args": list(t.args)} for t in tools.TOOLS.values()]
    sections["skills"] = [s.to_dict() for s in skills.all_skills()]
    try:
        sections["mcp"] = mcp_manager.overview()
    except Exception as error:                               # an overview must never end a run
        sections["mcp"] = {"error": str(error)[:200]}
    sections["addons"] = addons.listing()
    sections["snapshots"] = addons.list_snapshots()[:10]
    key = (what or "").strip().lower()
    if key and key in sections:
        return json.dumps({key: sections[key]}, indent=1, default=str)[:60_000]
    if key:
        return f"Error: no section {key!r}; sections: {', '.join(sections)}"
    return json.dumps(sections, indent=1, default=str)[:60_000]


async def write_addon(name: str = "", path: str = "", content: str = "") -> str:
    """Tool entry: write one allowed file into ~/.seymour/addons/<name>/."""
    from seymour import addons, modes
    if modes.get(context.mode.get()).id != "creator":
        return "Error: write_addon is only available in Creator mode."
    name = (name or "").strip().lower()
    if not _NAME.match(name):
        return "Error: add-on name must be lowercase letters, digits and dashes."
    rel = (path or "").strip().lstrip("/")
    if not any(rule.match(rel) for rule in _ALLOWED) or ".." in rel.split("/"):
        return ("Error: that file is not one an add-on may contain. Allowed: addon.json, README.md, "
                "mcp.json, preset.json, skills/<skill>/SKILL.md and files beside it.")
    if not (content or "").strip():
        return "Error: write_addon needs the file's content."
    if len(content) > MAX_FILE_CHARS:
        return f"Error: content is over {MAX_FILE_CHARS} chars."
    if rel.endswith(".json"):
        try:
            json.loads(content)
        except json.JSONDecodeError as error:
            return f"Error: {rel} must be valid JSON ({error})."
    snap = addons.snapshot(reason=f"before write_addon {name}/{rel}")
    target = addons.root() / name / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    addons.reload()
    return (f"Wrote {target} ({len(content):,} chars). Snapshot {snap['id']} taken first — "
            f"`python -m seymour.revert --to {snap['id']}` (or Settings → Add-ons → Revert) undoes it. "
            f"Add-on {name} now: {json.dumps(addons.describe(name), default=str)[:1500]}")


def _d_write(args: dict) -> str:
    return f"write {args.get('path', '?')} into add-on {args.get('name', '?')} (outside the workspace)"


from seymour.tools import Tool                      # noqa: E402  (registry type)

TOOLS = [
    Tool(
        name="inspect_runtime",
        description=("Creator mode: the runtime's real state as JSON — engine capabilities, "
                     "model profile, scheduler, modes, tool catalog, skills, MCP servers, "
                     "add-ons and snapshots. Pass a section name to get just that section."),
        args={"what": "a section (engine, profile, scheduler, modes, tools, skills, mcp, addons, snapshots) or empty for all"},
        optional=frozenset({"what"}), tier="read", func=inspect_runtime,
    ),
    Tool(
        name="write_addon",
        description=("Creator mode: write one file of an ADD-ON in ~/.seymour/addons/<name>/ — "
                     "addon.json (name, description), skills/<skill>/SKILL.md, mcp.json "
                     "(mcpServers), preset.json, README.md. A snapshot is taken first so it can "
                     "be reverted. Your person is asked before every write."),
        args={"name": "the add-on's folder name (lowercase, dashes)",
              "path": "file path inside the add-on (e.g. skills/my-skill/SKILL.md)",
              "content": "the whole file"},
        tier="write", func=write_addon, describe=_d_write,
    ),
]
