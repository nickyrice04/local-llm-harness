"""Add-ons and the revert barrier: the Settings card's HTTP surface."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from seymour import addons

router = APIRouter(prefix="/api/addons")


@router.get("")
async def overview():
    """Every add-on folder (enabled or not) and the snapshots."""
    return {"addons": addons.listing(), "snapshots": addons.list_snapshots(),
            "root": str(addons.root())}


class EnableBody(BaseModel):
    enabled: bool


@router.post("/{name}/enabled")
async def set_enabled(name: str, body: EnableBody):
    if name not in {a["name"] for a in addons.listing()}:
        raise HTTPException(404, "no such add-on")
    addons.set_enabled(name, body.enabled)
    return addons.describe(name)


@router.delete("/{name}")
async def delete(name: str):
    """Remove the folder (a snapshot is taken first)."""
    if not addons.delete(name):
        raise HTTPException(404, "no such add-on")
    return {"deleted": name}


@router.post("/snapshot")
async def take_snapshot():
    return addons.snapshot(reason="taken from Settings")


class RevertBody(BaseModel):
    snapshot: str | None = None
    base: bool = False


@router.post("/revert")
async def revert(body: RevertBody):
    """Return to a snapshot, or to base Seymour. The state before the
    revert is snapshotted first, so the reply names the undo."""
    try:
        return addons.revert(body.snapshot, base=body.base)
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(422, str(error))
