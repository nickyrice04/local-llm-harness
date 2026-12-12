"""Two fixed native app actions. No shell, URL schemes, account data or user text."""
import asyncio
import json
import os
from pathlib import Path
import plistlib
import pwd
import re
import stat
import sys
import time

from seymour import desktop
from seymour.config import settings

# Newer ChatGPT releases and the original Codex.app use the same bundle ID.
MAC = {
    "claude": (("Claude",), "com.anthropic.claudefordesktop", "Q6L2SF6YDW"),
    "codex": (("ChatGPT", "Codex"), "com.openai.codex", "2DC432GLL2"),
}
LINUX = {"claude": "claude-desktop", "codex": "chatgpt"}
CLASSES = {
    "claude": {"claude", "claude-desktop", "com.anthropic.claudefordesktop"},
    "codex": {"codex", "chatgpt", "com.openai.codex"},
}
APPLICATIONS = Path("/Applications")
BIN = Path("/usr/bin")
_platform = sys.platform
_cached = None


def _mac(name):
    candidates, identifier, _ = MAC[name]
    for app in candidates:
        bundle = APPLICATIONS / (app + ".app")
        path = bundle / "Contents" / "Info.plist"
        try:
            if bundle.is_symlink() or path.is_symlink() or path.stat().st_size > 2**20:
                continue
            with path.open("rb") as stream:
                info = plistlib.load(stream)
            if info.get("CFBundleIdentifier") == identifier and info.get("CFBundlePackageType") == "APPL":
                return bundle
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
    return None


def _linux(name):
    # Only system-installed GUI executables. The bare 'claude' and 'codex'
    # commands are CLI clients and must never be substituted.
    path = BIN / LINUX[name]
    try:
        dest = path.resolve(strict=True)
        if not (dest.is_relative_to("/usr") or dest.is_relative_to("/opt")):
            return None
        for item in (dest, *dest.parents):
            info = item.stat()
            if info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                return None
        if dest.is_file() and os.access(dest, os.X_OK):
            return path
    except (OSError, RuntimeError):
        pass
    return None


def installed(name):
    if _platform == "darwin":
        return _mac(name)
    if _platform == "linux":
        return _linux(name)
    return None


async def _windows():
    if _platform != "linux" or not settings.desktop:
        return {}
    # Match the original, unsanitized app class exactly. No window titles,
    # process details or addresses are sent to the browser.
    try:
        rows = json.loads(await desktop._hypr("-j", "clients"))
        current = json.loads(await desktop._hypr("-j", "activeworkspace"))["id"]
        if type(current) is not int or not 1 <= current <= 2147483647:
            return {}
        found = {}
        for row in rows:
            if not row.get("mapped") or row.get("hidden"):
                continue
            address = row.get("address")
            ws = row.get("workspace", {}).get("id")
            if type(ws) is not int or not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", str(address)):
                continue
            for name, aliases in CLASSES.items():
                if str(row.get("class", "")).casefold() not in aliases:
                    continue
                if name not in found or ws == current:
                    found[name] = (address, ws, current)
        return found
    except (ValueError, KeyError, AttributeError, TypeError):
        return {}


async def inventory():
    global _cached
    if _cached and time.monotonic() < _cached[0]:
        return _cached[1]
    windows = await _windows()
    data = {}
    for name in MAC:
        path = installed(name)
        window = windows.get(name)
        data[name] = {
            "installed": path is not None,
            "app": ("Claude Desktop" if name == "claude" else
                    "ChatGPT · Codex" if path and path.stem.casefold() == "chatgpt" else "Codex"),
            "workspace": window[1] if window else None,
            "bring": bool(window and window[1] != window[2]),
        }
    _cached = time.monotonic() + 10, data
    return data


async def _run(*args):
    # Neither Seymour's service environment nor the temporary Qwen HOME is
    # an appropriate launch environment for the user's own desktop client.
    user = pwd.getpwuid(os.getuid())
    env = {"PATH": "/usr/bin:/bin", "HOME": user.pw_dir, "USER": user.pw_name}
    if _platform == "linux":
        for key in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "DISPLAY", "WAYLAND_DISPLAY"):
            if key in os.environ:
                env[key] = os.environ[key]
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, env=env, cwd="/", stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            return await asyncio.wait_for(proc.wait(), timeout=12) == 0
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
    except (OSError, TimeoutError):
        return False


async def activate(name, action):
    global _cached
    if name not in MAC or action not in ("open", "here"):
        raise ValueError("Unsupported app action.")
    _cached = None
    window = (await _windows()).get(name)
    if window:
        address, source, target = window
        if action == "here" and source != target:
            result = await desktop._hypr("dispatch", "movetoworkspacesilent",
                                         f"{target},address:{address}")
            if result.strip() != "ok":
                raise ValueError("Hyprland could not bring the window here.")
        await desktop.focus(address)
        return "focused"
    if action == "here":
        raise ValueError("The app window is no longer available.")
    path = installed(name)
    if not path:
        raise ValueError("No supported desktop installation was found.")
    if _platform == "darwin":
        _, bundle, vendor = MAC[name]
        match = f'anchor apple generic and identifier "{bundle}" and certificate leaf[subject.OU] = "{vendor}"'
        if not await _run("/usr/bin/codesign", "--verify", "--strict", "-R=" + match, str(path)):
            raise ValueError("The application signature could not be verified.")
        ok = await _run("/usr/bin/open", str(path))
    else:
        # Let the user's systemd manager supply the real session environment.
        # The GUI survives Desk closing and never inherits a provider API key from Desk.
        ok = await _run("/usr/bin/systemd-run", "--user", "--collect", "--quiet",
                        "--property=Type=exec", "--", str(path))
    if not ok:
        raise ValueError("The desktop could not open this app. Check your graphical session.")
    return "requested"
