"""Serve files from the agent's workspace to the browser — for the
document viewer to open what a run produced (an HTML app, a PDF, a
report) without a download step.

Confinement is the tools' own: `paths.resolve` refuses anything outside
the workspace or secret-shaped. HTML is served with a sandboxing CSP so
even a direct navigation runs it without network access or access to the
app's origin — the viewer additionally puts it in a sandboxed iframe.
"""

import mimetypes

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from seymour import tools
from seymour.tools import files, paths

router = APIRouter(prefix="/api/workspace")


_HTML_CSP = (
    # The produced page may run its own scripts (that is the point of an
    # HTML app) but reaches nothing: no network, no parent origin.
    "sandbox allow-scripts allow-pointer-lock allow-modals; "
    "default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'unsafe-inline'; img-src data: blob:; font-src data:; "
    "media-src data: blob:")


@router.get("/file")
async def file(path: str, probe: str | None = None, seconds: int = 3, root: str | None = None):
    """One workspace file, by workspace-relative path. With `probe=<id>`
    an HTML page is served with check_page's reporting shim injected
    (see tools/probe.py) — only the hidden probe iframe asks for that.
    `root` names the session's workspace (the default folder without)."""
    token = _root_scope(root)
    try:
        target = paths.resolve(path)
        # The workspace-relative name, computed INSIDE the root scope: the
        # probe's pending path was recorded the same way by the tool, and
        # comparing it against a display() taken after the reset (the
        # default folder's view of an absolute path) never matched — so a
        # page in a session workspace was served WITHOUT the reporting
        # shim and "never reported" (measured 2026-09-16, 23 probes).
        shown = paths.display(target)
    except ValueError as error:
        paths.reset_root(token)
        raise HTTPException(404, str(error))
    paths.reset_root(token)
    if not target.is_file():
        raise HTTPException(404, f"no such file: {path}")
    media, _ = mimetypes.guess_type(target.name)
    media = media or "application/octet-stream"
    headers = {}
    if media in ("text/html", "application/xhtml+xml"):
        headers["Content-Security-Policy"] = _HTML_CSP
        if probe:
            from seymour.tools import probe as probe_tool
            if probe_tool.pending_path(probe) != shown:
                # An id is issued for ONE file by a running check_page call;
                # anything else gets the plain page, no shim.
                return FileResponse(target, media_type=media, headers=headers)
            html = target.read_text(encoding="utf-8", errors="replace")
            # Stricter for a probe: no modals (alert() would block the
            # observation) and no pointer lock; scripts still run.
            headers["Content-Security-Policy"] = _HTML_CSP.replace(
                " allow-pointer-lock allow-modals", "")
            return HTMLResponse(probe_tool.inject_shim(html, probe, max(1, min(seconds, probe_tool.MAX_SECONDS))),
                                headers=headers)
    return FileResponse(target, media_type=media, headers=headers)


@router.post("/probe/{probe_id}")
async def probe_report(probe_id: str, report: dict):
    """The open tab reports what a probed page did; the waiting
    check_page call receives it. Untrusted text — the tool wraps it."""
    from seymour.tools import probe as probe_tool
    return {"delivered": probe_tool.resolve(probe_id, report)}


# --------------------------------------------------------------------------- #
#  The Code workspace: what the editor view reads, writes and runs.           #
# --------------------------------------------------------------------------- #
#
# Why these exist (2026-09-03): Nick watched a page being generated as a
# bare "…" and had "no idea what was being generated … no dedicated code
# editor where Seymour can test and edit code". The Code view needs the
# same four things the model's tools have — list, read, write, run — over
# the same confined workspace, with one extra rule: a person's save and
# the model's edit must never silently clobber each other. The content
# TAG (files.compute_tag) is that rule: a write may carry the tag it
# last saw and is refused with 409 when the file moved on. The model's
# edit_lines already refuses on a stale tag, so a human save simply makes
# the model re-read — no shared lock, no lost work either way.

MAX_TREE_ENTRIES = 2000


@router.get("/tree")
async def tree(root: str | None = None):
    """Every file under the workspace as a flat, sorted list of
    {path, size, kind} — the view builds the folders. Noise dirs
    (paths.SKIP_DIRS) and secret-shaped names are left out, exactly as
    the model's list_files leaves them out. `root` = the session's
    workspace; the Files panel follows the session, not a built-in
    project (the 2026-09-15 correction)."""
    token = _root_scope(root)
    paths.reset_root(token)
    root = paths.validate_root(root) if root else paths.workspace()
    out = []
    for entry in files._walk(root):
        if paths.is_sensitive(entry):
            continue
        rel = str(entry.relative_to(root))
        try:
            size = entry.stat().st_size
        except OSError:
            continue
        suffix = entry.suffix.lower()
        kind = ("html" if suffix in (".html", ".htm") else
                "code" if suffix in (".py", ".js", ".ts", ".css", ".json", ".sh", ".toml", ".yaml", ".yml") else
                "text" if suffix in (".md", ".txt", ".csv", ".tsv", "") else
                "doc" if suffix in (".pdf", ".docx", ".pptx", ".xlsx") else "other")
        out.append({"path": rel, "size": size, "kind": kind})
        if len(out) >= MAX_TREE_ENTRIES:
            break
    return {"root": str(root), "files": out, "truncated": len(out) >= MAX_TREE_ENTRIES}


@router.get("/read")
async def read(path: str, root: str | None = None):
    """A text file with its content tag — the same tag the model sees in
    read_file's [path#TAG] header, so the two views agree on 'current'."""
    token = _root_scope(root)
    try:
        target = paths.resolve(path)
        text = files._read_text(target)
        rel = paths.display(target)
    except ValueError as error:
        raise HTTPException(404 if "no such" in str(error) else 400, str(error))
    finally:
        paths.reset_root(token)
    return {"path": rel, "content": text,
            "tag": files.compute_tag(text), "lines": text.count("\n") + (0 if text.endswith("\n") or not text else 1)}


class WriteBody(BaseModel):
    path: str
    content: str
    expected_tag: str | None = None       # the tag the editor loaded; None = no check
    root: str | None = None               # the session's workspace


@router.post("/write")
async def write(body: WriteBody):
    """Save from the editor. With expected_tag, the save is refused (409)
    when the file no longer carries that tag — someone (the model, most
    likely) changed it meanwhile; the reply carries the current content
    so the person can merge instead of overwrite."""
    token = _root_scope(body.root)
    try:
        target = paths.resolve(body.path)
    except ValueError as error:
        paths.reset_root(token)
        raise HTTPException(400, str(error))
    paths.reset_root(token)
    if target.exists() and target.is_dir():
        raise HTTPException(400, f"{body.path} is a directory")
    current = files._read_text(target) if target.exists() else ""
    current_tag = files.compute_tag(current) if target.exists() else None
    if body.expected_tag is not None and current_tag is not None and body.expected_tag != current_tag:
        raise HTTPException(409, {"message": "the file changed since you opened it",
                                  "current_tag": current_tag, "current": current})
    files._write_text(target, body.content)
    return {"path": paths.display(target), "tag": files.compute_tag(body.content),
            "bytes": len(body.content.encode("utf-8"))}


class RunBody(BaseModel):
    command: str
    timeout_s: int | None = None
    root: str | None = None               # the session's workspace


@router.post("/run")
async def run(body: RunBody):
    """Run one command exactly as the model's run_command would: same
    sandbox, same workspace, same result text (exit code, head + tail,
    spill file). The person and the model see the same thing."""
    args = {"command": body.command}
    if body.timeout_s:
        args["timeout_s"] = body.timeout_s
    token = _root_scope(body.root)
    try:
        result = await tools.execute("run_command", args)
    finally:
        paths.reset_root(token)
    return {"result": result}


class RunToolBody(BaseModel):
    tool: str
    args: dict = {}
    root: str | None = None               # the session's workspace


@router.post("/run-tool")
async def run_tool(body: RunToolBody):
    """The Files panel invoking one of the model's READ-tier tools (check_page,
    read_file, grep…) or run_command, exactly as the model would — same
    registry, same result text. Write-tier tools are the editor's own
    Save; exec beyond run_command is not offered here."""
    tool = tools.TOOLS.get(body.tool)
    if tool is None or (tool.tier != "read" and body.tool != "run_command"):
        raise HTTPException(400, f"{body.tool} is not a tool the Files panel may run")
    token = _root_scope(body.root)
    try:
        return {"result": await tools.execute(body.tool, body.args)}
    finally:
        paths.reset_root(token)


# --------------------------------------------------------------------------- #
#  Workspace ROOTS (2026-09-15): the picker's memory, and browsing for one.   #
# --------------------------------------------------------------------------- #
# A session's workspace is chosen in the composer before its first message.
# The picker shows recent roots (validated each time — a moved folder is
# greyed, never hidden) and lets a person browse for a new one. Browsing
# is confined to the home folder; hidden folders are listed only on
# request; the secret folders never appear.

from pathlib import Path as _Path
from seymour import modes as _modes


@router.get("/roots")
async def roots():
    """Recent workspace roots, plus the default folder."""
    return {"recent": paths.recent_roots(), "default": str(paths.default_root()),
            "home": str(_Path.home())}


class RootBody(BaseModel):
    path: str


@router.post("/roots")
async def add_root(body: RootBody):
    """Validate a folder as a workspace root and remember it."""
    try:
        root = paths.validate_root(body.path)
    except ValueError as error:
        raise HTTPException(422, str(error))
    paths.remember_root(root)
    return {"path": str(root), "name": root.name}


@router.delete("/roots")
async def remove_root(path: str):
    paths.forget_root(path)
    return {"forgotten": path}


@router.get("/browse")
async def browse(path: str = "", hidden: bool = False):
    """Subfolders of a folder under the home directory (the picker's
    'add a new one' walk). Files are not listed — a root is a folder."""
    home = _Path.home().resolve()
    target = (_Path(path).expanduser().resolve() if path else home)
    if not target.is_relative_to(home) and target != home:
        raise HTTPException(400, "browsing is limited to your home folder")
    if not target.is_dir():
        raise HTTPException(404, "no such folder")
    entries = []
    try:
        for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or (entry.name.startswith(".") and not hidden):
                continue
            if any(entry.resolve() == (home / f).resolve() for f in paths.FORBIDDEN_ROOTS):
                continue
            entries.append({"name": entry.name, "path": str(entry)})
    except PermissionError:
        raise HTTPException(403, "that folder is not readable")
    parent = str(target.parent) if target != home and target.parent.is_relative_to(home) else ""
    return {"path": str(target), "parent": parent, "folders": entries[:500]}


# --------------------------------------------------------------------------- #
#  The @ picker's data: files and folders of a session's workspace, sessions #
# --------------------------------------------------------------------------- #

@router.get("/mentions")
async def mentions(root: str = "", dir: str = "", q: str = "", sessions: bool = True):
    """Entries of `dir` (workspace-relative) inside `root`, folders first,
    filtered by `q`; plus matching sessions when `sessions` is on. The
    keyboard contract (Tab enters a folder, Left goes up) is the
    client's; this only answers one level at a time."""
    out: dict = {"entries": [], "sessions": [], "dir": dir}
    if root:
        try:
            base = paths.validate_root(root)
        except ValueError:
            base = None
        if base is not None:
            token = paths.set_root(base)
            try:
                folder = paths.resolve(dir, allow_root=True) if dir else base
                if folder.is_dir():
                    rows = []
                    for entry in folder.iterdir():
                        if entry.name in paths.SKIP_DIRS or paths.is_sensitive(entry):
                            continue
                        if q and q.lower() not in entry.name.lower():
                            continue
                        rel = paths.display(entry)
                        rows.append({"name": entry.name, "path": rel, "kind": "folder" if entry.is_dir() else "file"})
                    rows.sort(key=lambda r: (r["kind"] != "folder", r["name"].lower()))
                    out["entries"] = rows[:300]
                    out["dir"] = paths.display(folder) if folder != base else ""
            except ValueError:
                pass
            finally:
                paths.reset_root(token)
    if sessions:
        from seymour.db import ChatSession, SessionLocal
        with SessionLocal() as db:
            rows = db.query(ChatSession).order_by(ChatSession.updated_at.desc()).limit(200).all()
            out["sessions"] = [{"id": s.id, "title": s.title, "mode": s.mode}
                               for s in rows if not q or q.lower() in s.title.lower()][:20]
    return out


# The tree/read/write routes above take an optional `root` (a validated
# workspace root); without one they serve the default folder, as before.
def _root_scope(root: str | None):
    """Enter a root for one request; returns the token to reset."""
    if not root:
        return paths.set_root(None)
    try:
        return paths.set_root(paths.validate_root(root))
    except ValueError as error:
        raise HTTPException(422, str(error))
