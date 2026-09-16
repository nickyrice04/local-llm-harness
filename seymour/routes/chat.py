"""Chat: the command center — one composer, six modes, one executor.

A SESSION (2026-09-15, the dsh-informed session model) is created with
its mode, workspace root, permission level and effort before the first
message, and its mode LOCKS once the model has produced anything. Every
message becomes a run through the one executor; the mode decides the
tool catalog, the permission level what the tools may do, the workspace
where they may do it, the effort how hard the model thinks.

What a message can carry besides text:

    /command …    the composer's slash commands (GET /api/commands lists
                  them): /compact, /goal, /clear-goal, /effort,
                  /permission, /help — handled here, before or instead
                  of a model call
    @path         a file or folder of the session's workspace, attached
                  as untrusted context (the picker inserts these)
    @session:<id> another conversation's condensed transcript, attached
                  the same way (dsh's session-reference)
    attachments   upload ids (POST /api/upload): documents as guard-
                  wrapped text, images as data URIs when the model can
                  see (measured by the handshake, never assumed)

The SSE contract with the browser:

    data: {"run_id": …}         first — the run to cancel / re-attach to
    data: {"session_id": …}     names a new conversation
    data: {"tool": {…}}         the model is using a tool
    data: {"delta": …}          per visible token fragment
    data: {"stats": {…}}        the reply's telemetry, once, before DONE
    data: [DONE]                done
    data: {"error": …}          on failure
"""

import asyncio
import json
import logging
import re
import uuid
from datetime import date

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from seymour import inference, live_runs, modes, runtime, session_stats
from seymour.agent.discrete import discrete
from seymour.db import ChatSession, Message, Run, RunEvent, SessionLocal, Upload, utcnow
from seymour.engine.adapter import GenerationRequest
from seymour.events import bus
from seymour.guard import untrusted_context_message
from seymour.memory import lessons as lesson_store
from seymour.memory.store import format_for_prompt, increment_uses, retrieve
from seymour.persona.soul import get_soul
from seymour.prompts import load
from seymour.research import research
from seymour.run_executor import policy_for, render_catalog_for, stream_chat_run
from seymour.scheduler.tiers import Tier
from seymour.tools import paths as tool_paths

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

# The slash commands (dsh's command-* packages, re-expressed). "where"
# says who handles it: the server (here) or the composer (client-side:
# /new, /export, /feedback). The list is served so the composer's menu
# and this router never disagree.
COMMANDS: list[dict] = [
    {"name": "compact", "usage": "/compact [message]", "where": "server",
     "description": "compact the conversation's context now (before answering the message, if any)"},
    {"name": "goal", "usage": "/goal <text>", "where": "server",
     "description": "set a standing goal the model is reminded of on every turn until /clear-goal"},
    {"name": "clear-goal", "usage": "/clear-goal", "where": "server", "description": "remove the standing goal"},
    {"name": "effort", "usage": "/effort off|low|medium|xhigh", "where": "server",
     "description": "change this session's thinking effort"},
    {"name": "permission", "usage": "/permission read|workspace_write|full", "where": "server",
     "description": "change this session's permission level"},
    {"name": "help", "usage": "/help", "where": "server", "description": "list the commands"},
    {"name": "new", "usage": "/new", "where": "client", "description": "start a new session"},
    {"name": "export", "usage": "/export", "where": "client", "description": "download this session's log (JSONL)"},
    {"name": "feedback", "usage": "/feedback [note]", "where": "client", "description": "rate the last reply"},
]
# `@"a path with spaces"`, `@path/to/file`, `@session:<id>`.
_MENTION = re.compile(r'@(?:"([^"]+)"|(session:[A-Za-z0-9-]+)|([^\s@"]+))')
MENTION_FILE_CHARS = 16_000
MENTION_SESSION_MESSAGES = 12
MENTION_SESSION_CHARS = 400
MAX_MENTIONS = 6


class ChatRequest(BaseModel):
    """One composer submit. Pydantic validates the shape (missing message
    = clear 422); everything else has safe defaults."""

    session_id: str | None = None
    message: str
    # The session settings: a NEW session takes all four; an existing one
    # may change permission and effort any time, mode and workspace only
    # while unlocked (the route says so with a 409 otherwise).
    mode: str | None = None
    workspace: str | None = None
    permission: str | None = None
    effort: str | None = None
    attachments: list[str] = []           # Upload ids from POST /api/upload
    # This message's inference overrides (quick toggles); they layer on
    # the saved settings for this run only and are recorded in the trace.
    inference: dict | None = None


async def _generate_title(session_id: str, first_message: str) -> None:
    """Give a new conversation a real title — quietly, at Tier 3.
    Fire-and-forget: a failed title costs nothing (the fallback truncation
    is already in place)."""
    request = GenerationRequest(
        messages=[{"role": "user", "content": load("title", message=first_message[:500])}],
        max_tokens=24, temperature=0.1, template_kwargs={"enable_thinking": False})
    try:
        title = await runtime.scheduler.complete(Tier.BACKGROUND_AGENT, request, label="chat:title")
        title = title.strip().strip('"')[:80]
        if title:
            with SessionLocal() as db:
                session = db.get(ChatSession, session_id)
                if session:
                    session.title = title
                    db.commit()
            bus.publish("chat", "title", session_id=session_id, title=title)
    except Exception:
        logger.debug("title generation skipped", exc_info=True)


def _vision_reason() -> str:
    """WHY images can't be seen right now — the exact, actionable truth,
    diagnosed from the engine's REAL state (never guessed from a name)."""
    engine = runtime.engine
    model_path = getattr(engine, "model_path", None)
    mmproj = (sorted(model_path.parent.glob("*mmproj*.gguf")) if model_path and not model_path.is_dir() else [])
    if mmproj and getattr(engine, "external", False):
        return ("The running llama-server was started by hand without its vision adapter. "
                f"Unload and Load the model in the Models tab so Seymour relaunches it with {mmproj[0].name}.")
    if model_path is not None and model_path.is_dir():
        return "The MLX server is serving text only; images are not decoded on this engine."
    if not mmproj:
        name = model_path.name if model_path else "the loaded model"
        return (f"No vision projector (an *mmproj*.gguf file) exists next to {name} — these weights "
                f"alone are text-only. Download the matching mmproj file into the same folder, then reload.")
    return "The engine reports no vision projector loaded."


def _load_attachments(ids: list[str]) -> list[Upload]:
    """Resolve attachment ids to rows (unknown ids are simply skipped)."""
    if not ids:
        return []
    with SessionLocal() as db:
        rows = db.query(Upload).filter(Upload.id.in_(ids[:8])).all()
    by_id = {r.id: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def _image_content(uploads: list[Upload], message: str) -> list[dict]:
    """The OpenAI-style content array for a vision request."""
    import base64
    from seymour.config import settings
    content: list[dict] = [{"type": "text", "text": message}]
    for upload in uploads:
        path = settings.uploads_dir / upload.filename
        try:
            encoded = base64.b64encode(path.read_bytes()).decode()
        except OSError:
            continue
        mime = upload.mime or "image/png"
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}})
    return content


# ---- Slash commands and @ mentions --------------------------------------------

def _goal_key(session_id: str) -> str:
    return f"session_goal:{session_id}"


def _pending_compact_key(session_id: str) -> str:
    return f"session_compact_next:{session_id}"


def parse_command(message: str) -> tuple[str | None, str]:
    """('compact', 'rest of the message') for a leading /command; (None,
    message) otherwise. A path like /Users/x is not a command."""
    text = message.strip()
    match = re.match(r"^/([a-z][a-z-]*)(?:\s+|$)(.*)$", text, re.DOTALL)
    if not match:
        return None, message
    name = match.group(1)
    if name not in {c["name"] for c in COMMANDS}:
        return None, message
    return name, match.group(2).strip()


def resolve_mentions(message: str, workspace: str) -> list[dict]:
    """Every @mention in the message → a guard-wrapped context message.
    Files and folders resolve against the session's workspace (none
    without one); sessions by id. Bounded: MAX_MENTIONS, and each file
    excerpted to MENTION_FILE_CHARS."""
    out: list[dict] = []
    seen: set[str] = set()
    for match in _MENTION.finditer(message):
        target = match.group(1) or match.group(2) or match.group(3) or ""
        target = target.rstrip(".,;:!?)")
        if not target or target in seen or len(out) >= MAX_MENTIONS:
            continue
        seen.add(target)
        if target.startswith("session:"):
            out.extend(_session_mention(target[len("session:"):]))
            continue
        if not workspace:
            continue                                  # no workspace: @path is plain text
        token = tool_paths.set_root(workspace)
        try:
            path = tool_paths.resolve(target)
        except ValueError:
            tool_paths.reset_root(token)
            continue
        try:
            if path.is_dir():
                names = sorted(p.name + ("/" if p.is_dir() else "") for p in path.iterdir()
                               if p.name not in tool_paths.SKIP_DIRS and not tool_paths.is_sensitive(p))[:200]
                out.append(untrusted_context_message(f"folder @{tool_paths.display(path)}", "\n".join(names) or "(empty)"))
            elif path.is_file():
                from seymour.tools.files import _read_text
                try:
                    text = _read_text(path)
                except ValueError as error:
                    text = f"(not readable as text: {error})"
                cut = ""
                if len(text) > MENTION_FILE_CHARS:
                    cut = f"\n[… cut at {MENTION_FILE_CHARS:,} of {len(text):,} chars — read_file for the rest]"
                    text = text[:MENTION_FILE_CHARS]
                out.append(untrusted_context_message(f"file @{tool_paths.display(path)}", text + cut))
        finally:
            tool_paths.reset_root(token)
    return out


def _session_mention(session_id: str) -> list[dict]:
    """Another conversation's condensed tail as context (dsh's
    session-reference 'recall' form): role-labelled, bounded."""
    with SessionLocal() as db:
        session = db.get(ChatSession, session_id)
        if session is None:
            return []
        rows = session.messages[-MENTION_SESSION_MESSAGES:]
        text = "\n".join(f"[{m.role}] {m.content[:MENTION_SESSION_CHARS]}"
                         + ("…" if len(m.content) > MENTION_SESSION_CHARS else "") for m in rows)
        title = session.title
    return [untrusted_context_message(f"session @{title[:60]} ({session_id[:8]})",
                                      text or "(no messages)")]


def _local_reply(session_id: str, text: str, is_new: bool = False):
    """A reply Seymour makes WITHOUT the model (a command's answer),
    persisted like any assistant message and streamed in the same
    frames the client already understands."""
    with SessionLocal() as db:
        db.add(Message(session_id=session_id, role="assistant", content=text))
        session = db.get(ChatSession, session_id)
        if session:
            session.updated_at = utcnow()
        db.commit()

    async def frames():
        yield "data: " + json.dumps({"session_id": session_id}) + "\n\n"
        yield "data: " + json.dumps({"delta": text}) + "\n\n"
        yield "data: " + json.dumps({"stats": {"local": True}}) + "\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(frames(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _help_text() -> str:
    lines = ["Commands:"]
    for c in COMMANDS:
        lines.append(f"- `{c['usage']}` — {c['description']}")
    lines.append("\nType `@` to attach a file, folder or another session as context.")
    return "\n".join(lines)


# ---- The endpoint -----------------------------------------------------------------

@router.post("/chat")
async def chat(req: ChatRequest):
    """The main endpoint: settle the session, handle commands, resolve
    mentions, assemble the prompt, hand the run to the ONE executor."""
    if runtime.scheduler is None:
        raise HTTPException(503, "No model is loaded yet — download or activate one in the Models tab.")
    from seymour.db import get_state, set_state

    # A busy session is refused BEFORE anything is persisted (the old
    # order saved a dangling user turn first).
    if req.session_id:
        live_existing = live_runs.by_session(req.session_id)
        if live_existing and not live_existing.done:
            raise HTTPException(409, "this conversation already has a run in progress — stop it or wait")
    command, rest = parse_command(req.message)
    uploads = _load_attachments(req.attachments)
    display_message = req.message
    for upload in uploads:
        display_message += f"\n[attached: {upload.original_name}]"

    # --- 1. Find or create the conversation; settle its settings -----------
    def persist_user_turn() -> tuple[ChatSession, bool, list[dict]]:
        with SessionLocal() as db:
            if req.session_id:
                session = db.get(ChatSession, req.session_id)
                if session is None:
                    raise HTTPException(404, "session not found")
                is_new = False
                # Mode and workspace change only while UNLOCKED (the tool
                # set is part of the log's meaning once output exists).
                if req.mode and modes.get(req.mode).id != session.mode:
                    if session.locked:
                        raise HTTPException(409, "this session's mode is locked — start a new session to change it")
                    session.mode = modes.get(req.mode).id
                if req.workspace is not None and req.workspace != session.workspace:
                    if session.locked:
                        raise HTTPException(409, "this session's workspace is locked — start a new session to change it")
                    session.workspace = str(tool_paths.validate_root(req.workspace)) if req.workspace else ""
            else:
                mode = modes.get(req.mode)
                session = ChatSession(id=str(uuid.uuid4()), title=req.message[:60], mode=mode.id,
                                      permission=modes.permission(req.permission), effort=modes.effort(req.effort))
                if req.workspace:
                    session.workspace = str(tool_paths.validate_root(req.workspace))
                db.add(session)
                is_new = True
            # Permission and effort may change any time (they are not
            # part of the logged tool set; each run records its own).
            if req.permission:
                session.permission = modes.permission(req.permission)
            if req.effort:
                session.effort = modes.effort(req.effort)
            mode = modes.get(session.mode)
            if mode.needs_workspace and not session.workspace:
                raise HTTPException(422, f"{mode.name} mode needs a workspace folder — choose one first")
            if session.workspace and not tool_paths.validate_root(session.workspace):
                raise HTTPException(422, "the session's workspace folder is gone")
            if session.workspace:
                tool_paths.remember_root(session.workspace)
            db.add(Message(session_id=session.id, role="user", content=display_message))
            session.updated_at = utcnow()
            if runtime.caps and not session.model_id:
                session.model_id = runtime.caps.model_id
            db.commit()
            history = [{"role": m.role, "content": m.content}
                       for m in db.get(ChatSession, session.id).messages]
            db.refresh(session)
            db.expunge(session)
            return session, is_new, history

    try:
        session, is_new, history = await asyncio.to_thread(persist_user_turn)
    except ValueError as error:
        raise HTTPException(422, str(error))
    session_id = session.id
    mode = modes.get(session.mode)

    # --- 2. Commands the server answers itself --------------------------------
    force_compact = get_state(_pending_compact_key(session_id)) == "yes"
    if command == "help":
        return _local_reply(session_id, _help_text(), is_new)
    if command == "goal":
        if not rest:
            return _local_reply(session_id, "Usage: /goal <what to keep working toward>", is_new)
        set_state(_goal_key(session_id), rest[:2000])
        return _local_reply(session_id, f"Goal set — every turn will be reminded of it until /clear-goal:\n\n> {rest[:2000]}", is_new)
    if command == "clear-goal":
        set_state(_goal_key(session_id), "")
        return _local_reply(session_id, "Goal cleared.", is_new)
    if command == "effort":
        level = modes.effort(rest) if rest in modes.EFFORTS else None
        if level is None:
            return _local_reply(session_id, "Usage: /effort off | low | medium | xhigh", is_new)
        with SessionLocal() as db:
            row = db.get(ChatSession, session_id); row.effort = level; db.commit()
        return _local_reply(session_id, f"Effort is now {level} for this session.", is_new)
    if command == "permission":
        if rest not in modes.PERMISSIONS:
            return _local_reply(session_id, "Usage: /permission read | workspace_write | full", is_new)
        with SessionLocal() as db:
            row = db.get(ChatSession, session_id); row.permission = rest; db.commit()
        return _local_reply(session_id, f"Permission is now {modes.PERMISSIONS[rest]['name']} for this session.", is_new)
    if command == "compact":
        if not rest:
            set_state(_pending_compact_key(session_id), "yes")
            return _local_reply(session_id, "The context will be compacted before the next reply.", is_new)
        force_compact = True
        req.message = rest
    if force_compact:
        set_state(_pending_compact_key(session_id), "")
    goal = get_state(_goal_key(session_id)) or ""

    # --- 3. Assemble the prompt with cache-friendly ordering -------------------
    with SessionLocal() as db:
        row = db.get(ChatSession, session_id)
        db.refresh(row); db.expunge(row)
    policy = policy_for(row, force_compact=force_compact, goal=goal)
    # The system prompt: soul + the MODE's rules + its tool catalog.
    # STABLE across the session's turns (the cache rule); PTC's carries
    # the SDK reference, itself static per (mode, permission).
    tokens = {"soul": get_soul(), "tools": render_catalog_for(policy)}
    if mode.prompt == "ptc_system":
        from seymour.tools import ptc
        tokens["sdk"] = ptc.render_sdk(policy.permission)
    messages: list[dict] = [{"role": "system", "content": load(mode.prompt, **tokens)}]
    inf = inference.current({"effort": policy.effort, **(req.inference or {})})
    messages += inference.budget_history(history[:-1], inf.history_tokens)
    # The changing tail: the date, the workspace, the goal, the lessons,
    # the memories, the mentions, the documents — then the request.
    tail = (f"(Context: today's date is {date.today().strftime('%B %d, %Y')}. Your training data ends "
            f"well before this — for anything that happened since, search rather than guess.")
    if policy.workspace:
        tail += f" Your workspace is {policy.workspace} — all paths are relative to it."
    if goal:
        tail += f"\nStanding goal from your person (/goal): {goal}"
    tail += ")"
    messages.append({"role": "user", "content": tail})
    memories = await retrieve(req.message)
    if memories:
        learned = [m for m in memories if m.get("kind") == "lesson"]
        facts = [m for m in memories if m.get("kind") != "lesson"]
        if facts:
            messages.append(untrusted_context_message("seymour memory", format_for_prompt(facts)))
        if learned:
            messages.append({"role": "user", "content": lesson_store.format_for_prompt(learned)})
        await asyncio.to_thread(increment_uses, [m["id"] for m in facts + learned[:lesson_store.MAX_INJECTED]])
    messages += resolve_mentions(req.message, policy.workspace)
    for doc in (u for u in uploads if u.kind == "document"):
        messages.append(untrusted_context_message(f"attached document: {doc.original_name}", doc.text))
    images = [u for u in uploads if u.kind == "image"]
    vision = bool(runtime.caps and runtime.caps.supports_vision)
    vision_notice: str | None = None
    if images and vision:
        messages.append({"role": "user", "content": _image_content(images, req.message)})
    elif images:
        vision_notice = _vision_reason()
        names = ", ".join(u.original_name for u in images)
        messages.append({"role": "user", "content": (
            f"(Note: I attached image(s) — {names} — but this engine cannot see images. "
            f"Say so briefly and answer what you can from text.)\n{req.message}")})
    else:
        messages.append({"role": "user", "content": req.message})

    # --- 4. Hand the run to the ONE executor (detached) ---------------------------
    live_existing = live_runs.by_session(session_id)
    if live_existing and not live_existing.done:
        raise HTTPException(409, "this conversation already has a run in progress — stop it or wait")
    live = live_runs.start(session_id, stream_chat_run(
        session_id, messages, req.message, is_new, history,
        notice=vision_notice, overrides=req.inference, policy=policy))

    async def event_stream():
        async for frame in live_runs.follow(live):
            yield "data: [DONE]\n\n" if frame.get("done") else f"data: {json.dumps(frame)}\n\n"
    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---- Modes, commands ------------------------------------------------------------------

@router.get("/modes")
async def list_modes():
    """The composer's menus: modes (with the workspace rule each states),
    the three permission levels, the four efforts, and the defaults."""
    return {"modes": modes.listing(),
            "permissions": [{"id": k, **v} for k, v in modes.PERMISSIONS.items()],
            "efforts": list(modes.EFFORTS),
            "defaults": {"mode": modes.DEFAULT_MODE, "permission": modes.DEFAULT_PERMISSION,
                         "effort": modes.effort(inference.current().effort)}}


@router.get("/commands")
async def list_commands():
    return {"commands": COMMANDS}


# ---- Sessions -----------------------------------------------------------------------------

def _live_run_id(session_id: str) -> str | None:
    live = live_runs.by_session(session_id)
    return live.run_id if live and not live.done else None


def _live_labels() -> str:
    if not runtime.scheduler:
        return ""
    return " ".join(t["label"] for t in runtime.scheduler.snapshot()["active"])


def _session_row(s: ChatSession, live_labels: str) -> dict:
    return {
        "id": s.id, "title": s.title, "kind": s.kind or "chat",
        "mode": s.mode or "standard", "workspace": s.workspace or "",
        "permission": s.permission or modes.DEFAULT_PERMISSION, "effort": s.effort or modes.DEFAULT_EFFORT,
        "locked": bool(s.locked), "model_id": s.model_id or "", "branched_from": s.branched_from or "",
        "active": (s.id[:8] in live_labels or bool(s.job_id) and s.job_id[:8] in live_labels
                   or _live_run_id(s.id) is not None),
        "updated_at": s.updated_at.isoformat() if s.updated_at else "",
    }


@router.get("/sessions")
async def list_sessions():
    """The sidebar's data: every conversation, newest activity first."""
    live_labels = _live_labels()

    def read() -> list[dict]:
        with SessionLocal() as db:
            sessions = db.query(ChatSession).order_by(ChatSession.updated_at.desc()).limit(200).all()
            return [_session_row(s, live_labels) for s in sessions]
    return await asyncio.to_thread(read)


@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    """One conversation's full history and settings."""
    live_labels = _live_labels()

    def read() -> dict:
        with SessionLocal() as db:
            session = db.get(ChatSession, session_id)
            if session is None:
                raise HTTPException(404, "session not found")
            from seymour.db import get_state
            row = _session_row(session, live_labels)
            row.update({
                "job_id": session.job_id or "",
                "live_run_id": _live_run_id(session.id) or "",
                "goal": get_state(_goal_key(session_id)) or "",
                "messages": [{"role": m.role, "content": m.content, "run_id": m.run_id or "",
                              "at": m.created_at.isoformat() if m.created_at else ""}
                             for m in session.messages],
            })
            return row
    return await asyncio.to_thread(read)


class SessionPatch(BaseModel):
    title: str | None = None
    mode: str | None = None
    workspace: str | None = None
    permission: str | None = None
    effort: str | None = None


@router.patch("/sessions/{session_id}")
async def patch_session(session_id: str, body: SessionPatch):
    """Change a session's settings: title any time, permission and effort
    any time, mode and workspace only while UNLOCKED."""
    def write() -> dict:
        with SessionLocal() as db:
            session = db.get(ChatSession, session_id)
            if session is None:
                raise HTTPException(404, "session not found")
            if body.title is not None:
                session.title = body.title.strip()[:80] or session.title
            if body.mode is not None and modes.get(body.mode).id != session.mode:
                if session.locked:
                    raise HTTPException(409, "mode is locked — start a new session to change it")
                session.mode = modes.get(body.mode).id
            if body.workspace is not None and body.workspace != session.workspace:
                if session.locked:
                    raise HTTPException(409, "workspace is locked — start a new session to change it")
                try:
                    session.workspace = str(tool_paths.validate_root(body.workspace)) if body.workspace else ""
                except ValueError as error:
                    raise HTTPException(422, str(error))
            if body.permission is not None:
                session.permission = modes.permission(body.permission)
            if body.effort is not None:
                session.effort = modes.effort(body.effort)
            db.commit()
            db.refresh(session)
            return _session_row(session, _live_labels())
    return await asyncio.to_thread(write)


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str):
    """Delete a conversation (messages cascade). Its live work is
    cancelled and AWAITED first; a failure blocks the delete."""
    try:
        live = live_runs.by_session(session_id)
        if live and live.run_id:
            await live_runs.cancel(live.run_id)
        await research.cancel_session(session_id)
        await discrete.cancel_session(session_id)
    except Exception as error:
        logger.exception("could not stop the conversation's running work")
        raise HTTPException(409, f"could not stop this conversation's running work ({error}) — nothing was deleted")

    def drop() -> None:
        with SessionLocal() as db:
            session = db.get(ChatSession, session_id)
            if session is None:
                raise HTTPException(404, "session not found")
            db.delete(session)
            db.commit()
    await asyncio.to_thread(drop)
    return {"deleted": session_id}


def _session_runs(db, session_id: str) -> list[Run]:
    return db.query(Run).filter_by(session_id=session_id).order_by(Run.created_at.asc()).all()


def _events_of(run: Run) -> list[dict]:
    return [{"seq": e.seq, "type": e.type, "at": e.created_at.isoformat(),
             "data": json.loads(e.data) if e.data else {}} for e in run.events]


@router.get("/sessions/{session_id}/stats")
async def session_statistics(session_id: str):
    """Session statistics + token usage + the context breakdown, folded
    from the session's run logs (seymour/session_stats.py)."""
    def read() -> dict:
        with SessionLocal() as db:
            if db.get(ChatSession, session_id) is None:
                raise HTTPException(404, "session not found")
            runs = _session_runs(db, session_id)
            stats = session_stats.fold([_events_of(r) for r in runs])
            stats["runs"] = [{"id": r.id, "status": r.status, "created_at": r.created_at.isoformat(),
                              "stats": json.loads(r.stats) if r.stats else {}} for r in runs]
            return stats
    return await asyncio.to_thread(read)


@router.get("/sessions/{session_id}/trajectory")
async def session_trajectory(session_id: str):
    """Every run of the session with its full event log, in order — the
    Trajectory tab's data (one read of the append-only log)."""
    def read() -> dict:
        with SessionLocal() as db:
            session = db.get(ChatSession, session_id)
            if session is None:
                raise HTTPException(404, "session not found")
            runs = _session_runs(db, session_id)
            return {"session_id": session_id, "title": session.title, "mode": session.mode,
                    "runs": [{"id": r.id, "status": r.status, "preset": r.preset,
                              "created_at": r.created_at.isoformat(),
                              "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                              "stats": json.loads(r.stats) if r.stats else {},
                              "events": _events_of(r)} for r in runs]}
    return await asyncio.to_thread(read)


@router.get("/sessions/{session_id}/export")
async def export_session(session_id: str):
    """The whole session as JSONL: the header, every message, every run
    event (dsh's session-log export). Portable, greppable, diffable."""
    def read() -> str:
        with SessionLocal() as db:
            session = db.get(ChatSession, session_id)
            if session is None:
                raise HTTPException(404, "session not found")
            lines = [json.dumps({"type": "session", **_session_row(session, ""), "created_at": session.created_at.isoformat()})]
            for m in session.messages:
                lines.append(json.dumps({"type": "message", "role": m.role, "content": m.content,
                                         "run_id": m.run_id or "", "at": m.created_at.isoformat()}, ensure_ascii=False))
            for run in _session_runs(db, session_id):
                lines.append(json.dumps({"type": "run", "id": run.id, "status": run.status,
                                         "stats": json.loads(run.stats) if run.stats else {},
                                         "created_at": run.created_at.isoformat()}))
                for event in _events_of(run):
                    lines.append(json.dumps({"type": "event", "run_id": run.id, **event}, ensure_ascii=False))
            return "\n".join(lines) + "\n"
    body = await asyncio.to_thread(read)
    return PlainTextResponse(body, media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="session-{session_id[:8]}.jsonl"'})


class BranchBody(BaseModel):
    """Branch a NEW session off this one at a message index (inclusive)."""
    up_to: int


@router.post("/sessions/{session_id}/branch")
async def branch_session(session_id: str, body: BranchBody):
    """A new session with the same settings and the messages up to the
    chosen one copied — the point the person wants to continue from
    differently. The new session is UNLOCKED until its first output."""
    def write() -> dict:
        with SessionLocal() as db:
            source = db.get(ChatSession, session_id)
            if source is None:
                raise HTTPException(404, "session not found")
            rows = source.messages[: max(0, body.up_to) + 1]
            new = ChatSession(id=str(uuid.uuid4()), title=f"{source.title[:60]} (branch)",
                              mode=source.mode, workspace=source.workspace, permission=source.permission,
                              effort=source.effort, model_id=source.model_id, branched_from=source.id)
            db.add(new)
            for m in rows:
                db.add(Message(session_id=new.id, role=m.role, content=m.content, run_id=""))
            db.commit()
            return {"session_id": new.id, "messages": len(rows)}
    return await asyncio.to_thread(write)


class RateBody(BaseModel):
    """Thumbs on one assistant message (by index in the session)."""
    message_index: int
    rating: str                    # positive | negative
    note: str = ""


@router.post("/sessions/{session_id}/rate")
async def rate_message(session_id: str, body: RateBody):
    """Record the rating as a RunEvent on the reply's run and, for a
    down-vote or a note, distil ONE bounded lesson into memory (see
    memory/lessons.py). Returns what was learned, if anything."""
    if body.rating not in lesson_store.RATINGS:
        raise HTTPException(422, "rating must be positive or negative")

    def read() -> tuple[str, str, str]:
        with SessionLocal() as db:
            session = db.get(ChatSession, session_id)
            if session is None:
                raise HTTPException(404, "session not found")
            rows = session.messages
            if not 0 <= body.message_index < len(rows) or rows[body.message_index].role != "assistant":
                raise HTTPException(422, "that index is not an assistant message")
            reply = rows[body.message_index]
            request = next((m.content for m in reversed(rows[: body.message_index]) if m.role == "user"), "")
            return reply.run_id or "", reply.content, request
    run_id, reply_text, request_text = await asyncio.to_thread(read)
    recorded = bool(run_id) and await asyncio.to_thread(
        lesson_store.record_event, run_id, body.rating, body.note, body.message_index)
    learned = None
    if body.rating == "negative" or body.note.strip():
        learned = await lesson_store.distill(request_text, reply_text, body.rating, body.note)
    return {"recorded": recorded, "run_id": run_id, "learned": learned}
