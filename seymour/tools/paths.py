"""Workspace confinement — the sandbox boundary every file tool obeys.

Until 2026-09-15 THE workspace was one fixed folder (~/.seymour/workspace)
and the agent had no way to know where a person's real project lived —
the single biggest gap the second overhaul named. Now a SESSION has one
workspace root, chosen in the composer before the first message, and
every tool call of that session's runs is confined to it. The root
travels in a ContextVar that the executor sets around each call (the
same way tools/context.py carries the run id), so the tools' code is
unchanged: `workspace()` simply answers differently per session.

The rules live here once so no tool re-implements them:

- Paths are workspace-relative. An absolute path INSIDE the workspace is
  accepted too (models echo the paths they were shown); anything that
  resolves outside is refused with a readable message. `resolve()`
  collapses ../ tricks and symlinks before the containment check.
- A short denylist of secret-shaped names (.env, private keys…) is
  refused for reading AND writing even inside the workspace — defense in
  depth for a folder a person might drop things into.
- Tool output never enumerates the noise directories (.git, venvs,
  node_modules) or Seymour's own bookkeeping folder.
- A root must be a real directory the person chose; the home folder
  itself and the filesystem root are refused (a session confined to
  "everything" is confined to nothing), and secret folders are never
  roots.
"""

import contextvars
import json
import time
from pathlib import Path

from seymour.config import settings

# Files no tool reads or writes, wherever they sit (matched by name).
SENSITIVE_NAMES = frozenset({
    ".claude.json", "auth.json", ".env", ".env.local", ".env.production", ".netrc", ".npmrc", ".pypirc",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials", "credentials.json",
})
# …and by suffix.
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".keychain")

# Directories listings and searches skip: build noise and version-control
# internals. Seymour's own artifact folder is skipped so spilled command
# output doesn't appear as "your files".
SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", ".next",
    ".cache", ".seymour",
})
# Home folders that may never BE a workspace root (a root is read AND
# written freely by the model) — the same secrets shell.py denies.
FORBIDDEN_ROOTS = (".ssh", ".gnupg", ".aws", ".azure", ".config/gcloud",
                   "Library/Keychains", ".docker", ".kube", ".claude", ".codex")
# How many recent roots the picker remembers.
MAX_RECENT_ROOTS = 12

# The calling run's workspace root ("" = the default folder). Set by the
# executor for a session's run; copied into every task that run starts
# (asyncio copies the context), so a research job or a background job
# started from the run keeps the same root.
_root: contextvars.ContextVar[str] = contextvars.ContextVar("seymour_workspace_root", default="")


def default_root() -> Path:
    """The built-in folder (~/.seymour/workspace): what runs without a
    chosen workspace use — the primary agent, tests, old sessions."""
    return settings.workspace_dir.resolve()


def workspace() -> Path:
    """The sandbox root of the CURRENT run, resolved (symlinks collapsed)
    — comparisons below are between resolved paths only."""
    chosen = _root.get()
    if chosen:
        return Path(chosen).resolve()
    return default_root()


def set_root(path: str | Path | None) -> contextvars.Token:
    """Enter a workspace root for the calling context; returns the token
    `reset_root` restores. None/"" = the default folder."""
    return _root.set(str(path) if path else "")


def reset_root(token: contextvars.Token) -> None:
    try:
        _root.reset(token)
    except ValueError:
        pass                          # reset from another context: leave it


def current_root() -> str:
    """The chosen root as a string ("" for the default) — what a run
    records in its start event."""
    return _root.get()


def validate_root(raw: str) -> Path:
    """A person's chosen folder → a resolved, usable root, or ValueError
    with the reason. Never creates anything."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("choose a folder")
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        raise ValueError("the workspace must be an absolute path")
    root = candidate.resolve()
    if not root.is_dir():
        raise ValueError(f"not a folder: {root}")
    home = Path.home().resolve()
    if root == home or root == Path("/"):
        raise ValueError("choose a project folder, not your whole home folder")
    for forbidden in FORBIDDEN_ROOTS:
        if root == (home / forbidden).resolve() or root.is_relative_to((home / forbidden).resolve()):
            raise ValueError(f"{root} holds secrets and cannot be a workspace")
    return root


# ---- The recent-roots list (the picker's memory) -----------------------------

def recent_roots() -> list[dict]:
    """Roots the person chose before, most recent first, each with
    whether it still exists (a moved folder shows greyed, not hidden)."""
    from seymour.db import get_state
    try:
        rows = json.loads(get_state("workspace_roots") or "[]")
    except (json.JSONDecodeError, TypeError):
        rows = []
    out = []
    for row in rows[:MAX_RECENT_ROOTS]:
        path = str(row.get("path", ""))
        if not path:
            continue
        out.append({"path": path, "name": Path(path).name or path,
                    "last_used": float(row.get("last_used", 0)), "exists": Path(path).is_dir()})
    return out


def remember_root(path: str | Path) -> None:
    """Move (or add) a root to the front of the recent list."""
    from seymour.db import set_state
    text = str(path)
    rows = [r for r in recent_roots() if r["path"] != text]
    rows.insert(0, {"path": text, "last_used": time.time()})
    set_state("workspace_roots", json.dumps(
        [{"path": r["path"], "last_used": r["last_used"]} for r in rows[:MAX_RECENT_ROOTS]]))


def forget_root(path: str) -> None:
    from seymour.db import set_state
    rows = [r for r in recent_roots() if r["path"] != str(path)]
    set_state("workspace_roots", json.dumps([{"path": r["path"], "last_used": r["last_used"]} for r in rows]))


# ---- Inside-the-root helpers (unchanged contract) ------------------------------

def artifacts_dir() -> Path:
    """Where oversized tool output spills in full (inside the sandbox, so
    the model can read_file it back — dsh's spill-file idea)."""
    path = workspace() / ".seymour" / "artifacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def scratch_dir() -> Path:
    """A private TMPDIR/HOME for commands — inside the sandbox, so a
    program that writes dotfiles or temp files has somewhere legal."""
    path = workspace() / ".seymour" / "scratch"
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_sensitive(path: Path) -> bool:
    """Secret-shaped by name or suffix?"""
    name = path.name.lower()
    return name in SENSITIVE_NAMES or name.endswith(SENSITIVE_SUFFIXES)


def resolve(relative: str, *, allow_root: bool = False) -> Path:
    """Resolve a model-supplied path INSIDE the workspace, or raise
    ValueError with a message the model can act on.

    `allow_root` lets "" / "." name the workspace itself (listings);
    file tools leave it False so an empty path is a readable error.
    """
    raw = (relative or "").strip()
    # Models sometimes prefix the folder they were told about; strip the
    # common forms so "workspace/notes.md" means "notes.md".
    for prefix in ("workspace/", "./"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    if not raw or raw == ".":
        if allow_root:
            return workspace()
        raise ValueError("path is required (workspace-relative, e.g. notes/todo.md)")
    root = workspace()
    candidate = Path(raw)
    target = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if target != root and not target.is_relative_to(root):
        raise ValueError(
            f"path escapes the workspace: {relative!r}. Only files inside "
            f"your workspace ({root}) are reachable; use a relative path.")
    if is_sensitive(target):
        raise ValueError(f"refused: {target.name} looks like a secret and is off limits")
    # A path THROUGH a skipped/bookkeeping dir is still allowed (the model
    # may need .seymour/artifacts/…); only secret names are refused.
    return target


def display(path: Path) -> str:
    """A path as the model should see it: workspace-relative."""
    try:
        return str(path.resolve().relative_to(workspace())) or "."
    except ValueError:
        return str(path)
