"""Add-ons and the safety barrier: one folder each, snapshots, revert.

**Ubuntu, not Arch.** Seymour ships working, batteries included. An
add-on extends it without becoming it: a folder under
~/.seymour/addons/<name>/ that may hold

    addon.json      {"name", "description", "version"}       (optional)
    skills/<x>/     SKILL.md folders, loaded like ~/.seymour/skills
    mcp.json        {"mcpServers": {...}} — servers to mount (Claude
                    Code's shape, the same one ~/.seymour/mcp.json uses)
    preset.json     {"inference": {...}, "engine": {...}} — settings the
                    add-on recommends; applied only when the person
                    clicks "apply" in Settings, never silently
    README.md

Delete the folder in Finder and Seymour is back to what it was: nothing
is registered anywhere else, and the loaders below simply find one
folder fewer. That is the whole architecture, on purpose — no plugin
kernel, no hooks into the executor, no way for an add-on to replace a
built-in.

**Reverting is a first-class feature.** Every add-on write (the Creator
tool, the Settings card) takes a SNAPSHOT first: a JSON file under
~/.seymour/snapshots/<id>.json holding the add-ons' files (text), the
inference and engine settings, and the enabled/disabled state of skills
and MCP servers — everything a Creator-mode experiment can change. A
snapshot is small (add-ons are text) and restoring one rewrites exactly
that state: `python -m seymour.revert --to <id>`, `--base` (no add-ons,
factory settings), or the Settings → Add-ons card. The workspace's own
files are NOT part of a snapshot: those belong to the person and git.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from seymour.config import settings

logger = logging.getLogger(__name__)

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_SNAPSHOTS = 30
# What a snapshot captures of the settings tables (app_state keys).
_STATE_PREFIXES = ("inference_", "engine_", "skills_disabled", "mcp_", "addons_")


def root() -> Path:
    path = settings.data_dir / "addons"
    path.mkdir(parents=True, exist_ok=True)
    return path


def snapshots_dir() -> Path:
    path = settings.data_dir / "snapshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---- Discovery ------------------------------------------------------------------

def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _disabled() -> set[str]:
    from seymour.db import get_state
    try:
        return set(json.loads(get_state("addons_disabled") or "[]"))
    except Exception:
        return set()


def describe(name: str) -> dict:
    """One add-on's manifest: what it contains, whether it is enabled."""
    folder = root() / name
    meta = _read_json(folder / "addon.json") or {}
    skills = sorted(p.parent.name for p in folder.glob("skills/*/SKILL.md"))
    mcp = _read_json(folder / "mcp.json") or {}
    preset = _read_json(folder / "preset.json") or {}
    files = sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())
    return {
        "name": name, "description": str(meta.get("description", "")), "version": str(meta.get("version", "")),
        "enabled": name not in _disabled(), "path": str(folder),
        "skills": skills, "mcp_servers": sorted((mcp.get("mcpServers") or {}).keys()),
        "preset": bool(preset), "files": files[:60],
    }


def listing() -> list[dict]:
    """Every add-on folder, enabled or not (a broken one stays visible so
    it can be deleted — dsh's rule for broken presets)."""
    out = []
    for folder in sorted(root().iterdir()):
        if folder.is_dir() and _NAME.match(folder.name):
            out.append(describe(folder.name))
    return out


def enabled_names() -> list[str]:
    return [a["name"] for a in listing() if a["enabled"]]


def set_enabled(name: str, enabled: bool) -> None:
    from seymour.db import set_state
    disabled = _disabled()
    (disabled.discard if enabled else disabled.add)(name)
    set_state("addons_disabled", json.dumps(sorted(disabled)))
    reload()


def skill_dirs() -> list[Path]:
    """The skills folders of enabled add-ons (skills.py scans these)."""
    return [root() / name / "skills" for name in enabled_names() if (root() / name / "skills").is_dir()]


def mcp_configs() -> list[tuple[str, dict]]:
    """(addon name, mcp.json dict) for enabled add-ons that ship one."""
    out = []
    for name in enabled_names():
        data = _read_json(root() / name / "mcp.json")
        if data and isinstance(data.get("mcpServers"), dict):
            out.append((name, data))
    return out


def preset(name: str) -> dict:
    return _read_json(root() / name / "preset.json") or {}


def reload() -> None:
    """After a change: rescan skills (cheap) and let MCP pick up its
    file-configured servers on its next reload (the manager owns the
    child processes; a hot reconnect is its call, done from Settings)."""
    try:
        from seymour import skills
        skills.refresh()
    except Exception:
        logger.debug("skills refresh after add-on change failed", exc_info=True)


def delete(name: str) -> bool:
    """Remove an add-on folder (after a snapshot)."""
    import shutil
    if not _NAME.match(name):
        return False
    folder = root() / name
    if not folder.is_dir():
        return False
    snapshot(reason=f"before deleting add-on {name}")
    shutil.rmtree(folder)
    reload()
    return True


# ---- Snapshots and revert ----------------------------------------------------------

def _state_capture() -> dict:
    """The app_state rows a snapshot restores (settings, not history)."""
    from seymour.db import AppState, SessionLocal
    with SessionLocal() as db:
        rows = db.query(AppState).all()
        return {r.key: r.value for r in rows if r.key.startswith(_STATE_PREFIXES)}


def snapshot(reason: str = "") -> dict:
    """Capture add-ons + settings now; returns {id, path, files, reason}."""
    files: dict[str, str] = {}
    base = root()
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.stat().st_size <= 2_000_000:
            try:
                files[str(path.relative_to(base))] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
    snap_id = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    # Two snapshots inside one millisecond (a revert takes its undo
    # snapshot right after the one it restores — measured 2026-09-16 in
    # the test suite) must not share a file: the later one would
    # overwrite the earlier, and the revert would "restore" the present.
    while (snapshots_dir() / f"{snap_id}.json").exists():
        snap_id += "x"
    record = {"id": snap_id, "taken_at": time.time(), "reason": reason,
              "files": files, "state": _state_capture()}
    target = snapshots_dir() / f"{snap_id}.json"
    target.write_text(json.dumps(record, indent=1), encoding="utf-8")
    # Bounded: the oldest go (a snapshot is a safety net, not an archive).
    old = sorted(snapshots_dir().glob("*.json"))
    for extra in old[:-MAX_SNAPSHOTS]:
        extra.unlink(missing_ok=True)
    logger.info("snapshot %s taken (%s): %d files", snap_id, reason, len(files))
    return {"id": snap_id, "path": str(target), "files": len(files), "reason": reason}


def list_snapshots() -> list[dict]:
    out = []
    for path in sorted(snapshots_dir().glob("*.json"), reverse=True):
        data = _read_json(path)
        if data:
            out.append({"id": data.get("id", path.stem), "taken_at": data.get("taken_at", 0),
                        "reason": data.get("reason", ""), "files": len(data.get("files", {}))})
    return out


def _restore_state(state: dict, base: bool) -> None:
    """Rewrite the settings rows: a snapshot's values, or factory (delete)."""
    from seymour.db import AppState, SessionLocal
    with SessionLocal() as db:
        for row in db.query(AppState).all():
            if row.key.startswith(_STATE_PREFIXES):
                db.delete(row)
        if not base:
            for key, value in state.items():
                db.add(AppState(key=key, value=value))
        db.commit()


def revert(snap_id: str | None = None, *, base: bool = False) -> dict:
    """Return to a snapshot (or to base Seymour: no add-ons, factory
    settings). A snapshot of the CURRENT state is taken first, so a
    revert is itself revertible."""
    import shutil
    before = snapshot(reason="before revert" + (f" to {snap_id}" if snap_id else " to base"))
    record = None
    if not base:
        if not snap_id:
            raise ValueError("a snapshot id is required (or base=True)")
        path = snapshots_dir() / f"{snap_id}.json"
        record = _read_json(path)
        if record is None:
            raise FileNotFoundError(f"no snapshot {snap_id}")
    # Add-on folders: wipe, then rewrite the snapshot's files.
    for folder in root().iterdir():
        if folder.is_dir():
            shutil.rmtree(folder)
        elif folder.is_file():
            folder.unlink()
    written = 0
    if record is not None:
        for rel, text in record.get("files", {}).items():
            target = root() / rel
            if ".." in Path(rel).parts:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            written += 1
    _restore_state(record.get("state", {}) if record else {}, base=base)
    reload()
    logger.info("reverted to %s (%d files); the state before is snapshot %s",
                snap_id or "base", written, before["id"])
    return {"reverted_to": snap_id or "base", "files": written, "undo_snapshot": before["id"]}
