"""The Desk is local and single-user. Only the browser makes decisions."""

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from seymour import desk, desktop, runtime
from seymour.config import settings
from seymour.db import AgentTask, SessionLocal
from seymour.models_manager import registry
from seymour.run_executor import needs_owner


def same_origin(request: Request, response: Response):
    host = request.headers.get("host", "")
    if not re.fullmatch(r"(127\.0\.0\.1|localhost|\[::1\])(:\d{1,5})?", host):
        raise HTTPException(403, "Desk requires loopback.")
    if request.method != "GET" and (
        request.headers.get("origin") != "http://" + host or
        request.headers.get("x-seymour-desk") != "owner"
    ):
        raise HTTPException(403, "Open Desk locally to make this decision.")
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/desk", dependencies=[Depends(same_origin)])
Agent = Literal["claude", "seymour", "codex"]


class Send(BaseModel):
    agents: list[Agent] = Field(min_length=1, max_length=3)
    prompt: str = Field(min_length=1, max_length=32000)
    parent: int | None = None
    confirmed_external: list[Agent] = Field(default_factory=list)


class Focus(BaseModel):
    address: str = Field(pattern=r"^0x[0-9a-fA-F]{1,16}$")


def pulse() -> dict:
    scheduler = runtime.scheduler.snapshot() if runtime.scheduler else {}
    with SessionLocal() as db:
        tasks = {row.status for row in db.query(AgentTask.status).filter(
            AgentTask.status.in_(["blocked", "running"]))}
    if "blocked" in tasks or needs_owner():
        state = "blocked"
    elif registry.changing_model():
        state = "loading"
    elif runtime.scheduler is None:
        state = "unloaded"
    elif "running" in tasks or scheduler.get("active"):
        state = "working"
    elif scheduler.get("queued") or scheduler.get("draining"):
        state = "waiting"
    else:
        state = "tea"
    return {"state": state, "mode": scheduler.get("mode"),
            "busy": len(scheduler.get("active", [])), "slots": scheduler.get("slots_total", 0)}


@router.get("/pulse")
async def state():
    return pulse()


@router.get("")
async def board():
    return {"turns": desk.history(), "agents": desk.providers(),
            "preview_model": getattr(runtime.engine, "preview_model", None),
            "pulse": pulse(), "palette": desktop.palette(), "desktop": settings.desktop}


@router.post("")
async def send(body: Send):
    names = body.agents
    if len(set(names)) != len(names) or not body.prompt.strip():
        raise HTTPException(422, "Select distinct agents and enter a task.")
    if sorted(body.confirmed_external) != sorted(set(names) - {"seymour"}):
        raise HTTPException(403, "Confirm every external destination before sending.")
    try:
        return {"ids": desk.dispatch(names, body.prompt, body.parent)}
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.post("/{key}/stop")
async def stop(key: int):
    return {"stopped": desk.stop(key)}


@router.delete("")
async def clear():
    try:
        desk.clear()
    except ValueError as error:
        raise HTTPException(409, str(error))
    return {"cleared": True}


@router.get("/windows")
async def windows():
    try:
        return await desktop.windows()
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.post("/focus")
async def focus(body: Focus):
    try:
        await desktop.focus(body.address)
    except ValueError as error:
        raise HTTPException(409, str(error))
    return {"focused": True}


@router.get("/apps")
async def apps():
    from seymour import native_apps
    return await native_apps.inventory()


@router.post("/apps/{name}/{action}")
async def activate_app(name: Literal["claude", "codex"], action: Literal["open", "here"],
                       request: Request):
    from seymour import native_apps
    if request.query_params or await request.body():
        raise HTTPException(422, "Opening an app takes no message or options.")
    try:
        return {"status": await native_apps.activate(name, action)}
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.get("/team-guide")
async def team_guide():
    from pathlib import Path
    from fastapi.responses import PlainTextResponse
    path = Path(__file__).resolve().parents[2] / "docs/team.md"
    if path.is_symlink() or not path.is_file():
        raise HTTPException(404, "See docs/team.md in the Seymour checkout.")
    return PlainTextResponse(path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})
