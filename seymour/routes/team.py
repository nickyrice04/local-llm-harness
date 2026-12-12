"""Local owner controls. The desktop clients have separate, narrower Unix sockets."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from seymour.routes.desk import same_origin
from seymour.team import team

router = APIRouter(prefix="/api/team", dependencies=[Depends(same_origin)])


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient: Literal["claude", "codex", "seymour"]
    text: str = Field(min_length=1, max_length=4000)
    parent: int | None = None


@router.get("")
async def board():
    return team.board()


@router.post("/enable")
async def enable():
    try:
        await team.start()
    except (ValueError, OSError):
        raise HTTPException(409, "Cannot open private team channels. Check the setup guide.") from None
    return team.board()


@router.post("/disable")
async def disable():
    await team.close()
    return team.board()


@router.post("")
async def send(body: Task):
    try:
        team.submit("owner", body.recipient, body.text, body.parent)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return team.board()


@router.post("/{key}/approve")
async def approve(key: int):
    try:
        team.approve(key)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return team.board()


@router.post("/{key}/cancel")
async def cancel(key: int):
    try:
        team.cancel(key)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return team.board()
