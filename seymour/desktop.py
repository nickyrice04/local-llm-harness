"""Small Omarchy surface. No window titles, shell commands or arbitrary dispatch."""

import asyncio
import json
import re
import sys
import tomllib
from pathlib import Path

from seymour.config import settings


def palette(path: Path | None = None) -> dict:
    if path is None:
        if not settings.desktop or sys.platform != "linux":
            return {}
        path = Path.home() / ".config/omarchy/current/theme/colors.toml"
    try:
        with path.open("rb") as source:
            data = tomllib.loads(source.read(32768).decode())
    except (OSError, ValueError):
        return {}
    return {key: value for key in ("foreground", "background", "accent", "color4", "color6")
            if isinstance(value := data.get(key), str) and re.fullmatch("#[0-9a-fA-F]{6}", value)}


async def _hypr(*args: str) -> str:
    if not settings.desktop or sys.platform != "linux":
        raise ValueError("Desktop control requires Omarchy and SEYMOUR_DESKTOP=1.")
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/hyprctl", *args, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            data, _ = await asyncio.wait_for(proc.communicate(), timeout=2)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode == 0:
            return data.decode()
    except (OSError, TimeoutError, UnicodeError):
        pass
    raise ValueError("Hyprland did not respond. Check the user session environment.")


async def windows() -> list[dict]:
    try:
        clients = json.loads(await _hypr("-j", "clients"))
    except json.JSONDecodeError:
        raise ValueError("Unexpected Hyprland client list.") from None
    result = []
    for item in clients:
        if not item.get("mapped") or item.get("hidden"):
            continue
        address = item.get("address", "")
        if not re.fullmatch(r"0x[0-9A-Fa-f]{1,16}", address):
            continue
        label = re.sub(r"[^a-zA-Z0-9._ -]", "", str(item.get("class", "")))[:48]
        result.append({"address": address, "app": label or "Window",
                       "workspace": int(item["workspace"]["id"])})
    return sorted(result, key=lambda entry: entry["workspace"])


async def focus(address: str) -> None:
    if not any(w["address"] == address for w in await windows()):
        raise ValueError("This window is no longer available.")
    if (await _hypr("dispatch", "focuswindow", "address:" + address)).strip() != "ok":
        raise ValueError("Hyprland declined the focus request.")
