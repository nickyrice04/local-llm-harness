#!/usr/bin/env python3
"""Tiny three-eyed companion for Waybar's image#seymour module.

No model names, task content or window titles. The system Python can run
this independently of the app. Draw at native pixel size so the eyes
remain legible even on a 24 px bar.
"""
import hashlib
import http.client
import json
import os
import re
import tempfile
import time
import tomllib
from pathlib import Path

LABELS = {
    "tea": "Tea break",
    "working": "At the keyboard",
    "loading": "Changing model",
    "unloaded": "No model loaded",
    "waiting": "Waiting for a slot",
    "blocked": "Waiting for you",
    "offline": "Offline or starting",
}


def read_state():
    connection = http.client.HTTPConnection("127.0.0.1", 8765, timeout=.45)
    try:
        connection.request("GET", "/api/desk/pulse")
        response = connection.getresponse()
        if response.status == 200:
            name = json.loads(response.read(1024)).get("state")
            if name in LABELS:
                return name
    except (ValueError, TypeError, OSError, http.client.HTTPException, AttributeError):
        pass
    finally:
        connection.close()
    return "offline"


def theme():
    path = Path.home() / ".config/omarchy/current/theme/colors.toml"
    try:
        with path.open("rb") as f:
            return tomllib.loads(f.read(32768).decode())
    except (ValueError, OSError):
        return {}


def sprite(state: str, colors: dict, frame: int) -> str:
    def color(key, fallback):
        value = colors.get(key)
        return value if isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value) else fallback

    line, light = "#111623", "#fffcf0"
    body = color("color4", color("accent", "#78aee5"))
    horn, desk = color("color3", "#f8be74"), color("foreground", "#f0e5cd")
    if state == "offline":
        body = "#707482"
    elif state == "blocked":
        body = color("color5", "#c592d7")
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="28" height="24" '
           'viewBox="0 0 28 24" shape-rendering="crispEdges">']

    def rect(x, y, w, h, c):
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}"/>')

    def box(x, y, w, h, c):
        rect(x, y, w, h, line)
        rect(x+1, y+1, w-2, h-2, c)

    # Crown, horns, three eyes and the grin.
    for x in (6, 18):
        box(x, 2, 4, 6, horn)
        rect(x + (2 if x == 6 else 1), 1, 1, 2, horn)
    for x, y, width, height in ((12,2,4,4), (8,4,12,16), (6,6,16,15), (4,9,20,12)):
        rect(x, y, width, height, line)
    for x, y, width, height in ((13,3,2,5), (9,5,10,13), (7,7,14,12), (5,10,18,10)):
        rect(x, y, width, height, body)
    for x in (6, 12, 18):
        if state in {"offline", "loading", "unloaded"}:
            rect(x, 12, 5, 1, line)
        else:
            box(x, 9, 5, 5, light)
            rect(x + (1 if state == "working" else 2), 11, 2, 2, line)
    rect(10,16,8,1,line)
    if state not in ("offline", "loading", "unloaded"):
        rect(11,17,6,1,line)
        rect(12,18,4,1,line)
    if state in {"working", "waiting"}:
        box(0,13,8,9,desk)
        rect(2,15,4,1,line)
        rect(2,17,4,1,line)
        rect(0,22,27,1,desk)
        for x, shift in ((9, frame), (19, 1-frame)):
            box(x,18+shift,5,4,body)
    elif state == "blocked":
        box(22,10,4,9,body)
        box(21 + frame,7,6,6,body)
        rect(24,1,2,3,horn)
        rect(24,5,2,1,horn)
    elif state == "tea":
        rect(0,16,6,5,desk)
        rect(6,17,2,2,desk)
        rect(3+frame, 12, 1,3, desk)
        rect(2+frame, 11,1,1, desk)
        for x in (10,17):
            box(x,18,6,5,body)
    else:
        for n, x in enumerate((22, 23, 24, 23, 22, 23, 24)):
            rect(x, 3 + n//2 - frame, 1, 1, desk)
    return "".join(svg) + "</svg>"


def store(directory: Path, state: str, colors: dict, frame: int) -> Path:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = sprite(state, colors, frame).encode()
    # Content-addressed paths make Waybar refresh when the theme changes.
    # At most fourteen images per theme. No writes on ordinary polls.
    path = directory / (hashlib.sha256(payload).hexdigest()[:20] + ".svg")
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            f.write(payload)
        os.replace(f.name, path)
    return path


if __name__ == "__main__":
    folder = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "seymour/icons"
    state = read_state()
    frame = 0 if os.environ.get("SEYMOUR_STILL") == "1" else int(time.monotonic() // 2) % 2
    print(store(folder, state, theme(), frame))
    print("Seymour · " + LABELS[state])
