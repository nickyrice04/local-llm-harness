#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run existing applications as Wayland clients of a single, local Qt window."""
import argparse
from http.client import HTTPConnection
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
TOOLS = {"host": "/usr/lib/qt6/bin/qml", "desk": "/usr/bin/chromium",
         "claude": "/usr/bin/claude-desktop", "codex": "/usr/bin/chatgpt"}
PANE = {"desk": 0, "claude": 1, "codex": 2}


def installed(path):
    try:
        p = Path(path).resolve(strict=True)
        if not (p.is_relative_to("/usr") or p.is_relative_to("/opt")):
            return False
        for item in (p, *p.parents):
            s = item.stat()
            if s.st_uid != 0 or s.st_mode & 0o022:
                return False
        return p.is_file() and os.access(p, os.X_OK)
    except (OSError, RuntimeError):
        return False


def server():
    c = HTTPConnection("127.0.0.1", 8765, timeout=2)
    try:
        c.request("GET", "/api/desk/pulse")
        return c.getresponse().status == 200
    except OSError:
        return False
    finally:
        c.close()


def client(name, prefix, profile, requested=()):
    # Keep the user's regular app profile, keyring and desktop services. No
    # interpolated commands, prompt, credentials, application API keys or X11 fallback.
    env = {k: v for k, v in os.environ.items() if k in {
        "HOME", "LANG", "LC_ALL", "USER", "LOGNAME", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE",
        "XDG_CURRENT_DESKTOP", "XDG_DATA_DIRS", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
        "XDG_CACHE_HOME", "DBUS_SESSION_BUS_ADDRESS"}}
    env.update(PATH="/usr/bin:/bin", WAYLAND_DISPLAY=prefix + "-" + str(PANE[name]),
               GDK_BACKEND="wayland", QT_QPA_PLATFORM="wayland", ELECTRON_OZONE_PLATFORM_HINT="wayland")
    argv = [TOOLS[name], "--ozone-platform=wayland"]
    if name == "desk":
        # A presentation hint only. Never pass the private socket name to the page.
        apps = ",".join(key for key in PANE if key != "desk" and key in requested)
        argv.extend([f"--app=http://127.0.0.1:8765/?host=wayland&apps={apps}#desk",
                     "--user-data-dir=" + profile,
                     "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
                     "--disable-sync",
                     # Only Desk needs this ephemeral browser. Keep its requests local.
                     "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    return argv, env


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--open", nargs="+", choices=tuple(PANE),
                    help="Launch only these desktop clients. Without this flag, report prerequisites.")
    args = ap.parse_args()
    if sys.platform != "linux" or os.geteuid() == 0:
        ap.error("Run as the desktop user on Linux")
    available = {name: installed(path) for name, path in TOOLS.items()}
    available["compositor"] = Path("/usr/lib/qt6/qml/QtWayland/Compositor/qmldir").is_file()
    for name, presence in available.items():
        print(name, "available" if presence else "missing")
    if not args.open:
        return
    if not all(available[name] for name in ("host", "compositor", *args.open)):
        ap.error("A requested component is missing. Nothing was launched.")
    if not os.environ.get("WAYLAND_DISPLAY") or not os.environ.get("XDG_RUNTIME_DIR"):
        ap.error("Start inside your Wayland session.")
    run = Path(os.environ["XDG_RUNTIME_DIR"])
    info = run.lstat()
    if (not run.is_absolute() or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        ap.error("A private user runtime directory is required.")
    if "desk" in args.open and not server():
        ap.error("Start the local Seymour server on port 8765 first.")
    prefix = "seymour-" + secrets.token_hex(10)
    with tempfile.TemporaryDirectory(dir=run, prefix="desk-") as profile:
        host = subprocess.Popen([TOOLS["host"], str(HERE/"Desk.qml"), "--", args.open[0], prefix],
                                start_new_session=True, stdin=subprocess.DEVNULL)
        for _ in range(160):
            if host.poll() is not None:
                raise SystemExit("The Qt host could not start.")
            if all((run/f"{prefix}-{i}").is_socket() for i in PANE.values()):
                break
            time.sleep(.05)
        else:
            host.terminate()
            host.wait()
            raise SystemExit("Private displays unavailable. No clients were started.")
        children = {}
        for name in dict.fromkeys(args.open):
            command, env = client(name, prefix, profile, args.open)
            try:
                children[name] = subprocess.Popen(command, env=env, cwd="/", stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                print("Could not launch", name, file=sys.stderr)
        # Never terminate a client holding a real account or unsaved work.
        while host.poll() is None:
            try:
                host.wait()
            except KeyboardInterrupt:
                print("Use Close in the host window to let each client save.")
        if "desk" in children:
            # The browser alone has an isolated profile. Its processes may
            # still be releasing files immediately after their last window closes.
            try:
                children["desk"].wait(timeout=5)
            except subprocess.TimeoutExpired:
                print("The temporary Desk browser is still running. Quit its window normally.")
                children["desk"].wait()


if __name__ == "__main__":
    main()
